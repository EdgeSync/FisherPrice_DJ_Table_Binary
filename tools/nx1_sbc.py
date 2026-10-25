"""Decoder for Nyquest NX1 "SBC" (type-3 `NXP ` resources).

The codec is ITU-T G.722.1 (Siren) with Nyquest changes: 16 regions (8 kHz
bandwidth), an optional 2-bit VBR header per frame, compressed DCT/rotation
tables and 16-bit wrap-around arithmetic. Ported from the decoder embedded in
Nyquest's SPI_Encoder (Nyquest.Audio.Decode.NX1.dll); tables are loaded from
nx1_sbc_tables.json, extracted from that DLL.
"""
import json
import os
import struct

T = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'nx1_sbc_tables.json')))
DIFF_TREE = T['differential_region_power_decoder_tree']
STD_R = T['int_region_standard_deviation_table_R']
EXPECTED_BITS = T['expected_bits_table']
VEC_DIM = T['vector_dimension']
NUM_VECS = T['number_of_vectors']
MAX_BIN = T['max_bin']
MAX_BIN_INV = T['max_bin_plus_one_inverse']
CENTROID = T['mlt_quant_centroid']
NOISE_FILL = T['noise_fill_factor']
DEC_TABLES = T['table_of_decoder_tables']
WINDOW = T['samples_to_rmlt_window']
COS_MSIN = T['s_cos_msin_table']
CORE_I = T['dct_core_s_I']
CORE_II = T['dct_core_s_II']
# dct_core_s_II holds signed 1-based indexes into dct_core_s_I
CORE = [[CORE_I[v - 1] if v > 0 else -CORE_I[-v - 1] for v in row] for row in CORE_II]


def s16(x):
    return ((x + 0x8000) & 0xFFFF) - 0x8000


def mult(a, b):
    return s16((a * b) >> 15)


def clamp16(x):
    return 32767 if x > 32767 else -32767 if x < -32767 else x


class Bits:
    def __init__(self, words, nbits):
        self.words = words
        self.ptr = 0
        self.count = 0
        self.cur = 0
        self.left = nbits

    def bit(self):
        if self.count == 0:
            self.cur = self.words[self.ptr]
            self.ptr += 1
            self.count = 16
        self.count -= 1
        return (self.cur >> self.count) & 1

    def get(self, n):
        v = 0
        for _ in range(n):
            v = (v << 1) | self.bit()
        return v


def decode_envelope(bs, nreg, vbr):
    if vbr:
        bs.get(2)
    diff = [0] * nreg
    diff[0] = s16(bs.get(5) - 7)
    bs.left -= 5
    for r in range(1, nreg):
        idx = 0
        tree = DIFF_TREE[min(r, 13)]
        while True:
            idx = tree[idx][bs.bit()]
            bs.left -= 1
            if idx <= 0:
                break
        diff[r] = -idx
    absidx = [0] * nreg
    absidx[0] = diff[0]
    for r in range(1, nreg):
        absidx[r] = s16(absidx[r - 1] + diff[r] - 12)
    total = 0
    maxi = 0
    for r in range(nreg):
        i = s16(absidx[r] + 24)
        if s16(i - maxi) > 0:
            maxi = i
        if 21 < i < 54:
            total = s16(total + STD_R[i - 22])
    shift = 9
    while shift >= 0 and (total >= 8 or maxi > 28):
        shift -= 1
        total >>= 1
        maxi -= 2
    off = 24 + shift * 2
    std = []
    for r in range(nreg):
        i = s16(absidx[r] + off - 22)
        std.append(STD_R[i] if 0 < i < 32 else 0)
    return absidx, std, shift


def calc_offset(rms, nreg, avail):
    answer, delta = -32, 32
    while True:
        test = answer + delta
        bits = 0
        for r in range(nreg):
            bits += EXPECTED_BITS[min(7, max(0, s16(test - rms[r]) >> 1))]
        if bits - (avail - 32) >= 0:
            answer = test
        delta >>= 1
        if delta <= 0:
            return answer


def categorize(avail, nreg, rms):
    if avail > 320:
        avail = s16(((avail - 320) * 5) >> 3) + 320
    offset = calc_offset(rms, nreg, avail)
    power = [min(7, max(0, s16(offset - rms[r]) >> 1)) for r in range(nreg)]
    ncp = 16
    maxc, minc = power[:], power[:]
    maxbits = minbits = sum(EXPECTED_BITS[c] for c in power)
    bal = [0] * 64
    maxp = minp = ncp
    rmin_r = rmax_r = 0
    for _ in range(ncp - 1):
        if s16(maxbits + minbits) - s16(avail << 1) <= 0:
            raw_min = 99
            for r in range(nreg):
                if maxc[r] > 0:
                    v = s16(s16(offset - rms[r]) - (maxc[r] << 1))
                    if v - raw_min < 0:
                        raw_min, rmin_r = v, r
            maxp -= 1
            bal[maxp] = rmin_r
            if maxc[rmin_r] > 0:
                maxbits -= EXPECTED_BITS[maxc[rmin_r]]
                maxc[rmin_r] -= 1
                # Nyquest checks the min-rate table here; mirrored as-is
                if minc[rmin_r] < 0:
                    minc[rmin_r] = 0
                elif maxc[rmin_r] > 7:
                    maxc[rmin_r] = 7
                maxbits += EXPECTED_BITS[maxc[rmin_r]]
        else:
            raw_max = -99
            for r in range(nreg - 1, -1, -1):
                if minc[r] < 7:
                    v = s16(s16(offset - rms[r]) - (minc[r] << 1))
                    if v - raw_max > 0:
                        raw_max, rmax_r = v, r
            bal[minp] = rmax_r
            minp += 1
            minbits -= EXPECTED_BITS[minc[rmax_r]]
            minc[rmax_r] = min(7, max(0, minc[rmax_r] + 1))
            minbits += EXPECTED_BITS[minc[rmax_r]]
    return maxc, [bal[maxp + j] for j in range(ncp - 1)]


def index_to_array(index, cat):
    arr = [0] * VEC_DIM[cat]
    p = index
    mbp1 = MAX_BIN[cat] + 1
    inv = MAX_BIN_INV[cat]
    nz = 0
    for j in range(VEC_DIM[cat] - 1, -1, -1):
        q = mult(p, inv)
        arr[j] = s16(p - s16(q * mbp1))
        p = q
        if arr[j]:
            nz += 1
    return arr, nz


def get_rand(rnd):
    v = s16(rnd[0] + rnd[1])
    if v & 0x8000:
        v = s16(v + 1)
    rnd[1] = rnd[0]
    rnd[0] = v
    return v


def decode_vq(bs, rnd, nreg, std, power, coefs):
    for r in range(nreg):
        cat = min(power[r], 7)
        j = r * 20
        sd = std[r]
        if cat < 7:
            table = DEC_TABLES[cat]
            for _ in range(NUM_VECS[cat]):
                idx = 0
                while True:
                    if bs.left <= 0:
                        cat = 7
                        break
                    idx = table[idx][bs.bit()]
                    bs.left -= 1
                    if idx <= 0:
                        break
                if cat == 7:
                    break
                arr, nsign = index_to_array(-idx, cat)
                if bs.left - nsign < 0:
                    cat = 7
                    break
                signs = bit = 0
                if nsign:
                    signs = bs.get(nsign)
                    bs.left -= nsign
                    bit = 1 << (nsign - 1)
                for k in arr:
                    v = 0
                    if k:
                        v = s16((sd * CENTROID[cat][k - 1]) >> 12)
                        if v:
                            if not signs & bit:
                                v = s16(-v)
                            bit >>= 1
                    coefs[j] = v
                    j += 1
        if cat >= 5:
            j = r * 20
            noise = mult(sd, NOISE_FILL[cat - 5])
            rw = get_rand(rnd)
            for _ in range(20):
                if coefs[j] == 0 or cat == 7:
                    coefs[j] = s16(((rw & 1) * 2 - 1) * noise)
                    rw >>= 1
                j += 1


def dct_type_iv(data):
    """In-place fixed-point DCT-IV of 320 samples (Nyquest variant)."""
    n = 320
    buf = data
    for stage in range(5):
        span = n >> stage
        out = [0] * n
        pos = 0
        for s in range(1 << stage):
            lo, hi = s * span, (s + 1) * span
            while lo < hi:
                a, b = buf[pos], buf[pos + 1]
                pos += 2
                if stage == 0:
                    out[lo] = s16((a + b) >> 1)
                    hi -= 1
                    out[hi] = s16((a - b) >> 1)
                else:
                    out[lo] = s16(a + b)
                    hi -= 1
                    out[hi] = s16(a - b)
                lo += 1
        buf = out
    core = [0] * n
    for blk in range(32):
        base = blk * 10
        for k in range(10):
            acc = 0
            for i in range(10):
                acc += buf[base + i] * CORE[i][k]
            core[base + k] = s16((acc + 16384) >> 15)
    buf = core
    tab = 0
    for stage in range(4, -1, -1):
        span = n >> stage
        half = span >> 1
        out = [0] * n
        t = COS_MSIN[tab]
        for s in range(1 << stage):
            base = s * span
            il, ih = base, base + half
            lo, hi = base, base + span
            ti = 0
            while lo < hi:
                if stage in (1, 3):
                    ce = s16(((t[ti + 1][0] - t[ti][0]) >> 1) + t[ti][0])
                    me = s16(((t[ti + 1][1] - t[ti][1]) >> 1) + t[ti][1])
                    co = s16(((t[ti + 3][0] - t[ti + 2][0]) >> 1) + t[ti + 2][0])
                    mo = s16(((t[ti + 3][1] - t[ti + 2][1]) >> 1) + t[ti + 2][1])
                    ti += 4
                else:
                    ce, me = t[ti]
                    co, mo = t[ti + 1]
                    ti += 2
                le, he = buf[il], buf[ih]
                lo_, ho = buf[il + 1], buf[ih + 1]
                out[lo] = s16(clamp16((ce * le - me * he + 8192) >> 14))
                hi -= 1
                out[hi] = s16(clamp16((me * le + ce * he + 8192) >> 14))
                out[lo + 1] = s16(clamp16((co * lo_ + mo * ho + 8192) >> 14))
                hi -= 1
                out[hi] = s16(clamp16((mo * lo_ - co * ho + 8192) >> 14))
                lo += 2
                il += 2
                ih += 2
        buf = out
        if stage not in (1, 3):
            tab += 1
    data[:] = buf


def shl16(v, n):
    r = v << n
    if (n > 15 and v) or r != s16(r):
        return -32768 if v <= 0 else 32767
    return r


def rmlt_to_samples(coefs, old, nreg, mag_shift):
    for i in range(nreg * 20, 320):
        coefs[i] = 0
    dct_type_iv(coefs)
    if mag_shift > 0:
        for i in range(320):
            coefs[i] = s16(coefs[i] >> mag_shift)
    elif mag_shift < 0:
        for i in range(320):
            coefs[i] = shl16(coefs[i], -mag_shift)
    out = [0] * 320
    half = 160
    for i in range(half):
        acc = WINDOW[i] * coefs[half - 1 - i] + WINDOW[319 - i] * old[i]
        out[i] = s16(sat_shl3_round(acc))
    for i in range(half):
        acc = WINDOW[half + i] * coefs[i] - WINDOW[159 - i] * old[159 - i]
        out[half + i] = s16(sat_shl3_round(acc))
    old[:] = coefs[half:320]
    return out


def sat_shl3_round(acc):
    for _ in range(3):
        if acc > 0x3FFFFFFF:
            acc = 0x7FFFFFFF
            break
        if acc < -0x40000000:
            acc = -0x80000000
            break
        acc *= 2
    s = acc + 0x8000
    if s > 0x7FFFFFFF or s < -0x80000000:
        s = 0x7FFFFFFF if acc > 0 else -0x80000000
    return s >> 16


def decode(nxp):
    """Decode a whole type-3 resource (header included). Returns (samples, rate)."""
    hdr = nxp[3]
    nsamp, = struct.unpack_from('<i', nxp, 8)
    if nsamp > 320 and nxp[27] == 7:
        hdr += 320
    dlen, = struct.unpack_from('<i', nxp, 12)
    data = nxp[hdr:hdr + dlen] if dlen else nxp[hdr:]
    inc_a, dec_b, flags, rate, bandwidth = struct.unpack_from('<hhHHH', nxp, 16)
    base_bits = flags & 0x7FFF
    vbr = flags >> 15
    nreg = min(16, ((bandwidth // 500) * (4096000 // rate) + 128) >> 8)
    rnd = list(T['randobj_init'])
    coefs = [0] * 320
    old = [0] * 160
    # Nyquest reads frames through a 60-word buffer: fresh per VBR frame,
    # reused (stale tail) otherwise; reads past the frame see that content
    words = [0] * 60
    out = []
    pos = 0
    silent = False
    while len(out) < nsamp:
        mode, bits = 1, base_bits
        if vbr:
            if len(data) < pos + 2:
                break
            w = struct.unpack_from('<h', data, pos)[0]
            mode = (w >> 14) & 3
            if mode == 0:
                bits = base_bits - dec_b
            elif mode == 2:
                bits = base_bits + inc_a
            elif mode == 3:
                bits = 0
                if (w >> 13) & 7 == 7:
                    silent = True
        if mode == 3 or silent:
            if silent:
                out.extend([0] * min(320, nsamp - len(out)))
            pos += 2
        else:
            nwords = bits // 16
            if len(data) < pos + nwords * 2:
                break
            if vbr:
                words = [0] * 60
            words[:nwords] = struct.unpack_from('<%dh' % nwords, data, pos)
            pos += nwords * 2
            bs = Bits(words, bits)
            rms, std, shift = decode_envelope(bs, nreg, vbr)
            ctrl = bs.get(4)
            bs.left -= 4
            power, bal = categorize(bs.left, nreg, rms)
            for i in range(ctrl):
                power[bal[i]] += 1
            decode_vq(bs, rnd, nreg, std, power, coefs)
            out.extend(rmlt_to_samples(coefs, old, nreg, shift)[:nsamp - len(out)])
        if pos == len(data):
            break
    return out, rate
