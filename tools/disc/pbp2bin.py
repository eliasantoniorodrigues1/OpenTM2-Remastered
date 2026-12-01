#!/usr/bin/env python3
"""Convert a single-disc PS1 EBOOT.PBP (popstation PSISOIMG) back to a raw .bin + .cue.

Usage: py tools/disc/pbp2bin.py <input.pbp> <output_dir> <basename>

For players whose copy is a PSP/PS Classics EBOOT.PBP: OpenTM2 reads only .cue/.bin.

The PSISOIMG holds the disc's TOC (at +0x800, 10-byte BCD entries) and an index of
16-sector blocks (at +0x4000, 32 bytes each: offset u32, length u16, ...). A block whose
length is 0x9300 is stored raw; any other length is raw-deflate compressed.
"""
import os
import struct
import sys
import zlib

SECTOR = 2352
BLOCK = 16 * SECTOR  # 0x9300


def bcd(b):
    return (b >> 4) * 10 + (b & 15)


def msf_to_lba(m, s, f):
    return (m * 60 + s) * 75 + f - 150


def main():
    src, out_dir, name = sys.argv[1], sys.argv[2], sys.argv[3]
    with open(src, "rb") as f:
        head = f.read(0x28)
        if head[:4] != b"\x00PBP":
            sys.exit("not a PBP file")
        psar = struct.unpack("<I", head[0x24:0x28])[0]
        f.seek(psar)
        hdr = f.read(0x100000)
        if hdr[:12] != b"PSISOIMG0000":
            sys.exit("not a single-disc PSISOIMG (multi-disc PSTITLEIMG is not handled)")

        # TOC: A0 (first track), A1 (last track), A2 (lead-out), then one entry per track.
        tracks, leadout = [], None
        for i in range(0x800, 0x800 + 10 * 102, 10):
            e = hdr[i:i + 10]
            if e[0] == 0:
                break
            point = e[2]
            m, s, fr = bcd(e[7]), bcd(e[8]), bcd(e[9])
            if point == 0xA2:
                leadout = msf_to_lba(m, s, fr)
            elif point < 0xA0:
                tracks.append((bcd(point), e[0] & 0x40 != 0, msf_to_lba(m, s, fr)))
        if not tracks or leadout is None:
            sys.exit("TOC not found")
        total = leadout

        os.makedirs(out_dir, exist_ok=True)
        bin_path = os.path.join(out_dir, name + ".bin")
        data_base = psar + 0x100000
        written = 0
        with open(bin_path, "wb") as out:
            for i in range(0x4000, 0x100000, 32):
                off, length = struct.unpack("<IH", hdr[i:i + 6])
                if length == 0 or written >= total * SECTOR:
                    break
                f.seek(data_base + off)
                raw = f.read(length)
                blk = raw if length == BLOCK else zlib.decompress(raw, -15)
                if len(blk) != BLOCK:
                    sys.exit(f"block {(i - 0x4000) // 32}: {len(blk)} bytes")
                blk = blk[: total * SECTOR - written]
                out.write(blk)
                written += len(blk)
        if written != total * SECTOR:
            sys.exit(f"image is {written // SECTOR} sectors, TOC says {total}")

    # Popstation keeps the pregaps inside the image: each audio track's 2 s pregap
    # sits right before its INDEX 01, as on the original disc.
    lines = [f'FILE "{name}.bin" BINARY']
    for num, is_data, lba in tracks:
        lines.append(f"  TRACK {num:02d} {'MODE2/2352' if is_data else 'AUDIO'}")
        if not is_data and lba >= 150:
            p = lba - 150
            lines.append(f"    INDEX 00 {p // 4500:02d}:{p // 75 % 60:02d}:{p % 75:02d}")
        lines.append(f"    INDEX 01 {lba // 4500:02d}:{lba // 75 % 60:02d}:{lba % 75:02d}")
    with open(os.path.join(out_dir, name + ".cue"), "w", newline="\r\n") as c:
        c.write("\n".join(lines) + "\n")
    print(f"{len(tracks)} tracks, {total} sectors -> {bin_path}")


if __name__ == "__main__":
    main()
