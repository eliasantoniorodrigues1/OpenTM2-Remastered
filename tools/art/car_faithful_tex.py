#!/usr/bin/env python3
"""The faithful HD cars' textures (OpenTM2 Remastered): each TMS image of a car 4x (4x-UltraSharp), the larger ones
(64 x 64 and up: the body sheets) lightly repainted by Z-Image Turbo (img2img at --denoise, the car described), the
dark areas (windows, cabins) kept from the plain upscale (a repaint invents drivers and reflections there), then
the atlas of tools/art/car_original.py rebuilt at 8x its size, its layout kept (the UVs stay the original's).

    python -I tools/art/car_faithful_tex.py --car work/cars/ST --dir WORK/ST --comfy-dir COMFY_DATA [--denoise 0.3]

WORK/ST holds car_original.py's ST_orig.png; writes tex<k>.png, up<k>.png, re<k>.png and ST_hd_atlas.png there.
ComfyUI (http://127.0.0.1:8188) with 4x-UltraSharp.pth, z_image_turbo_bf16, Qwen3-4B-Q5_K_M.gguf and ae.safetensors.
"""
import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from car_original import tms_images  # noqa: E402

DESCRIBE = {
    "RK": "an orange muscle car with black stripes", "HH": "a black monster truck with red flames and a skull",
    "OT": "a black and white police car with a gold star badge", "WH": "a brown armored military utility vehicle",
    "MG": "a red and black motorcycle with a skull", "PV": "a green dune buggy with a roll cage and a racing number",
    "TH": "a pink lowrider car with a white roof", "SP": "a white sports car with blue racing stripes",
    "IR": "a blue open-wheel race car with colorful sponsor decals", "AX": "huge black tires on a metal axle frame",
    "FL": "a yellow construction loader vehicle", "HS": "a purple and black hearse",
    "MN": "a dark armored tank truck", "BB": "a black ice cream truck with pink polka dots",
    "ST": "a white ice cream truck covered with round pink polka dots, an ice cream cone painted on the side",
}
PROMPT = ("texture sheet of {}, painted sheet metal, chrome trim, headlights, dark tinted glass windows, black rubber "
          "tires, clean sharp edges, highly detailed, realistic materials")


def post(comfy, body):
    req = urllib.request.Request(f"{comfy}/prompt", data=json.dumps({"prompt": body}).encode(),
                                 headers={"Content-Type": "application/json"})
    pid = json.loads(urllib.request.urlopen(req, timeout=60).read())["prompt_id"]
    while True:
        time.sleep(1)
        h = json.loads(urllib.request.urlopen(f"{comfy}/history/{pid}", timeout=60).read())
        if pid in h and h[pid].get("status", {}).get("completed") is not None:
            if not h[pid]["status"]["completed"]:
                sys.exit(f"ComfyUI failed: {h[pid]['status']}")
            return


def filled(im):
    """see-through texels take their neighbours' colour (no dark halo when upscaled)"""
    a = np.asarray(im.convert("RGBA")).astype(np.float32)
    rgb, m = a[..., :3].copy(), (a[..., 3] > 0).astype(np.float32)
    pad = lambda x: np.pad(x, ((1, 1), (1, 1)) + ((0, 0),) * (x.ndim - 2), mode="edge")  # noqa: E731
    for _ in range(64):
        if m.min() > 0 or m.max() == 0:
            break
        s = sum(pad(rgb * m[..., None])[i:i + rgb.shape[0], j:j + rgb.shape[1]] for i in range(3) for j in range(3))
        c = sum(pad(m)[i:i + m.shape[0], j:j + m.shape[1]] for i in range(3) for j in range(3))
        grow = (m == 0) & (c > 0)
        rgb[grow] = s[grow] / c[grow][:, None]
        m = np.maximum(m, grow.astype(np.float32))
    return Image.fromarray(rgb.clip(0, 255).astype(np.uint8))


def fetch(cd, prefix):
    got = sorted((cd / "output" / "tm2car").glob(f"{prefix}_*.png"))
    if not got:
        sys.exit(f"{prefix}: no output")
    im = Image.open(got[-1]).convert("RGB")
    im.load()
    for f in got:
        f.unlink()
    return im


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--car", required=True)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--comfy", default="http://127.0.0.1:8188")
    ap.add_argument("--comfy-dir", required=True)
    ap.add_argument("--denoise", type=float, default=0.3)
    ap.add_argument("--scale", type=int, default=8)
    a = ap.parse_args()
    code = Path(a.car).name.upper()
    d, cd = Path(a.dir), Path(a.comfy_dir)
    stage = cd / "input" / "tm2car"
    stage.mkdir(parents=True, exist_ok=True)
    imgs = tms_images(Path(a.car + ".TMS").read_bytes())
    g = {"1": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": "4x-UltraSharp.pth"}, "_meta": {"title": "Upscaler"}}}
    for k, im in enumerate(imgs):
        im.save(d / f"tex{k}.png")
        filled(im).save(stage / f"{code}{k}.png")
        g[f"l{k}"] = {"class_type": "LoadImage", "inputs": {"image": f"tm2car/{code}{k}.png"}, "_meta": {"title": f"Load {k}"}}
        g[f"u{k}"] = {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["1", 0], "image": [f"l{k}", 0]},
                      "_meta": {"title": f"Upscale {k}"}}
        g[f"s{k}"] = {"class_type": "SaveImage", "inputs": {"images": [f"u{k}", 0], "filename_prefix": f"tm2car/{code}up{k}"},
                      "_meta": {"title": f"Save {k}"}}
    post(a.comfy, g)
    for k in range(len(imgs)):
        fetch(cd, f"{code}up{k}").save(d / f"up{k}.png")
        (stage / f"{code}{k}.png").unlink()
    print(f"{code}: {len(imgs)} upscaled", flush=True)
    for k, im in enumerate(imgs):
        up = Image.open(d / f"up{k}.png").convert("RGB")
        if im.width < 64 or im.height < 64:
            up.save(d / f"re{k}.png")
            continue
        W, H = im.width * a.scale, im.height * a.scale
        up.resize((W, H), Image.LANCZOS).save(stage / f"{code}re{k}.png")
        g = {
            "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "z_image_turbo_bf16.safetensors", "weight_dtype": "fp8_e4m3fn"}},
            "2": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3.0}},
            "3": {"class_type": "CLIPLoaderGGUF", "inputs": {"clip_name": "Qwen3-4B-Q5_K_M.gguf", "type": "lumina2"}},
            "4": {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}},
            "5": {"class_type": "LoadImage", "inputs": {"image": f"tm2car/{code}re{k}.png"}},
            "6": {"class_type": "VAEEncode", "inputs": {"pixels": ["5", 0], "vae": ["4", 0]}},
            "7": {"class_type": "CLIPTextEncode", "inputs": {"text": PROMPT.format(DESCRIBE.get(code, "a car")), "clip": ["3", 0]}},
            "8": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["7", 0]}},
            "9": {"class_type": "KSampler", "inputs": {"model": ["2", 0], "positive": ["7", 0], "negative": ["8", 0],
                  "latent_image": ["6", 0], "seed": 7, "steps": 8, "cfg": 1.0, "sampler_name": "res_multistep",
                  "scheduler": "simple", "denoise": a.denoise}},
            "10": {"class_type": "VAEDecode", "inputs": {"samples": ["9", 0], "vae": ["4", 0]}},
            "11": {"class_type": "SaveImage", "inputs": {"images": ["10", 0], "filename_prefix": f"tm2car/{code}re{k}"}},
        }
        post(a.comfy, g)
        re = fetch(cd, f"{code}re{k}").resize((W, H), Image.LANCZOS)
        (stage / f"{code}re{k}.png").unlink()
        # the dark areas (windows, cabins, tires' rubber) from the plain upscale
        lum = np.asarray(im.convert("RGB")).astype(np.float32).mean(2)
        r = max(3, a.scale * 2) | 1
        mask = Image.fromarray(((lum < 70) * 255).astype(np.uint8)).resize((W, H), Image.NEAREST)
        mask = mask.filter(ImageFilter.MaxFilter(r)).filter(ImageFilter.GaussianBlur(a.scale * 0.75))
        Image.composite(up.resize((W, H), Image.LANCZOS), re, mask).save(d / f"re{k}.png")
        print(f"{code}: image {k} repainted", flush=True)
    # the atlas: car_original.py's layout (pad 2, the images side by side, the colour tiles after) at --scale
    orig = Image.open(d / f"{code}_orig.png")
    K = a.scale
    hd = orig.convert("RGB").resize((orig.width * K, orig.height * K), Image.LANCZOS)
    x, pad = 0, 2
    for k, im in enumerate(imgs):
        src = Image.open(d / f"re{k}.png").convert("RGB").resize((im.width * K, im.height * K), Image.LANCZOS)
        hd.paste(src, ((x + pad) * K, pad * K))
        x += im.width + 2 * pad
    hd.save(d / f"{code}_hd_atlas.png")
    print(f"{code}: atlas {hd.size}")


if __name__ == "__main__":
    main()
