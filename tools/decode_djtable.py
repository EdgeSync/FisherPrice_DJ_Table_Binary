#!/usr/bin/env python3
"""Unpack a Fisher-Price DJ Table SPI flash image.

Layout:
  0x0003F0  boot header: u32 code size, code start (0x400),
            resources size, resource table offset
  0x000400  NDS32 (Andes) firmware code, little-endian
  table     resource table (0x15000 single-language, 0x28000 MultiLan):
            16-byte header (u16 entry count first), then u32 entries
            (type << 28) | offset-from-table
  ...       resources

Resource types (chip is a Nyquest NX1; "NXP " is Nyquest's audio container):
  3  "NXP " audio, Nyquest SBC = modified G.722.1 (decoded to WAV, nx1_sbc.py)
  2  "NXP " audio, Nyquest ADPCM5 (decoded to WAV)
  5  TLV event scripts (op, len, payload...) -- likely light/LED timelines

Usage: python decode_djtable.py DJTable-English.bin out_dir
"""
import os
import struct
import sys
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nx1_sbc  # noqa: E402

# PS1 XA-ADPCM predictor pairs; output matches Nyquest's ADPCM decoder to
# within rounding.
FILTERS = [(0, 0), (60 / 64, 0), (115 / 64, -52 / 64), (98 / 64, -55 / 64)]


def read_table(d):
    table, = struct.unpack_from('<I', d, 0x3FC)
    count, = struct.unpack_from('<H', d, table)
    ents = []
    for i in range(count):
        v, = struct.unpack_from('<I', d, table + 0x10 + 4 * i)
        ents.append((v >> 28, table + (v & 0x0FFFFFFF)))
    return ents


def parse_nxp(d, a):
    data_len, samples = struct.unpack_from('<II', d, a + 4)
    blk_bytes, blk_samples, flags, rate = struct.unpack_from('<HHHH', d, a + 0x10)
    return dict(data_len=data_len, samples=samples, blk_bytes=blk_bytes,
                blk_samples=blk_samples, flags=flags, rate=rate)


def decode_adpcm5(d, a, h):
    """Blocks of 1 header byte + 88 five-bit two's-complement codes (MSB first).
    Header byte: bits 7-5 predictor filter, bits 4-0 signed shift."""
    data = d[a + 0x22:a + 0x20 + h['data_len']]
    B, N = h['blk_bytes'], h['blk_samples']
    out = []
    s1 = s2 = 0.0
    for i in range(len(data) // B):
        blk = data[i * B:(i + 1) * B]
        f = blk[0] >> 5
        shift = blk[0] & 31
        if shift >= 16:
            shift -= 32
        scale = 2.0 ** (11 + shift)
        c1, c2 = FILTERS[f & 3]
        bits = int.from_bytes(blk[1:], 'big')
        nbits = (B - 1) * 8
        for k in range(N):
            c = (bits >> (nbits - 5 * (k + 1))) & 31
            if c >= 16:
                c -= 32
            s = max(-32768.0, min(32767.0, c * scale + c1 * s1 + c2 * s2))
            out.append(int(s))
            s2, s1 = s1, s
    return out[:h['samples']]


def dump_tlv(d, a, end):
    lines = []
    p = a
    while p + 2 <= end:
        op, n = d[p], d[p + 1]
        payload = d[p + 2:p + 2 + n]
        if op == 1 and n == 3:
            lines.append('wait %5d  value %3d' % (struct.unpack_from('<H', payload)[0], payload[2]))
        else:
            lines.append('op %02x  %s' % (op, payload.hex(' ')))
        p += 2 + n
        if op == 4:
            break
    return lines


def write_wav(path, samples, rate):
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack('<%dh' % len(samples), *samples))


def main(src, out):
    d = open(src, 'rb').read()
    os.makedirs(out, exist_ok=True)
    ents = read_table(d)
    ends = sorted(a for _, a in ents) + [len(d.rstrip(b'\xff'))]
    rows = ['index,type,offset,size,samples,rate,flags,file']
    for i, (typ, a) in enumerate(ents):
        end = next(e for e in ends if e > a)
        if typ == 5:
            name = 'script_%03d.txt' % i
            with open(os.path.join(out, name), 'w') as f:
                f.write('\n'.join(dump_tlv(d, a, end)) + '\n')
            rows.append('%d,5,0x%x,%d,,,,%s' % (i, a, end - a, name))
            continue
        h = parse_nxp(d, a)
        raw = 'audio_%03d_t%d.nxp' % (i, typ)
        with open(os.path.join(out, raw), 'wb') as f:
            f.write(d[a:a + 0x20 + h['data_len']])
        name = raw
        if typ == 2:
            name = 'audio_%03d_t2.wav' % i
            write_wav(os.path.join(out, name), decode_adpcm5(d, a, h), h['rate'])
        elif typ == 3:
            name = 'audio_%03d_t3.wav' % i
            samples, rate = nx1_sbc.decode(d[a:a + 0x20 + h['data_len']])
            write_wav(os.path.join(out, name), samples, rate)
        rows.append('%d,%d,0x%x,%d,%d,%d,0x%04x,%s' % (
            i, typ, a, h['data_len'], h['samples'], h['rate'], h['flags'], name))
    with open(os.path.join(out, 'index.csv'), 'w') as f:
        f.write('\n'.join(rows) + '\n')
    print('%d resources -> %s' % (len(ents), out))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
