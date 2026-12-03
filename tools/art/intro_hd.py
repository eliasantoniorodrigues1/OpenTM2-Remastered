#!/usr/bin/env python3
"""An HD movie for the runtime (OpenTM2-Remastered, src/runtime/movie.c): ui/movies/<NAME>.mpg shown in place of a disc
STR's pictures (its sound, timing and skip stay the disc's). Made for the intro, TM2IN.STR.

    python -I tools/art/intro_hd.py raw "<disc>.cue" --movie TM2IN --work WORK
    python -I tools/art/intro_hd.py upscale --work WORK --comfy http://127.0.0.1:8188 --comfy-dir COMFY_DATA
    python -I tools/art/intro_hd.py interp --work WORK --comfy ... --comfy-dir COMFY_DATA [--cuts 72]
    python -I tools/art/intro_hd.py encode --work WORK --out "<game>/ui/movies/TM2IN.mpg" [--title-from 72 --title-loop DIR]
    python -I tools/art/intro_hd.py title --title-loop DIR --out "<game>/ui/movies/TITLE.mpg"
    python -I tools/art/intro_hd.py movies "<disc>.cue" --work WORK --out "<game>/ui/movies" --comfy-dir COMFY_DATA \
        [--only SWEET,INTRO]

raw: the movie's raw sectors (WORK/movie.raw), and its frames as PPM (WORK/src/f_NNNN.ppm) by strdump
  (tools/art/strdump.c, built here with cc and the runtime's MDEC decoder).
upscale: the frames' compression blocks taken out (ffmpeg spp + hqdn3d: a 15 FPS MDEC movie's 8x8 blocks), then
  RealESRGAN x4 through ComfyUI, to WORK/up (1280 x 960). An img2img repaint was tried and left out: it makes up
  details that differ from frame to frame (graffiti, faces, lettering) and the movie flickers.
interp: RIFE 4.26 (ComfyUI's FrameInterpolate, Comfy-Org/Frame-Interpolation's rife_v4.26.safetensors in
  models/frame_interpolation) x4: 15 to 60 frames a second, in runs of 13 frames (a whole movie at once ran ComfyUI
  out of memory), never across a cut (--cuts: the first frame of each new shot). To WORK/hd.
encode: WORK/hd as MPEG-1 at 60 frames a second, no sound (pl_mpeg plays it; the sound is the disc's XA). With
  --title-from N, the frames from N on (TM2IN's: the title picture over black) are taken from the animated title's
  frames (tools/art/title_anim.py, 30 a second), the copyright line left out, so the intro meets the title screen.
movies: every other movie on the disc (the endings, the intro, the logos: 320 x 240, 15 a second), one by one: its
  frames with the blocks taken out, RealESRGAN x4 (1280 x 960), as MPEG-1 at 30 a second (each frame twice: MPEG-1
  has no 15) in OUT/<NAME>.mpg. Its frames are deleted once it is made (a movie's are a few GB); one stopped goes on
  from its last upscaled frame. Higher resolution only: no frames made in between.
title: the animated title's frames as the title screen's loop (src/ui/options.c plays it, 30 a second, round and
  round): MPEG-1 at 1280 x 960.

Needs Pillow and ffmpeg. The output is made from the player's own disc: game content, never committed or published.
"""
import argparse
import json
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/disc"))
from cdimage import RAW, CdImage  # noqa: E402

SRC_FPS, MULT, W, H = 15, 4, 1280, 960


def run_graph(comfy, g):
    req = urllib.request.Request(comfy + "/prompt", json.dumps({"prompt": g}).encode(),
                                 {"Content-Type": "application/json"})
    pid = json.loads(urllib.request.urlopen(req).read())["prompt_id"]
    while True:
        time.sleep(3)
        h = json.loads(urllib.request.urlopen(f"{comfy}/history/{pid}").read())
        if pid in h and h[pid]["status"].get("completed") is not None:
            if h[pid]["status"]["status_str"] != "success":
                sys.exit(f"ComfyUI: {h[pid]['status']}")
            return


def cmd_raw(a):
    work = Path(a.work)
    (work / "src").mkdir(parents=True, exist_ok=True)
    with CdImage(a.disc) as cd:
        f = cd.find(f"/MOVIES/{a.movie}.STR")
        if not f:
            sys.exit(f"/MOVIES/{a.movie}.STR: not on the disc")
        with open(work / "movie.raw", "wb") as o:
            for i in range((f.size + 2047) // 2048):
                cd._f.seek((f.lba + i) * RAW)
                o.write(cd._f.read(RAW))
    exe = work / "strdump"
    subprocess.run(["cc", "-O2", f"-I{ROOT}/src/runtime", str(ROOT / "tools/art/strdump.c"),
                    str(ROOT / "src/runtime/mdec.c"), "-o", str(exe), "-lm"], check=True)
    subprocess.run([str(exe), str(work / "movie.raw"), str(work / "src/f")], check=True)


def cmd_upscale(a):
    from PIL import Image
    work, inp = Path(a.work), Path(a.comfy_dir) / "input"
    db = work / "deblock"
    db.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", str(SRC_FPS), "-start_number", "0", "-i",
                    str(work / "src/f_%04d.ppm"), "-start_number", "0", "-vf", "spp=5:8,hqdn3d=1:1:3:3",
                    str(db / "d_%04d.png")], check=True)
    frames = sorted(db.glob("d_*.png"))
    names = []
    for p in frames:
        n = f"intro_h_{p.stem[2:]}.png"
        Image.open(p).convert("RGB").resize((W // 2, H // 2), Image.BICUBIC).save(inp / n)
        names.append(n)
    for s in range(0, len(names), 20):
        g = {"m": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": a.model}, "_meta": {"title": "Model"}}}
        for i, n in enumerate(names[s:s + 20]):
            g[f"l{i}"] = {"class_type": "LoadImage", "inputs": {"image": n}, "_meta": {"title": n}}
            g[f"u{i}"] = {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["m", 0],
                          "image": [f"l{i}", 0]}, "_meta": {"title": "Upscale"}}
            g[f"r{i}"] = {"class_type": "ImageScale", "inputs": {"image": [f"u{i}", 0], "upscale_method": "lanczos",
                          "width": W, "height": H, "crop": "disabled"}, "_meta": {"title": "Resize"}}
            g[f"s{i}"] = {"class_type": "SaveImage", "inputs": {"images": [f"r{i}", 0],
                          "filename_prefix": f"intro_hd/up_{n[8:12]}"}, "_meta": {"title": "Save"}}
        run_graph(a.comfy, g)
        print(f"{min(s + 20, len(names))} of {len(names)}")
    up = work / "up"
    up.mkdir(exist_ok=True)
    for p in sorted((Path(a.comfy_dir) / "output/intro_hd").glob("up_*.png")):
        shutil.copy(p, up / f"u_{p.name[3:7]}.png")


def cmd_interp(a):
    work, inp, out = Path(a.work), Path(a.comfy_dir) / "input", Path(a.comfy_dir) / "output/intro_hd"
    up = sorted((work / "up").glob("u_*.png"))
    for p in up:
        shutil.copy(p, inp / f"intro_r_{p.stem[2:]}.png")
    n = len(up)
    cuts = sorted(set([0, n] + [int(c) for c in a.cuts.split(",") if c]))
    hd = work / "hd"
    if hd.exists():
        shutil.rmtree(hd)
    hd.mkdir()
    k = 0
    for c0, c1 in zip(cuts, cuts[1:]):  # each shot on its own
        s = c0
        while s < c1 - 1:
            e = min(s + 12, c1 - 1)
            prefix = f"rife_{s:04d}"
            g = {"m": {"class_type": "FrameInterpolationModelLoader", "inputs": {"model_name": a.model},
                       "_meta": {"title": "RIFE"}}}
            prev = None
            for i in range(s, e + 1):
                g[f"l{i}"] = {"class_type": "LoadImage", "inputs": {"image": f"intro_r_{i:04d}.png"},
                              "_meta": {"title": f"Frame {i}"}}
                if prev is None:
                    prev = [f"l{i}", 0]
                else:
                    g[f"b{i}"] = {"class_type": "ImageBatch", "inputs": {"image1": prev, "image2": [f"l{i}", 0]},
                                  "_meta": {"title": "Append"}}
                    prev = [f"b{i}", 0]
            g["i"] = {"class_type": "FrameInterpolate", "inputs": {"interp_model": ["m", 0], "images": prev,
                      "multiplier": MULT}, "_meta": {"title": "Interpolate"}}
            g["s"] = {"class_type": "SaveImage", "inputs": {"images": ["i", 0], "filename_prefix": f"intro_hd/{prefix}"},
                      "_meta": {"title": "Save"}}
            run_graph(a.comfy, g)
            fs = sorted(out.glob(f"{prefix}_*.png"))
            for p in fs if s == c0 else fs[1:]:  # (a run's first frame is the one before's last)
                shutil.copy(p, hd / f"f_{k:04d}.png")
                k += 1
            s = e
        # the shot's last frame held for the time up to the next shot's first
        for _ in range(MULT - 1 if c1 - c0 > 1 else MULT):
            shutil.copy(hd / f"f_{k - 1:04d}.png", hd / f"f_{k:04d}.png")
            k += 1
    print(f"{k} frames at {SRC_FPS * MULT} a second in {hd}")


def cmd_encode(a):
    import numpy as np
    from PIL import Image
    work = Path(a.work)
    hd = work / "hd"
    frames = sorted(hd.glob("f_*.png"))
    seq = work / "seq"
    if seq.exists():
        shutil.rmtree(seq)
    seq.mkdir()
    cut = a.title_from * MULT if a.title_from is not None else len(frames)
    for i, p in enumerate(frames):
        if i < cut:
            shutil.copy(p, seq / f"f_{i:04d}.png")
            continue
        t = Path(a.title_loop) / f"frame_{(i - cut) // 2:04d}.png"  # (the loop at 30 a second)
        px = np.asarray(Image.open(t).convert("RGB").resize((W, H), Image.LANCZOS), np.float32)
        y = np.arange(H)[:, None, None]
        m = np.clip((y - 0.86 * H) / (0.02 * H), 0, 1)  # the copyright line: not in the movie
        px = px * (1 - m) + np.median(px[: H // 10, : W // 5].reshape(-1, 3), 0) * m
        Image.fromarray(px.clip(0, 255).astype(np.uint8)).save(seq / f"f_{i:04d}.png")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", str(SRC_FPS * MULT), "-i",
                    str(seq / "f_%04d.png"), "-c:v", "mpeg1video", "-q:v", "2", "-bf", "0", "-g", "30", "-an", "-f",
                    "mpeg", a.out], check=True)
    print(f"{len(frames)} frames -> {a.out}")


def upscale_dir(a, src, dst, tag):
    """src's PNG frames x4 through ComfyUI into dst (u_NNNN.png), 24 at a time, the frames done skipped (a run stopped
    goes on); ComfyUI's input and output copies deleted as each batch is taken (its disk is small)"""
    inp, outd = Path(a.comfy_dir) / "input", Path(a.comfy_dir) / "output/movies_hd"
    dst.mkdir(exist_ok=True)
    todo = [p for p in sorted(src.glob("d_*.png")) if not (dst / f"u_{p.stem[2:]}.png").exists()]
    t0 = time.time()
    for s in range(0, len(todo), 24):
        batch = todo[s:s + 24]
        g = {"m": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": a.model}, "_meta": {"title": "Model"}}}
        for i, p in enumerate(batch):
            n = f"mv_{tag}_{p.stem[2:]}.png"
            shutil.copy(p, inp / n)
            g[f"l{i}"] = {"class_type": "LoadImage", "inputs": {"image": n}, "_meta": {"title": n}}
            g[f"u{i}"] = {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["m", 0],
                          "image": [f"l{i}", 0]}, "_meta": {"title": "Upscale"}}
            g[f"r{i}"] = {"class_type": "ImageScale", "inputs": {"image": [f"u{i}", 0], "upscale_method": "lanczos",
                          "width": W, "height": H, "crop": "disabled"}, "_meta": {"title": "Resize"}}
            g[f"s{i}"] = {"class_type": "SaveImage", "inputs": {"images": [f"r{i}", 0],
                          "filename_prefix": f"movies_hd/{tag}_{p.stem[2:]}"}, "_meta": {"title": "Save"}}
        run_graph(a.comfy, g)
        for p in batch:
            k = p.stem[2:]
            got = sorted(outd.glob(f"{tag}_{k}_*.png"))
            if not got:
                sys.exit(f"{tag} frame {k}: ComfyUI saved nothing")
            shutil.move(str(got[-1]), dst / f"u_{k}.png")
            for q in got[:-1]:
                q.unlink()
            (inp / f"mv_{tag}_{k}.png").unlink()
        done = s + len(batch)
        el = time.time() - t0
        print(f"  {tag}: {done} of {len(todo)} ({el / done:.2f} s a frame, {el / done * (len(todo) - done) / 60:.0f} "
              f"min left)", flush=True)


def cmd_movies(a):
    with CdImage(a.disc) as cd:
        names = [f.path.split("/")[-1].split(".")[0] for f in cd.files if f.path.startswith("/MOVIES/") and ".STR" in f.path]
    names = [n for n in names if n != "TM2IN"]  # (the intro's road: its own steps, interp and encode)
    if a.only:
        names = [n for n in names if n in a.only.upper().split(",")]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for name in names:
        if (out / f"{name}.mpg").exists():
            print(f"{name}: done before")
            continue
        work = Path(a.work) / name
        print(f"{name}:", flush=True)
        if not (work / "src").exists() or not any((work / "src").iterdir()):
            cmd_raw(argparse.Namespace(disc=a.disc, movie=name, work=str(work)))
        db = work / "deblock"
        if not db.exists() or len(list(db.glob("d_*.png"))) < len(list((work / "src").glob("f_*.ppm"))):
            db.mkdir(exist_ok=True)
            # (frames named by their own numbers: strdump's are in order with none missing)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", str(SRC_FPS), "-start_number", "0",
                            "-i", str(work / "src/f_%04d.ppm"), "-start_number", "0", "-vf",
                            "spp=5:8,hqdn3d=1:1:3:3", str(db / "d_%04d.png")], check=True)
        upscale_dir(a, db, work / "up", name)
        tmp = out / f"{name}.mpg.part"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", str(SRC_FPS), "-i",
                        str(work / "up/u_%04d.png"), "-r", "30", "-c:v", "mpeg1video", "-q:v", str(a.q), "-bf", "0",
                        "-g", "30", "-an", "-f", "mpeg", str(tmp)], check=True)
        tmp.rename(out / f"{name}.mpg")
        print(f"{name}: {out / name}.mpg ({(out / f'{name}.mpg').stat().st_size / 1e6:.0f} MB)", flush=True)
        if not a.keep:
            shutil.rmtree(work)


def cmd_title(a):
    frames = sorted(Path(a.title_loop).glob("frame_*.png"))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", "30", "-i",
                    str(Path(a.title_loop) / "frame_%04d.png"), "-vf", f"scale={W}:{H}:flags=lanczos", "-c:v",
                    "mpeg1video", "-q:v", "2", "-bf", "0", "-g", "30", "-an", "-f", "mpeg", a.out], check=True)
    print(f"{len(frames)} frames -> {a.out}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("raw")
    p.add_argument("disc")
    p.add_argument("--movie", default="TM2IN")
    p.add_argument("--work", required=True)
    for name in ("upscale", "interp"):
        p = sub.add_parser(name)
        p.add_argument("--work", required=True)
        p.add_argument("--comfy", default="http://127.0.0.1:8188")
        p.add_argument("--comfy-dir", required=True)
        if name == "upscale":
            p.add_argument("--model", default="RealESRGAN_x4plus.pth")
        else:
            p.add_argument("--model", default="rife_v4.26.safetensors")
            p.add_argument("--cuts", default="72", help="the first frame of each new shot (TM2IN: 72, the title)")
    p = sub.add_parser("encode")
    p.add_argument("--work", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--title-from", type=int, default=None)
    p.add_argument("--title-loop")
    p = sub.add_parser("movies")
    p.add_argument("disc")
    p.add_argument("--work", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--comfy", default="http://127.0.0.1:8188")
    p.add_argument("--comfy-dir", required=True)
    p.add_argument("--model", default="RealESRGAN_x4plus.pth")
    p.add_argument("--only", help="these movies alone (SWEET,INTRO)")
    p.add_argument("--q", type=int, default=3, help="MPEG-1 quality (2 best, larger files)")
    p.add_argument("--keep", action="store_true", help="the frames kept once the movie is made")
    p = sub.add_parser("title")
    p.add_argument("--title-loop", required=True)
    p.add_argument("--out", required=True)
    a = ap.parse_args()
    {"raw": cmd_raw, "upscale": cmd_upscale, "interp": cmd_interp, "encode": cmd_encode, "title": cmd_title,
     "movies": cmd_movies}[a.cmd](a)


if __name__ == "__main__":
    main()
