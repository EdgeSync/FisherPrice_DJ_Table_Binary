# Fisher Price DJ Table Firmware Binaries

This project contains binary firmware images for the Fisher Price DJ Table toy, plus tools that unpack them and decode every sound in them.

## About This Project

This project is an archival effort to preserve the Fisher Price DJ Table toy and enable self-repair. As the toy becomes increasingly difficult to find and support becomes unavailable, this firmware collection ensures that owners with sufficient technical knowledge can repair and restore their devices. By maintaining accessible copies of the original firmware, we support device longevity and prevent e-waste.

## Disclaimer

**The owners and contributors of this project are not responsible for any damage you may cause to your device through flashing or modification.** Working with flash memory and hardware modification carries risk, including but not limited to device bricking, electrical damage, or personal injury. Proceed only if you fully understand these risks and accept full responsibility for any consequences.

## Firmware Options

### Single Language

Single Language toys use a **N25Q032** (4MB SOIC 8) flash memory chip, with each binary holding a single language.

- **English**
  - File: DJTable-English.bin
  - SHA256: `cd481903fefcd58f0cac10b9ff9f80e8459589b6f3e88273c091b6b91368f1e3`

- **German**
  - File: DJTable-German.bin
  - SHA256: `41d8a777d410fc1f42d15838a06b6527f21317563aa0cc8fe0046a0d43a7ee8f`

### Multi Language

Multi Language toys use a larger **N25Q064** chip and feature an additional button to toggle between languages.

**Note:** The MultiLan binary is too large to fit on the N25Q032 chip used in Single Language toys, it requires the N25Q064 or larger chip.

- **MultiLan**
  - DJTable-MultiLan.bin
  - SHA256: `faa7fe6bb69c01b5b2f98cad68a0e78d8fd198df8d25b0b7251af8f1caf63aff`

## Flashing Guidelines

### Requirements

To successfully flash a new firmware binary, you will need:

- **Technical Experience**: Familiarity with flashrom and SPI flash operations
- **Hardware**: An SPI flash programmer device (e.g., CH341A USB Flash reader/writer)
- **Optional but Recommended**: Soldering skills to safely remove and reattache the chip from the board

### Notes

This project provides guidelines and firmware binaries for repair purposes only. We are not providing direct step-by-step flashing instructions—we assume that anyone attempting this has existing knowledge of flashrom, SPI flash operations, and hardware modification. If you are unfamiliar with these tools and techniques, we recommend learning through external resources before proceeding.

While it is possible to perform this operation without soldering experience by using adapters or chip clips, physically removing the chip from the board provides the best success rate and minimizes risk of damage to the device.

## Hardware

| Ref | Part | Notes |
|---|---|---|
| U1 | Nyquest **NX1**-series voice MCU, chip-on-board (black blob, no markings) | 32-bit Andes N705-S core (NDS32 instruction set), up to 32 MHz |
| U2 | Micron N25Q032 (single language) / N25Q064 (MultiLan) SPI flash, SOIC-8 | Holds the program code, all audio and the light scripts |

Test pads on the board include **VPP, VDD, DGND, PA3, PA4, PA5, PA8**. They match the NX1's programming interface, where Vpp shares a pin with reset and a GPIO.

### How the chip was identified

The audio headers start with the text `NXP `. That is Nyquest's own container tag. The evidence:

- The program code disassembles cleanly as Andes NDS32: 28,041 instructions in the English image, with only 70 unknown words. The Nyquest NX1 datasheet names the CPU as an "Andes N705-S".
- The datasheet lists the NX1's codecs as SBC (4.5–32 kbps, up to 16 kHz), CELP (4.8 kbps at 8 kHz), 4/5-bit ADPCM and wavetable MIDI. These match the formats found in the dumps.
- Audio and data are read from external SPI flash. Nyquest's SPI_Encoder tool even recommends N25Q-series chips.
- NX1 parts are sold as bare dies for COB boards, and have a combined PA/Vpp/RSTb programming pin.

The chip also has its own built-in memory (OTP, up to 96 KB). It contains Nyquest's audio playback library, including the decoders, which is why the decoders are not in these flash dumps. The flash program calls into it at addresses `0x0000`–`0x9D08`.

## Flash Layout

All values are little-endian unless noted.

| Offset | Size | Contents |
|---|---|---|
| `0x000000` | `0x3CD` | Zero padding |
| `0x0003CD` | 3 | **Code checksum**: 24-bit sum of all code bytes (`0x400` to `0x400` + code size). Recompute it if you change the code |
| `0x0003D0` | 3 | Unknown 24-bit value, different per image (not a simple sum of the resource area) |
| `0x0003DC` | 8 | Unknown; the u16 at `0x3E2` is the flash size in Mbit (32 or 64) |
| `0x0003E4` | 4 | Constant `6C A2 53 49` in every image |
| `0x0003F0` | 16 | **Boot header**: u32 code size, u32 code start (`0x400`), u32 resource area size, u32 resource table offset |
| `0x000400` | code size | **Program code**, Andes NDS32. Instructions are stored big-endian (a mix of 16- and 32-bit instructions). It is addressed at `0x800000`, run straight from flash |
| table offset | | **Resource table** (see below) |
| … | | Resources (audio and scripts) |
| table + resource size | | End of data; the rest of the chip is `0xFF` (erased) |

| Image | Code size | Table offset | Data ends | Resources |
|---|---|---|---|---|
| English | `0x14548` | `0x15000` | `0x23E010` | 547 |
| German | `0x145D0` | `0x15000` | `0x233010` | 546 |
| MultiLan | `0x27968` | `0x28000` | `0x68F010` | 1501 |

### Resource table

A 16-byte header, then one u32 entry per resource:

- Header: u16 **entry count** at `+0x00`. `+0x0A` is a u32 offset, counted from the table start, to a small structure placed straight after the last script. In English it is at `0x235CFE` and starts `01 00 02 00 10 22 00 00 80 00 00 FF 0F 00 80 00`; data continues after it up to the end of the resource area. It is not a simple checksum. `+0x02` is always 4 and `+0x04` is always 200; their meaning is unknown.
- Entry: `(type << 28) | offset`. The offset is counted from the start of the table.

| Type | Contents | English | German | MultiLan |
|---|---|---|---|---|
| 3 | Nyquest **SBC** audio: voice lines and sound effects | 107 (6.8 min) | 106 (6.6 min) | 297 (24.2 min) |
| 2 | Nyquest **ADPCM5** audio: the 4 music tracks | 4 (0.7 min) | 4 | 4 |
| 5 | **Event scripts** (probably light/LED timing) | 436 | 436 | 1200 |

How the images compare:

- 50 type-3 clips are byte-identical in all three images; these are the language-independent sound effects.
- About 58 clips are English-only and about 55 German-only.
- **MultiLan has five languages: Dutch, English, French, German and Italian.**

### MultiLan language layout

Each language section ends with the same seven songs (about 16, 25, 25, 13, 25, 26 and 69 seconds long).

| Resources | Language | Notes |
|---|---|---|
| 0–55 | Dutch | Clips 26–38 and 45–47 are the English word set from the German image (German clips 79–94) |
| 56–111 | French | Clips 81–94 and 101–103 are the French word set from the English image (English clips 0–16) |
| 112–150 | German | |
| 151–189 | Italian | |
| 190–224 | Shared | Sound effects and music loops, identical in all three images |
| 229–285 | English | Uses the English image's own clips, except 255–268 and 275–277, which are the English word set from the German image (German clips 78–94) |
| 286–300 | Mostly shared | |

Resources 225–228 are the 4 ADPCM music tracks. The light scripts come after the audio.

### Second-language word sets

Each single-language image includes a set of about 17 words spoken in another language, such as colours ("jaune", "blue"):

- English image: clips 0–16 are **French** words.
- German image: clips 78–94 are **English** words.

MultiLan reuses these exact recordings rather than new ones. French mode uses the French set; Dutch and English modes use the English set from the German image.
- The 4 music tracks are identical in all three images.

## Audio Formats

Every audio resource begins with a 32-byte `NXP ` header:

| Offset | Type | Type 3 (SBC) | Type 2 (ADPCM5) |
|---|---|---|---|
| `0x00` | char[4] | `NXP ` (byte 3 is also used as the header length, `0x20`) | same |
| `0x04` | u32 | header + data length | header + data length |
| `0x08` | u32 | number of samples | number of samples |
| `0x0C` | u32 | data length | data length |
| `0x10` | u16 | bits **added** for large frames (e.g. 80) | block size in bytes (56) |
| `0x12` | u16 | bits **removed** for small frames (e.g. 64) | samples per block (88) |
| `0x14` | u16 | bit 15: variable frame size; bits 0–14: base bits per frame | 0 |
| `0x16` | u16 | sample rate (16000, a few 8000/12000) | sample rate (16000) |
| `0x18` | u16 | bandwidth in Hz (8000 = 16 bands of 500 Hz) | 0 |
| `0x1B` | u8 | if 7 (and the clip is longer than 320 samples), 320 extra header bytes follow | |

### Type 2: Nyquest ADPCM5

Each 56-byte block holds one header byte and 88 five-bit codes (MSB first, two's complement):

- Header byte, bits 7–5: **filter** (0–3).
- Header byte, bits 4–0: **shift**, as a signed 5-bit value.
- For each code: `sample = code · 2^(11+shift) + c1·s[n-1] + c2·s[n-2]`, clamped to 16 bits.

The predictor pairs are the same as PlayStation 1 XA-ADPCM: `(0,0)`, `(60/64, 0)`, `(115/64, −52/64)`, `(98/64, −55/64)`. The output matches Nyquest's own ADPCM decoder to within rounding.

### Type 3: Nyquest SBC (modified ITU-T G.722.1)

Nyquest calls this "Sub-Band Coding", but it is **G.722.1 (Siren)**: a transform codec producing 320 samples per frame, which is 20 ms at 16 kHz. Nyquest's changes:

- **16 bands** instead of 14, so up to 8 kHz of audio (the band count comes from header `0x18`).
- **Variable frame sizes** (header `0x14` bit 15). Each frame's first 16-bit word starts with a 2-bit mode:
  - `0`: base − removed bits.
  - `1`: base bits.
  - `2`: base + added bits.
  - `3`: a 2-byte marker frame. Bits 15–13 `110` is a cue point; `111` means output silence for the rest of the clip.
- The bitstream is read as **little-endian 16-bit words**, MSB first, through a 60-word buffer. Reads past the end of a frame return zeros, or stale words in fixed-size mode.
- The power envelope uses a cut-down standard-deviation table, and the noise fill draws one random word per band.
- The DCT tables are stored compressed: two of the rotation stages use averages of neighbouring table entries, and the 10-point core uses an index table.
- 16-bit additions wrap around instead of saturating.

[`tools/nx1_sbc.py`](tools/nx1_sbc.py) is a Python port of Nyquest's reference decoder. Its output is **bit-exact** against Nyquest's own decoder on all 510 type-3 clips in the three images. Its tables are in [`tools/nx1_sbc_tables.json`](tools/nx1_sbc_tables.json).

## Event Scripts (type 5)

Each script is a list of TLV records (`op`, `length`, payload). Observed records:

| Op | Len | Meaning (best guess) |
|---|---|---|
| `03` | 1 | Script header |
| `01` | 3 | u16 **wait** (ticks), u8 **value** (0–200), forming smooth ramps |
| `00` | 1 | Channel/output select |
| `04` | 4 | End of script |

The value ramps look like LED brightness fades timed to the music. This has not been confirmed on hardware.

## Tools

[`tools/decode_djtable.py`](tools/decode_djtable.py) unpacks an image. It needs Python 3 and nothing else.

```
python tools/decode_djtable.py DJTable-English.bin extracted
```

The output folder contains:

- `audio_NNN_t3.wav` and `audio_NNN_t2.wav`: the decoded audio (16-bit mono).
- `audio_NNN_tX.nxp`: each raw resource, header included.
- `script_NNN.txt`: the event scripts in readable form.
- `index.csv`: every resource's index, type, offset, size, sample count, rate and flags.

Decoding is plain Python and takes about a minute per image.

## How This Was Worked Out

1. **Structure.** Analysing which parts of the image look compressed (entropy) showed code, audio and scripts. The boot header and resource table were then found by hand.
2. **CPU.** A table-driven NDS32 disassembler (built from GNU binutils 2.42's opcode tables) decoded the program code. It showed that playback and decoding happen in the chip's built-in memory, not in the flash.
3. **Type 2.** This was cracked from the data alone. Silent blocks showed the block size, and the header byte turned out to work like the PlayStation 1's XA format. Nyquest's decoder confirmed it later.
4. **Chip.** The board photo, the datasheet and the codec list pointed to the Nyquest NX1.
5. **Type 3.** Nyquest's **SPI_Encoder 2.20** (from nyquest.com.tw, behind a login) has its decoder embedded inside `Nyquest.Audio.dll`, as `Nyquest.Audio.Decode.NX1.dll`. Its decode function was run on the extracted clips to get reference audio. Its .NET code was then converted to readable form and ported to Python, and the port was checked sample-for-sample against the reference.
