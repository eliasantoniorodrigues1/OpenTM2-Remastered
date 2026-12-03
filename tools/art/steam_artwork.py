#!/usr/bin/env python3
"""The remaster's Steam library artwork (OpenTM2-Remastered), made from the player's own HD intro and title, and set on
the game's non-Steam shortcut.

    python -I tools/art/steam_artwork.py make GAME_FOLDER     (Pillow, numpy, ffmpeg: on the machine with them)
    python3 -I tools/art/steam_artwork.py install GAME_FOLDER  (the Python standard library only: on the Steam machine)

make: from GAME/ui/movies/TM2IN.mpg (the HD intro: its road under the burning sky) and TITLE.mpg (the HD title: its
  logo, cut out of the black), and docs/images/remaster-icon.png, writes GAME/steam_art/:
    capsule.png 600x900 (the library grid), wide.png 920x430 (recent games), hero.png 1920x620 (the game page's
    banner, without the logo: Steam lays logo.png over it), logo.png (the title's logo, see-through), icon.png 256.
  They are made from the player's own disc: game content, never committed or published.
install: each Steam account's shortcut (userdata/*/config/shortcuts.vdf) that starts GAME/OpenTM2.exe or tm2pc.exe
  gets the pictures in config/grid under its app id (<id>p.png, <id>.png, <id>_hero.png, <id>_logo.png), and, while
  Steam is closed, its icon set to steam_art/icon.png and its name to Twisted Metal 2 Remastered (only those strings
  changed; shortcuts.vdf.tm2r-backup kept). Steam shows them after a restart (or a switch between Game Mode and the
  desktop).
"""
import glob
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ART = {"capsule.png": "{}p.png", "wide.png": "{}.png", "hero.png": "{}_hero.png", "logo.png": "{}_logo.png"}
NAME = "Twisted Metal 2 Remastered"  # (the shortcut's name in the library)
ROAD_AT = 0.45  # seconds into the intro: the road under the burning sky
FONTS = ["/usr/share/fonts/opentype/urw-base35/NimbusSansNarrow-Bold.otf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]


# ---- make ----

def frame(mpg, at, out):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", str(at), "-i", str(mpg), "-frames:v", "1", str(out)],
                   check=True)


def make(game):
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    movies, out = game / "ui/movies", game / "steam_art"
    for n in ("TM2IN.mpg", "TITLE.mpg"):
        if not (movies / n).exists():
            sys.exit(f"{movies / n}: not there (tools/art/intro_hd.py makes it)")
    out.mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp())
    frame(movies / "TM2IN.mpg", ROAD_AT, tmp / "road.png")
    frame(movies / "TITLE.mpg", 0, tmp / "title.png")
    road = Image.open(tmp / "road.png").convert("RGB")
    title = np.asarray(Image.open(tmp / "title.png").convert("RGB"), np.float32) / 255
    shutil.rmtree(tmp)

    # the logo: the title's picture above its copyright line, its black made see-through (the light kept as is)
    H = title.shape[0]
    pic = title[: int(0.84 * H)]
    lum = pic.max(2)
    a = np.clip((lum - 0.045) / 0.18, 0, 1)
    a = np.asarray(Image.fromarray((a * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.2)), np.float32) / 255
    rgb = np.clip(pic / np.maximum(a[..., None], 1e-3), 0, 1)  # (un-premultiplied: no dark fringe over a light picture)
    ys, xs = np.nonzero(a > 0.08)
    box = (max(xs.min() - 8, 0), max(ys.min() - 8, 0), xs.max() + 9, ys.max() + 9)
    logo = Image.fromarray((np.dstack([rgb, a]) * 255 + 0.5).astype(np.uint8), "RGBA").crop(box)
    logo.save(out / "logo.png")

    def font(size):
        for p in FONTS:
            if Path(p).exists():
                return ImageFont.truetype(p, size)
        return ImageFont.load_default()

    def shade(img, top=0.0, bottom=0.75):
        """darker toward the bottom (and a little overall), so the logo and the words read"""
        w, h = img.size
        g = np.linspace(top, bottom, h, dtype=np.float32)[:, None, None] ** 1.3
        px = np.asarray(img, np.float32) / 255 * 0.85
        return Image.fromarray(((px * (1 - g)) * 255 + 0.5).astype(np.uint8))

    def cover(img, w, h, y_frac=0.5):
        """img scaled to cover w x h, cut at y_frac of its spare height"""
        k = max(w / img.width, h / img.height)
        im = img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS)
        x0, y0 = (im.width - w) // 2, int((im.height - h) * y_frac)
        return im.crop((x0, y0, x0 + w, y0 + h))

    def badge(canvas, cx, cy, size):
        """REMASTERED: white letters on a dark bar edged in orange (as the icon's)"""
        f = font(size)
        d = ImageDraw.Draw(canvas)
        word = "REMASTERED"
        sp = size * 0.12
        widths = [d.textlength(ch, font=f) for ch in word]
        tw = sum(widths) + sp * (len(word) - 1)
        pw, ph = tw + size * 1.2, size * 1.55
        x0, y0 = cx - pw / 2, cy - ph / 2
        d.rectangle([x0, y0, x0 + pw, y0 + ph], fill=(255, 128, 20))
        e = max(2, size // 12)
        d.rectangle([x0 + e, y0 + e, x0 + pw - e, y0 + ph - e], fill=(18, 13, 12))
        bb = f.getbbox(word)
        x, y = cx - tw / 2, cy - (bb[1] + bb[3]) / 2
        for ch, w in zip(word, widths):
            d.text((x, y), ch, font=f, fill=(255, 248, 235))
            x += w + sp

    def place(canvas, cx, cy, width):
        lg = logo.resize((round(width), round(width * logo.height / logo.width)), Image.LANCZOS)
        canvas.alpha_composite(lg, (round(cx - lg.width / 2), round(cy - lg.height / 2)))
        return lg.height

    # the grid capsule 600x900: the road, the logo over it, REMASTERED under the logo
    cap = shade(cover(road, 600, 900, 0.5), 0.2, 0.85).convert("RGBA")
    lh = place(cap, 300, 330, 560)
    badge(cap, 300, 330 + lh / 2 + 50, 34)
    cap.convert("RGB").save(out / "capsule.png")

    # the wide capsule 920x430
    wide = shade(cover(road, 920, 430, 0.45), 0.25, 0.8).convert("RGBA")
    lh = place(wide, 460, 180, 340)
    badge(wide, 460, 180 + lh / 2 + 30, 22)
    wide.convert("RGB").save(out / "wide.png")

    # the hero 1920x620: the road and the sky alone (the logo is Steam's, over it)
    cover(road, 1920, 620, 0.42).save(out / "hero.png")

    Image.open(ROOT / "docs/images/remaster-icon.png").resize((256, 256), Image.LANCZOS).save(out / "icon.png")
    print(f"{out}: " + ", ".join(sorted(p.name for p in out.glob("*.png"))))


# ---- install (the standard library only) ----

def parse_map(data, pos):
    """one binary VDF map from pos: (dict, the position after it)"""
    result = {}
    while True:
        kind = data[pos]
        pos += 1
        if kind == 0x08:
            return result, pos
        end = data.index(b"\x00", pos)
        key = data[pos:end].decode("utf-8", "replace").lower()
        pos = end + 1
        if kind == 0x00:
            result[key], pos = parse_map(data, pos)
        elif kind == 0x01:
            end = data.index(b"\x00", pos)
            result[key] = data[pos:end].decode("utf-8", "replace")
            pos = end + 1
        elif kind in (0x02, 0x03):
            result[key] = struct.unpack_from("<i" if kind == 0x02 else "<f", data, pos)[0]
            pos += 4
        elif kind == 0x07:
            result[key] = struct.unpack_from("<Q", data, pos)[0]
            pos += 8
        else:
            raise ValueError("unknown VDF field type 0x%02x" % kind)


def shortcuts(vdf):
    data = open(vdf, "rb").read()
    if not data or data[0] != 0x00:
        return []
    root, _ = parse_map(data, 1 + data.index(b"\x00", 1))
    return list(root.values())


def steam_running():
    try:
        return subprocess.run(["pgrep", "-x", "steam"], stdout=subprocess.DEVNULL).returncode == 0
    except OSError:
        return True  # (can't tell: shortcuts.vdf left alone)


def set_string(vdf, appid, name, value):
    """one shortcut's string field (icon, appname) replaced in place: True if it changed"""
    data = open(vdf, "rb").read()
    marker = b"\x02appid\x00" + struct.pack("<I", appid)
    start = data.find(marker)
    if start < 0:
        return False
    nxt = data.find(b"\x02appid\x00", start + len(marker))
    end = nxt if nxt >= 0 else len(data)
    key = b"\x01" + name.encode() + b"\x00"
    field = data.find(key, start, end)
    if field < 0:
        return False
    v0 = field + len(key)
    v1 = data.index(b"\x00", v0)
    new = value.encode("utf-8")
    if data[v0:v1] == new:
        return False
    backup = vdf + ".tm2r-backup"
    if not os.path.exists(backup):
        shutil.copyfile(vdf, backup)
    with open(vdf + ".tmp", "wb") as f:
        f.write(data[:v0] + new + data[v1:])
    os.replace(vdf + ".tmp", vdf)
    return True


def install(game):
    game = os.path.realpath(game)
    art = os.path.join(game, "steam_art")
    if not all(os.path.isfile(os.path.join(art, n)) for n in ART):
        sys.exit(f"no artwork in {art}: run 'make' first")
    targets = {os.path.join(game, n) for n in ("OpenTM2.exe", "tm2pc.exe")}
    icon = os.path.join(art, "icon.png")
    can_edit = not steam_running()
    seen, done, pending = set(), 0, False
    for root in ("~/.local/share/Steam", "~/.steam/steam", "~/.var/app/com.valvesoftware.Steam/.local/share/Steam"):
        for vdf in glob.glob(os.path.join(os.path.expanduser(root), "userdata", "*", "config", "shortcuts.vdf")):
            vdf = os.path.realpath(vdf)
            if vdf in seen:
                continue
            seen.add(vdf)
            try:
                entries = shortcuts(vdf)
            except (OSError, ValueError, IndexError, struct.error) as e:
                print(f"{vdf}: skipped ({e})")
                continue
            for e in entries:
                exe = str(e.get("exe", "")).strip().strip('"')
                if not exe or os.path.realpath(os.path.expanduser(exe)) not in targets:
                    continue
                appid = e.get("appid", 0) & 0xFFFFFFFF
                if not appid:
                    continue
                grid = os.path.join(os.path.dirname(vdf), "grid")
                os.makedirs(grid, exist_ok=True)
                for src, dst in ART.items():
                    shutil.copyfile(os.path.join(art, src), os.path.join(grid, dst.format(appid)))
                print(f"\"{e.get('appname', '?')}\" (app id {appid}): artwork in {grid}")
                done += 1
                for field, value in (("icon", icon), ("appname", NAME)):
                    if e.get(field) == value:
                        continue
                    if not can_edit:
                        pending = True
                    elif set_string(vdf, appid, field, value):
                        print(f"  its {field}: {value}")
    if pending:
        print("Steam is open: the shortcut's icon and name are left as they are. Close Steam and run this again to set "
              "them.")
    if not done:
        print(f"No Steam shortcut starts {game}/OpenTM2.exe yet: add it (Add a Non-Steam Game) and run this again.")


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ("make", "install"):
        sys.exit(__doc__.strip())
    (make if sys.argv[1] == "make" else install)(Path(sys.argv[2]) if sys.argv[1] == "make" else sys.argv[2])


if __name__ == "__main__":
    main()
