"""Make ui/hd_upscaled.bin: the arenas' textures upscaled, then repainted, by AI models (OpenTM2-Remastered, phase 1).

    py -I tools/art/hd_upscale.py extract "<disc>.cue" --work WORK
    py -I tools/art/hd_upscale.py upscale --work WORK --comfy http://127.0.0.1:8188 --comfy-dir COMFY_DATA
    py -I tools/art/hd_upscale.py caption --work WORK
    py -I tools/art/hd_upscale.py reimagine --work WORK --comfy ... --comfy-dir COMFY_DATA [--denoise 0.35]
    py -I tools/art/hd_upscale.py pack --work WORK --out "<game>/ui/hd_upscaled.bin"

extract: every 4/8-bit TIM of each arena pack (/TMS/<arena>.TMS, the TXSP container the game parses at 0x80019C40)
  as a PNG (palette 0, see-through pixels filled from their neighbors so the model sees no black holes) plus
  WORK/manifest.json with the key vplus/hd_textures.c looks it up by: the CRC-32 of the TIM's bytes as the runtime
  measures them (8 + the CLUT block + the larger of the image block and 12 + its pixels).
upscale: each PNG through a ComfyUI upscale model (default 4x-UltraSharp), in batches over ComfyUI's HTTP API.
  COMFY_DATA is the host folder holding ComfyUI's input/ and output/ (the container mounts them).
caption: each texture described by Qwen2.5-VL with its arena for context (WORK/captions.json): the repaint's prompt.
reimagine: each upscaled texture repainted by Z-Image Turbo (img2img at a light denoise, its caption as the prompt)
  into WORK/re/: new detail, the same layout and colors.
pack: each picture (repainted, else upscaled) at the scale the renderer's cells allow (power-of-two, at most 512: the
  8192 atlas, PSY-Z patch 34), as JPEG, written as "TM2H" version 2.

Needs Pillow (a venv). The output is made from the player's own disc: game content, never committed or published.
"""
import argparse
import json
import re
import struct
import sys
import time
import urllib.request
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/disc"))
from cdimage import CdImage  # noqa: E402
import tim as timmod  # noqa: E402

ARENAS = ("BURB", "DEN", "DISH", "FREEWAY", "GLACIER", "GLACIER2", "HKONG", "ISLANDS", "PARIS", "PARIS2", "ROOF",
          "ROOF2", "SROOF", "SWAMP")
CELL = 512  # the renderer's small cells (PSY-Z HD_SMALL, psyz-34)


def crc32(b):
    return zlib.crc32(b) & 0xFFFFFFFF


def txsp_tims(data):
    """(index, TIM bytes as the runtime measures them) for each entry of a TXSP container."""
    if data[:4] != b"TXSP":
        return
    count = struct.unpack_from("<I", data, 12)[0]
    at = 16 + 4 * count
    for k in range(count):
        if at + 4 > len(data):
            return
        size = struct.unpack_from("<I", data, at)[0]
        t = at + 4
        at = t + (size & ~3)
        if struct.unpack_from("<I", data, t)[0] != 0x10:
            continue
        flags = struct.unpack_from("<I", data, t + 4)[0]
        p, clut_len = t + 8, 0
        if flags & 8:
            clut_len = struct.unpack_from("<I", data, p)[0]
            p += clut_len
        pix_len, _, _, w16, h = struct.unpack_from("<I4H", data, p)
        need = 12 + w16 * h * 2
        nbytes = 8 + clut_len + max(pix_len, need)
        yield k, flags & 3, data[t:t + nbytes]


def fill_holes(rgba, w, h, passes=4):
    """See-through pixels take their seen neighbors' average color (as uibuild.c's hd_textures)."""
    px = [list(rgba[i:i + 4]) for i in range(0, len(rgba), 4)]
    for _ in range(passes):
        nxt = [p[:] for p in px]
        for y in range(h):
            for x in range(w):
                if px[y * w + x][3]:
                    continue
                s, c = [0, 0, 0], 0
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        xx, yy = x + dx, y + dy
                        if 0 <= xx < w and 0 <= yy < h and px[yy * w + xx][3]:
                            for q in range(3):
                                s[q] += px[yy * w + xx][q]
                            c += 1
                if c:
                    nxt[y * w + x] = [s[0] // c, s[1] // c, s[2] // c, 1]
        px = nxt
    return bytes(v if i % 4 != 3 else (255 if v == 255 else 0) for p in px for i, v in enumerate(p))


def cmd_extract(a):
    work = Path(a.work)
    (work / "src").mkdir(parents=True, exist_ok=True)
    manifest = []
    with CdImage(a.disc) as cd:
        for arena in ARENAS:
            f = cd.find(f"/TMS/{arena}.TMS")
            if not f:
                print(f"{arena}: not on the disc", file=sys.stderr)
                continue
            data = cd.read(f)
            n = 0
            for k, mode, raw in txsp_tims(data):
                if mode not in (0, 1):
                    continue  # (16-bit: not replaced by the runtime)
                t, _ = timmod.parse(raw, 0)
                if max(t.width, t.height) * 2 > CELL:
                    continue  # (too big for a cell even at 2x)
                name = f"{arena}_{k:03d}"
                rgba = fill_holes(t.rgba(0), t.width, t.height)
                timmod.write_png(work / "src" / f"{name}.png", t.width, t.height, rgba)
                manifest.append({"name": name, "crc": crc32(raw), "w": t.width, "h": t.height})
                n += 1
            print(f"{arena}: {n} textures")
    (work / "manifest.json").write_text(json.dumps(manifest, indent=0))
    print(f"{len(manifest)} textures in {work}")


def post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=60).read())


def cmd_upscale(a):
    work, comfy_dir = Path(a.work), Path(a.comfy_dir)
    manifest = json.loads((work / "manifest.json").read_text())
    stage = comfy_dir / "input" / "tm2hd"
    stage.mkdir(parents=True, exist_ok=True)
    out_dir = comfy_dir / "output" / "tm2hd"
    todo = [m for m in manifest if a.force or not (work / "up" / f"{m['name']}.png").exists()]
    (work / "up").mkdir(exist_ok=True)
    print(f"{len(todo)} to upscale with {a.model}")
    for b in range(0, len(todo), a.batch):
        batch = todo[b:b + a.batch]
        g = {"1": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": a.model},
                   "_meta": {"title": "Load the upscale model"}}}
        for i, m in enumerate(batch):
            (stage / f"{m['name']}.png").write_bytes((work / "src" / f"{m['name']}.png").read_bytes())
            li, ui, si = str(10 + 3 * i), str(11 + 3 * i), str(12 + 3 * i)
            g[li] = {"class_type": "LoadImage", "inputs": {"image": f"tm2hd/{m['name']}.png"},
                     "_meta": {"title": f"Load {m['name']}"}}
            g[ui] = {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["1", 0], "image": [li, 0]},
                     "_meta": {"title": f"Upscale {m['name']}"}}
            g[si] = {"class_type": "SaveImage", "inputs": {"images": [ui, 0], "filename_prefix": f"tm2hd/{m['name']}"},
                     "_meta": {"title": f"Save {m['name']}"}}
        pid = post(f"{a.comfy}/prompt", {"prompt": g})["prompt_id"]
        while True:
            time.sleep(1)
            h = json.loads(urllib.request.urlopen(f"{a.comfy}/history/{pid}", timeout=60).read())
            if pid in h and h[pid].get("status", {}).get("completed") is not None:
                break
        if not h[pid]["status"].get("completed"):
            sys.exit(f"batch {b // a.batch}: ComfyUI failed: {h[pid]['status']}")
        for m in batch:  # (SaveImage numbers its files: the newest one)
            got = sorted(out_dir.glob(f"{m['name']}_*.png"))
            if not got:
                sys.exit(f"{m['name']}: no output")
            (work / "up" / f"{m['name']}.png").write_bytes(got[-1].read_bytes())
            for f in got:
                f.unlink()
            (stage / f"{m['name']}.png").unlink()
        print(f"  {min(b + a.batch, len(todo))}/{len(todo)}", flush=True)


def gen_size(w, h, long_side=1024):
    """The size to repaint a w x h texture at: its long side long_side (the short one 256 at least, twice long_side at
    most), a multiple of 16."""
    s = max(long_side / max(w, h), 256 / min(w, h))
    s = min(s, 2 * long_side / max(w, h))
    return max(16, round(w * s / 16) * 16), max(16, round(h * s / 16) * 16)


def cmd_reimagine(a):
    """WORK/re/<name>.png: each upscaled texture repainted by Z-Image Turbo (img2img, its caption as the prompt)."""
    work, comfy_dir = Path(a.work), Path(a.comfy_dir)
    manifest = json.loads((work / "manifest.json").read_text())
    caps = json.loads((work / "captions.json").read_text())
    stage = comfy_dir / "input" / "tm2re"
    stage.mkdir(parents=True, exist_ok=True)
    out_dir = comfy_dir / "output" / "tm2re_all"
    (work / "re").mkdir(exist_ok=True)
    todo = [m for m in manifest if m["name"] in caps and (a.force or not (work / "re" / f"{m['name']}.png").exists())]
    if a.only:
        todo = [m for m in todo if m["name"].startswith(tuple(a.only.split(",")))]
    print(f"{len(todo)} to repaint at denoise {a.denoise}", flush=True)
    for b in range(0, len(todo), a.batch):
        batch = todo[b:b + a.batch]
        g = {
            "1": {"class_type": "UNETLoader", "inputs": {"unet_name": a.unet, "weight_dtype": a.weight_dtype},
                  "_meta": {"title": "Load Z-Image Turbo"}},
            "2": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3.0},
                  "_meta": {"title": "Sampling shift"}},
            "3": ({"class_type": "CLIPLoaderGGUF", "inputs": {"clip_name": a.clip, "type": "lumina2"},
                   "_meta": {"title": "Load the text encoder (GGUF)"}} if a.clip.endswith(".gguf") else
                  {"class_type": "CLIPLoader", "inputs": {"clip_name": a.clip, "type": "lumina2", "device": "default"},
                   "_meta": {"title": "Load the text encoder"}}),
            "4": {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}, "_meta": {"title": "Load VAE"}},
        }
        for i, m in enumerate(batch):
            n = m["name"]
            (stage / f"{n}.png").write_bytes((work / "up" / f"{n}.png").read_bytes())
            w, h = gen_size(m["w"], m["h"], a.size)
            k = 10 + 10 * i
            ids = [str(k + j) for j in range(8)]
            g[ids[0]] = {"class_type": "LoadImage", "inputs": {"image": f"tm2re/{n}.png"}, "_meta": {"title": f"Load {n}"}}
            g[ids[1]] = {"class_type": "ImageScale", "inputs": {"image": [ids[0], 0], "upscale_method": "lanczos",
                         "width": w, "height": h, "crop": "disabled"}, "_meta": {"title": f"Resize {n}"}}
            g[ids[2]] = {"class_type": "VAEEncode", "inputs": {"pixels": [ids[1], 0], "vae": ["4", 0]},
                         "_meta": {"title": f"Encode {n}"}}
            g[ids[3]] = {"class_type": "CLIPTextEncode", "inputs": {"text": caps[n], "clip": ["3", 0]},
                         "_meta": {"title": f"Prompt {n}"}}
            g[ids[4]] = {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": [ids[3], 0]},
                         "_meta": {"title": f"Empty negative {n}"}}
            g[ids[5]] = {"class_type": "KSampler", "inputs": {
                "model": ["2", 0], "positive": [ids[3], 0], "negative": [ids[4], 0], "latent_image": [ids[2], 0],
                "seed": a.seed, "steps": a.steps, "cfg": 1.0, "sampler_name": "res_multistep", "scheduler": "simple",
                "denoise": a.denoise}, "_meta": {"title": f"Repaint {n}"}}
            g[ids[6]] = {"class_type": "VAEDecode", "inputs": {"samples": [ids[5], 0], "vae": ["4", 0]},
                         "_meta": {"title": f"Decode {n}"}}
            g[ids[7]] = {"class_type": "SaveImage", "inputs": {"images": [ids[6], 0], "filename_prefix": f"tm2re_all/{n}"},
                         "_meta": {"title": f"Save {n}"}}
        pid = post(f"{a.comfy}/prompt", {"prompt": g})["prompt_id"]
        while True:
            time.sleep(2)
            h = json.loads(urllib.request.urlopen(f"{a.comfy}/history/{pid}", timeout=60).read())
            if pid in h and h[pid].get("status", {}).get("completed") is not None:
                break
        if not h[pid]["status"].get("completed"):
            sys.exit(f"batch {b // a.batch}: ComfyUI failed: {h[pid]['status']}")
        for m in batch:
            got = sorted(out_dir.glob(f"{m['name']}_*.png"))
            if not got:
                sys.exit(f"{m['name']}: no output")
            (work / "re" / f"{m['name']}.png").write_bytes(got[-1].read_bytes())
            for f in got:
                f.unlink()
            (stage / f"{m['name']}.png").unlink()
        print(f"  {min(b + a.batch, len(todo))}/{len(todo)}", flush=True)


ARENA_PLACES = {
    "BURB": "a suburban neighborhood", "DEN": "a desert town", "DISH": "a satellite dish base in the desert",
    "FREEWAY": "a Los Angeles freeway", "GLACIER": "an Antarctic research base", "GLACIER2": "an Antarctic research base",
    "HKONG": "Hong Kong streets", "ISLANDS": "tropical islands", "PARIS": "Paris streets", "PARIS2": "Paris streets",
    "ROOF": "New York rooftops", "ROOF2": "New York rooftops", "SROOF": "New York rooftops", "SWAMP": "a swamp",
}
CAPTION_ASK = (
    "This image is a texture used on a 3D model in a video game level set in {place}. In at most 30 words, describe "
    "only what is clearly visible: the material or surface, any objects, and the main colors. Do not guess hidden "
    "things, do not invent readable text, and do not mention resolution, pixels, games or textures. Answer with "
    "comma-separated phrases only.")
CAPTION_SUFFIX = ", highly detailed, sharp focus, realistic materials"
CAPTION_DROP = re.compile(r"\b(low[- ]resolution|pixelated|pixel(s|ated)?|blurry|texture( map)?|video game|game|"
                          r"playstation|1996|not tileable|tileable surface|tileable)\b", re.I)


def clean_caption(text):
    """The model's phrases without negations, repeats or words that pull toward a low-resolution look."""
    text = CAPTION_DROP.sub("", " ".join(text.split()))
    seen, out = set(), []
    for ph in (re.sub(r"\s{2,}", " ", p).strip(" .") for p in text.split(",")):
        low = ph.lower()
        if not ph or low.startswith(("no ", "not ", "possibly", "indistinct", "blurred", "unclear")) or low in seen:
            continue
        seen.add(low)
        out.append(ph)
    return ", ".join(out[:14]) + CAPTION_SUFFIX


def cmd_caption(a):
    """WORK/captions.json: a prompt per texture, from a vision-language model (Qwen2.5-VL) on the upscaled picture."""
    import torch
    from PIL import Image
    from transformers import AutoProcessor, Qwen2_5_VLForConditionalGeneration
    work = Path(a.work)
    manifest = json.loads((work / "manifest.json").read_text())
    path = work / a.out
    caps = json.loads(path.read_text()) if path.exists() else {}
    model = Qwen2_5_VLForConditionalGeneration.from_pretrained(a.vlm, torch_dtype=torch.bfloat16, device_map="cuda")
    proc = AutoProcessor.from_pretrained(a.vlm, min_pixels=128 * 28 * 28, max_pixels=512 * 28 * 28)
    todo = [m for m in manifest if m["name"] not in caps]
    if a.sample:  # (a spread of every arena: to check the prompts)
        todo = todo[::max(1, len(todo) // a.sample)][:a.sample]
    print(f"{len(todo)} to describe with {a.vlm}", flush=True)
    for b in range(0, len(todo), a.batch):
        batch = todo[b:b + a.batch]
        imgs, texts = [], []
        for m in batch:
            im = Image.open(work / "up" / f"{m['name']}.png").convert("RGB")
            if min(im.size) < 336:  # (small pictures: a size the model reads well)
                s = min(336 / min(im.size), 1024 / max(im.size))
                im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
            imgs.append(im)
            place = ARENA_PLACES.get(m["name"].rsplit("_", 1)[0], "a city")
            msg = [{"role": "user", "content": [{"type": "image"}, {"type": "text", "text": CAPTION_ASK.format(place=place)}]}]
            texts.append(proc.apply_chat_template(msg, tokenize=False, add_generation_prompt=True))
        proc.tokenizer.padding_side = "left"
        inp = proc(text=texts, images=imgs, return_tensors="pt", padding=True).to("cuda")
        with torch.no_grad():
            out = model.generate(**inp, max_new_tokens=60, do_sample=False)
        for m, o in zip(batch, proc.batch_decode(out[:, inp.input_ids.shape[1]:], skip_special_tokens=True)):
            caps[m["name"]] = clean_caption(o)
        path.write_text(json.dumps(caps, indent=0))
        print(f"  {min(b + a.batch, len(todo))}/{len(todo)}  {batch[0]['name']}: {caps[batch[0]['name']]}", flush=True)


def pack_scale(w, h):
    """The scale a w x h texture is drawn at: the largest power of two up to 8 that fits a cell (2 at least)."""
    s = 8
    while s > 2 and max(w, h) * s > CELL:
        s //= 2
    return s


def cmd_pack(a):
    """"TM2H" version 2: count, then per texture its key (CRC-32), the picture's width and height, its JPEG's length
    and the JPEG. Colors only: the PS1 texel keeps deciding see-through and semi-transparency. Each texture's repainted
    picture (WORK/re) when there, else its upscale (WORK/up)."""
    import io
    from PIL import Image
    work = Path(a.work)
    manifest = json.loads((work / "manifest.json").read_text())
    recs, kinds = [], {"re": 0, "up": 0}
    for m in manifest:
        src = next((work / d / f"{m['name']}.png" for d in ("re", "up") if (work / d / f"{m['name']}.png").exists()), None)
        if src is None:
            continue
        kinds[src.parent.name] += 1
        w, h = m["w"], m["h"]
        s = pack_scale(w, h)
        if max(w, h) * s > CELL:
            continue
        pic = Image.open(src).convert("RGB").resize((w * s, h * s), Image.LANCZOS)
        b = io.BytesIO()
        pic.save(b, "JPEG", quality=a.quality, subsampling=0)
        recs.append((m["crc"], w * s, h * s, b.getvalue()))
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "wb") as f:
        f.write(struct.pack("<3I", 0x48324D54, 2, len(recs)))
        for crc, w, h, jpg in recs:
            f.write(struct.pack("<I2HI", crc, w, h, len(jpg)))
            f.write(jpg)
    print(f"{len(recs)} pictures ({kinds['re']} repainted, {kinds['up']} upscaled), "
          f"{out.stat().st_size // 1024 // 1024} MB -> {out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("disc")
    e.add_argument("--work", required=True)
    u = sub.add_parser("upscale")
    u.add_argument("--work", required=True)
    u.add_argument("--comfy", default="http://127.0.0.1:8188")
    u.add_argument("--comfy-dir", required=True, help="host folder with ComfyUI's input/ and output/")
    u.add_argument("--model", default="4x-UltraSharp.pth")
    u.add_argument("--batch", type=int, default=48)
    u.add_argument("--force", action="store_true")
    c = sub.add_parser("caption")
    c.add_argument("--work", required=True)
    c.add_argument("--vlm", default="Qwen/Qwen2.5-VL-3B-Instruct")
    c.add_argument("--batch", type=int, default=16)
    c.add_argument("--sample", type=int, default=0, help="only this many, spread over the arenas")
    c.add_argument("--out", default="captions.json")
    r = sub.add_parser("reimagine")
    r.add_argument("--work", required=True)
    r.add_argument("--comfy", default="http://127.0.0.1:8188")
    r.add_argument("--comfy-dir", required=True)
    r.add_argument("--denoise", type=float, default=0.35)
    r.add_argument("--seed", type=int, default=42)
    r.add_argument("--unet", default="z_image_turbo_bf16.safetensors")
    r.add_argument("--clip", default="Qwen3-4B-Q5_K_M.gguf", help="the text encoder (.gguf: ComfyUI-GGUF's loader)")
    r.add_argument("--batch", type=int, default=12)
    r.add_argument("--size", type=int, default=1024, help="the long side to repaint at")
    r.add_argument("--steps", type=int, default=8)
    r.add_argument("--weight-dtype", default="fp8_e4m3fn", help="UNETLoader weight_dtype (fp8 fits a 12 GB GPU)")
    r.add_argument("--only", default="", help="name prefixes, comma-separated (e.g. PARIS_,SWAMP_)")
    r.add_argument("--force", action="store_true")
    p = sub.add_parser("pack")
    p.add_argument("--work", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--quality", type=int, default=90)
    a = ap.parse_args()
    {"extract": cmd_extract, "upscale": cmd_upscale, "caption": cmd_caption, "reimagine": cmd_reimagine,
     "pack": cmd_pack}[a.cmd](a)


if __name__ == "__main__":
    main()
