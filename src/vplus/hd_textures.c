/* The PC version's sharper battle textures (docs/FIRST_RUN_SETUP.md): ui/hd_arena.bin (the first-time setup's, from
 * the player's PC version: tools/art/hd_picks.txt) holds, for each chosen PS1 arena texture, its CRC-32 and the PC's
 * picture of it at twice the size. When the arena's pack is parsed (bitmapParseContainer(0x80019C40, 0)), each of its
 * TIMs found there is drawn with the PC picture's colors (Psyz_VideoSetTextureColorsHD, PSY-Z patch 19): the texel is
 * still the PS1's (see-through, semi-transparency, edges), only its color sharper.
 *
 * Nothing is taken on trust: a texture is replaced only once VRAM holds its pixels and its palette where its TIM says,
 * and when anything writes over either later (an animation, a scroll, another screen's pictures, a network state),
 * they are checked again: changed, the PS1's texture is drawn as it is. Settings: Video, Textures (settings_video.
 * textures: 0 the sharpest, 1 the PlayStation's only). Display only: the game is the same on every machine. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <psyz/video.h>
#include "runtime/runtime.h"
#include "runtime/gpu_backend.h"
#include "settings.h"
#define STB_IMAGE_STATIC
#define STB_IMAGE_IMPLEMENTATION
#define STBI_ONLY_JPEG
#define STBI_NO_STDIO
#include "stb_image.h"

uint32_t hd_crc32(const uint8_t *p, size_t n); /* assets/uibuild.c */
const char *ui_folder(void);

/* (OpenTM2-Remastered) ui/hd_upscaled.bin, when there, comes first: the same records for every arena texture, upscaled
 * and repainted by AI models (tools/art/hd_upscale.py) at up to 8x (a cell holding 512x512 at most: PSY-Z patch 34),
 * version 2: each picture a JPEG (colors only: the PS1 texel keeps its see-through and semi-transparency). Thousands of
 * pictures, so only their index is read at start; a picture's pixels are read from the file when its arena is parsed
 * and freed at the next one. The renderer's slots 16-167 hold a picture up to 512, 168-423 up to 256 (PSY-Z patch 37):
 * the biggest pictures get the 512 cells, the rest the 256 ones (a small texture's, an explosion's, too); when the 512
 * cells are taken a bigger picture is halved into a 256 one. */
enum { FIRST_SLOT = 16, MID_SLOTS = 152, SMALL_SLOTS = 256, SLOTS = MID_SLOTS + SMALL_SLOTS, MAX_PICS = 8192, CELL = 512,
       SMALL_CELL = 256 };

typedef struct { uint32_t crc; int w, h; long at; uint32_t jpeg; uint8_t *rgba; } Pic; /* (jpeg: its length, 0: RGBA) */
static Pic pics[MAX_PICS];
static int npics = -1; /* (-1: the file not read yet) */
static char pics_path[1200];
static int pics_ai; /* (the AI pictures, not the PC version's) */

typedef struct {
    int on;                      /* registered (and its VRAM as it was) */
    int x, y, w16, h;            /* its pixels in VRAM (16-bit units) */
    int cx, cy, cw, ch;          /* its palette (cw 0: none) */
    uint32_t pix_crc, clut_crc;  /* their VRAM contents */
    int page_x, page_y, clut, u0, v0, u1, v1;
    const Pic *pic;
    uint8_t *own; int ow, oh;    /* (a picture halved to fit its cell: its own pixels) */
    int at;                      /* its renderer slot */
    int smooth;                  /* (SMOOTH's entry + 1: remade from VRAM when written there) */
} Slot;
static Slot slots[SLOTS];
static int nslots, shown; /* (shown: the renderer has them) */

static void load(void)
{
    npics = 0;
    const char *off = getenv("TM2PC_HD_TEXTURES"); /* (0: the PS1's textures: comparisons) */
    if (off && !strcmp(off, "0")) return;
    static const char *const NAMES[2] = {"hd_upscaled.bin", "hd_arena.bin"};
    FILE *f = NULL;
    for (int k = 0; k < 2 && !f; k++) {
        snprintf(pics_path, sizeof pics_path, "%sui/%s", ui_folder(), NAMES[k]);
        if ((f = fopen(pics_path, "rb"))) pics_ai = k == 0;
    }
    if (!f) return;
    uint32_t head[3];
    if (fread(head, 4, 3, f) == 3 && head[0] == 0x48324D54u && (head[1] == 1 || head[1] == 2))
        for (uint32_t i = 0; i < head[2] && npics < MAX_PICS; i++) {
            Pic *p = &pics[npics];
            uint16_t wh[2];
            if (fread(&p->crc, 4, 1, f) != 1 || fread(wh, 2, 2, f) != 2) break;
            p->jpeg = 0;
            if (head[1] == 2 && fread(&p->jpeg, 4, 1, f) != 1) break;
            p->w = wh[0], p->h = wh[1], p->at = ftell(f), p->rgba = NULL;
            long skip = p->jpeg ? (long)p->jpeg : (long)p->w * p->h * 4;
            if (p->w <= 0 || p->h <= 0 || fseek(f, skip, SEEK_CUR)) break;
            npics++;
        }
    fclose(f);
    if (npics) fprintf(stderr, "hd textures: %d from %s\n", npics, pics_ai ? "the AI upscale" : "the PC version");
}

static int pic_read(Pic *p) /* its pixels from the file (once) */
{
    if (p->rgba) return 1;
    FILE *f = fopen(pics_path, "rb");
    if (!f) return 0;
    size_t n = p->jpeg ? p->jpeg : (size_t)p->w * p->h * 4;
    uint8_t *data = malloc(n);
    if (data && (fseek(f, p->at, SEEK_SET) || fread(data, 1, n, f) != n)) { free(data); data = NULL; }
    fclose(f);
    if (!data || !p->jpeg) return (p->rgba = data) != NULL;
    int w = 0, h = 0, c = 0;
    p->rgba = stbi_load_from_memory(data, (int)n, &w, &h, &c, 4); /* (alpha 255: the colors are what is used) */
    free(data);
    if (p->rgba && (w != p->w || h != p->h)) { stbi_image_free(p->rgba); p->rgba = NULL; }
    return p->rgba != NULL;
}

static void pics_free(void) /* (the last arena's pictures) */
{
    for (int i = 0; i < npics; i++) { free(pics[i].rgba); pics[i].rgba = NULL; } /* (stbi_image_free is free) */
}

static uint32_t vram_crc(int x, int y, int w, int h)
{
    static uint16_t buf[256 * 256];
    if (!gpu_backend || !gpu_backend->download || w <= 0 || h <= 0 || w * h > 256 * 256) return 0;
    gpu_backend->download(x, y, w, h, buf);
    return hd_crc32((const uint8_t *)buf, (size_t)w * h * 2);
}

static void show_one(int i)
{
    const Slot *s = &slots[i];
    Psyz_VideoSetTextureColorsHD(s->at, s->page_x, s->page_y, s->clut, s->u0, s->v0, s->u1, s->v1,
                                 s->own ? s->own : s->pic->rgba, s->own ? s->ow : s->pic->w, s->own ? s->oh : s->pic->h);
}

static void show(int on) /* the slots to the renderer, or away */
{
    for (int i = 0; i < nslots; i++) {
        const Slot *s = &slots[i];
        if (on && s->on)
            Psyz_VideoSetTextureColorsHD(s->at, s->page_x, s->page_y, s->clut, s->u0, s->v0, s->u1, s->v1,
                                         s->own ? s->own : s->pic->rgba, s->own ? s->ow : s->pic->w, s->own ? s->oh : s->pic->h);
        else
            Psyz_VideoClearTextureHD(s->at);
    }
    shown = on;
}

static void clear_all(void)
{
    if (shown) show(0);
    for (int i = 0; i < nslots; i++) free(slots[i].own);
    nslots = 0;
    pics_free();
}

static int by_area(const void *a, const void *b) /* the biggest texture first */
{
    const Slot *x = a, *y = b;
    int ax = (x->u1 - x->u0) * (x->v1 - x->v0), ay = (y->u1 - y->u0) * (y->v1 - y->v0);
    return ay - ax;
}

static void smooth_add(int *small);

/* each TIM of the arena's pack (TXSP: magic, version, result, count, keys, then each entry's size and TIM) */
void hdtex_arena_parsed(uint32_t buf)
{
    if (npics < 0) load();
    clear_all();
    if (!npics || mem_r32(&M.cpu, buf) != 0x50535854u) return;
    uint32_t count = mem_r32(&M.cpu, buf + 12), at = buf + 16 + 4 * count;
    static uint8_t tim[0x30000];
    static Slot cand[1024];
    int ncand = 0;
    for (uint32_t k = 0; k < count && k < 4096; k++) {
        uint32_t size = mem_r32(&M.cpu, at), t = at + 4;
        at = t + (size & ~3u);
        if (mem_r32(&M.cpu, t) != 0x10) continue;
        uint32_t flags = mem_r32(&M.cpu, t + 4), p = t + 8, clut_len = 0;
        int bpp = (flags & 3) == 0 ? 4 : (flags & 3) == 1 ? 8 : 16, cx = 0, cy = 0, cw = 0, ch = 0;
        if (flags & 8) {
            clut_len = mem_r32(&M.cpu, p);
            cx = mem_r16(&M.cpu, p + 4), cy = mem_r16(&M.cpu, p + 6), cw = mem_r16(&M.cpu, p + 8), ch = mem_r16(&M.cpu, p + 10);
            p += clut_len;
        }
        uint32_t pix_len = mem_r32(&M.cpu, p);
        int x = mem_r16(&M.cpu, p + 4), y = mem_r16(&M.cpu, p + 6), w16 = mem_r16(&M.cpu, p + 8), h = mem_r16(&M.cpu, p + 10);
        uint32_t need = 12 + (uint32_t)w16 * (uint32_t)h * 2, bytes = 8 + clut_len + (pix_len > need ? pix_len : need);
        if (bytes > sizeof tim || w16 <= 0 || h <= 0) continue;
        for (uint32_t i = 0; i < bytes; i++) tim[i] = (uint8_t)mem_r8(&M.cpu, t + i);
        uint32_t crc = hd_crc32(tim, bytes);
        Pic *pic = NULL;
        for (int i = 0; i < npics && !pic; i++) if (pics[i].crc == crc) pic = &pics[i];
        if (!pic || ncand == (int)(sizeof cand / sizeof cand[0]) || bpp == 16) continue;
        int tpw = 16 / bpp, page_x = x & ~63, page_y = y & ~255, u0 = (x - page_x) * tpw, v0 = y - page_y;
        int scale = pic->w / (w16 * tpw); /* (the PC's: 2; the AI's: 2, 4 or 8) */
        if (u0 + w16 * tpw > 256 || v0 + h > 256 || (scale != 2 && scale != 4 && scale != 8) || pic->w != scale * w16 * tpw ||
            pic->h != scale * h || pic->w > CELL || pic->h > CELL)
            continue;
        /* (VRAM as the TIM says: its pixels, its palette) */
        uint32_t pix_crc = hd_crc32(tim + 8 + clut_len + 12, (size_t)w16 * h * 2);
        uint32_t clut_crc = cw ? hd_crc32(tim + 8 + 12, (size_t)cw * ch * 2) : 0;
        if (vram_crc(x, y, w16, h) != pix_crc || (cw && vram_crc(cx, cy, cw, ch) != clut_crc)) {
            if (getenv("TM2PC_HD_DEBUG")) fprintf(stderr, "hd textures: a texture at %d,%d not in VRAM as its TIM: kept\n", x, y);
            continue;
        }
        cand[ncand++] = (Slot){1, x, y, w16, h, cx, cy, cw, ch, pix_crc, clut_crc, page_x, page_y, cy * 64 + cx / 16, u0,
                               v0, u0 + w16 * tpw, v0 + h, pic};
    }
    qsort(cand, (size_t)ncand, sizeof cand[0], by_area);
    int mid = 0, small = 0, halved = 0;
    for (int i = 0; i < ncand && nslots < SLOTS; i++) {
        Slot c = cand[i];
        int big = c.pic->w > SMALL_CELL || c.pic->h > SMALL_CELL;
        if (big && mid < MID_SLOTS) c.at = FIRST_SLOT + mid++;
        else if (small < SMALL_SLOTS) c.at = FIRST_SLOT + MID_SLOTS + small++;
        else if (mid < MID_SLOTS) c.at = FIRST_SLOT + mid++;
        else break;
        if (!pic_read((Pic *)c.pic)) { if (c.at < FIRST_SLOT + MID_SLOTS) mid--; else small--; continue; }
        if (big && c.at >= FIRST_SLOT + MID_SLOTS) { /* (halved until it fits a 256 cell: a 2x2 average) */
            int w = c.pic->w, h = c.pic->h;
            const uint8_t *src = c.pic->rgba;
            uint8_t *buf = NULL;
            while (w > SMALL_CELL || h > SMALL_CELL) {
                int nw = w > 1 ? w / 2 : 1, nh = h > 1 ? h / 2 : 1;
                uint8_t *d = malloc((size_t)nw * nh * 4);
                if (!d) break;
                for (int y = 0; y < nh; y++)
                    for (int x = 0; x < nw; x++)
                        for (int k = 0; k < 4; k++) {
                            int x1 = x * 2 + (w > 1), y1 = y * 2 + (h > 1);
                            d[(y * nw + x) * 4 + k] = (uint8_t)((src[(y * 2 * w + x * 2) * 4 + k] + src[(y * 2 * w + x1) * 4 + k] +
                                                                 src[(y1 * w + x * 2) * 4 + k] + src[(y1 * w + x1) * 4 + k] + 2) / 4);
                        }
                free(buf);
                src = buf = d, w = nw, h = nh;
            }
            if (w > SMALL_CELL || h > SMALL_CELL) { free(buf); small--; continue; }
            c.own = buf, c.ow = w, c.oh = h, halved++;
        }
        slots[nslots++] = c;
    }
    smooth_add(&small);
    if (nslots && settings_video.textures == 0) show(1);
    if (pics_ai || getenv("TM2PC_HD_DEBUG"))
        fprintf(stderr, "hd textures: %d of the arena's sharper (%d found, %d slots, %d halved)\n", nslots, ncand, SLOTS, halved);
}

/* (OpenTM2-Remastered) Textures outside the arena packs (the shared page at 960,256, loaded with the HUD): no picture
 * for them in the file, so their PS1 texels are upscaled here, smoothly (bilinear, then a box blur of the scale): soft
 * ones (a shadow) lose their steps and dithering. Checked and dropped as the others when VRAM changes there. */
static const struct { int page_x, page_y, u0, v0, u1, v1, cx, cy; } SMOOTH[] = {
    {960, 256, 128, 160, 192, 192, 960, 166}, /* the cars' shadow (4-bit, drawn subtractive) */
};
enum { SMOOTH_SCALE = 4 };

/* SMOOTH[k]'s picture from VRAM as it is (into s: its pixels, their CRCs); 0 when it cannot */
static int smooth_build(size_t k, Slot *s)
{
    static uint16_t idx[64 * 256], pal[16];
    {
        int tw = SMOOTH[k].u1 - SMOOTH[k].u0, th = SMOOTH[k].v1 - SMOOTH[k].v0, w16 = tw / 4;
        int x = SMOOTH[k].page_x + SMOOTH[k].u0 / 4, y = SMOOTH[k].page_y + SMOOTH[k].v0;
        int W = tw * SMOOTH_SCALE, H = th * SMOOTH_SCALE;
        if (!gpu_backend || !gpu_backend->download || w16 * th > 64 * 256 || W > SMALL_CELL || H > SMALL_CELL) return 0;
        gpu_backend->download(x, y, w16, th, idx);
        gpu_backend->download(SMOOTH[k].cx, SMOOTH[k].cy, 16, 1, pal);
        float *rgb = malloc(sizeof(float) * 3 * tw * th), *up = malloc(sizeof(float) * 3 * W * H);
        uint8_t *out = malloc((size_t)W * H * 4);
        if (!rgb || !up || !out) { free(rgb); free(up); free(out); return 0; }
        for (int j = 0; j < th; j++)
            for (int i = 0; i < tw; i++) {
                uint16_t c = pal[idx[j * w16 + i / 4] >> (4 * (i & 3)) & 15];
                for (int ch = 0; ch < 3; ch++) rgb[(j * tw + i) * 3 + ch] = (float)(c >> (5 * ch) & 31) * (255.0f / 31.0f);
            }
        for (int Y = 0; Y < H; Y++) /* (bilinear between texel middles) */
            for (int X = 0; X < W; X++) {
                float fx = (X + 0.5f) / SMOOTH_SCALE - 0.5f, fy = (Y + 0.5f) / SMOOTH_SCALE - 0.5f;
                int i0 = fx < 0 ? 0 : (int)fx, j0 = fy < 0 ? 0 : (int)fy, i1 = i0 + 1 < tw ? i0 + 1 : tw - 1, j1 = j0 + 1 < th ? j0 + 1 : th - 1;
                float ax = fx - i0, ay = fy - j0;
                if (ax < 0) ax = 0; if (ay < 0) ay = 0; if (ax > 1) ax = 1; if (ay > 1) ay = 1;
                for (int ch = 0; ch < 3; ch++)
                    up[(Y * W + X) * 3 + ch] = (rgb[(j0 * tw + i0) * 3 + ch] * (1 - ax) + rgb[(j0 * tw + i1) * 3 + ch] * ax) * (1 - ay) +
                                               (rgb[(j1 * tw + i0) * 3 + ch] * (1 - ax) + rgb[(j1 * tw + i1) * 3 + ch] * ax) * ay;
            }
        int r = SMOOTH_SCALE; /* (a box blur of the scale's size: the dithering gone) */
        for (int Y = 0; Y < H; Y++)
            for (int X = 0; X < W; X++) {
                float acc[3] = {0, 0, 0};
                int n = 0;
                for (int dy = -r; dy <= r; dy++)
                    for (int dx = -r; dx <= r; dx++) {
                        int xx = X + dx, yy = Y + dy;
                        if (xx < 0 || yy < 0 || xx >= W || yy >= H) continue;
                        for (int ch = 0; ch < 3; ch++) acc[ch] += up[(yy * W + xx) * 3 + ch];
                        n++;
                    }
                for (int ch = 0; ch < 3; ch++) out[(Y * W + X) * 4 + ch] = (uint8_t)(acc[ch] / n + 0.5f);
                out[(Y * W + X) * 4 + 3] = 255;
            }
        free(rgb);
        free(up);
        free(s->own);
        s->on = 1, s->x = x, s->y = y, s->w16 = w16, s->h = th, s->cx = SMOOTH[k].cx, s->cy = SMOOTH[k].cy, s->cw = 16, s->ch = 1;
        s->pix_crc = vram_crc(x, y, w16, th), s->clut_crc = vram_crc(SMOOTH[k].cx, SMOOTH[k].cy, 16, 1);
        s->page_x = SMOOTH[k].page_x, s->page_y = SMOOTH[k].page_y, s->clut = SMOOTH[k].cy * 64 + SMOOTH[k].cx / 16;
        s->u0 = SMOOTH[k].u0, s->v0 = SMOOTH[k].v0, s->u1 = SMOOTH[k].u1, s->v1 = SMOOTH[k].v1;
        s->pic = NULL, s->own = out, s->ow = W, s->oh = H, s->smooth = (int)k + 1;
        return 1;
    }
}

static void smooth_add(int *small)
{
    for (size_t k = 0; k < sizeof SMOOTH / sizeof SMOOTH[0] && *small < SMALL_SLOTS && nslots < SLOTS; k++) {
        Slot s = {0};
        if (!smooth_build(k, &s)) continue;
        s.at = FIRST_SLOT + MID_SLOTS + (*small)++;
        slots[nslots++] = s;
    }
}

static int overlaps(int ax, int ay, int aw, int ah, int bx, int by, int bw, int bh)
{
    return ax < bx + bw && bx < ax + aw && ay < by + bh && by < ay + ah;
}

/* (gpu.c, net: VRAM written) a texture changed there: the PS1's from now on */
void hdtex_vram_written(int x, int y, int w, int h)
{
    for (int i = 0; i < nslots; i++) {
        Slot *s = &slots[i];
        if (!s->on && !s->smooth) continue;
        int hit = overlaps(x, y, w, h, s->x, s->y, s->w16, s->h), hitc = s->cw && overlaps(x, y, w, h, s->cx, s->cy, s->cw, s->ch);
        if (!hit && !hitc) continue;
        if (s->smooth) { /* (made from VRAM: made again from what is there now, when it changed) */
            if (vram_crc(s->x, s->y, s->w16, s->h) == s->pix_crc && vram_crc(s->cx, s->cy, s->cw, s->ch) == s->clut_crc) continue;
            int at = s->at;
            if (smooth_build((size_t)s->smooth - 1, s)) {
                s->at = at;
                if (shown) show_one(i);
                if (getenv("TM2PC_HD_DEBUG")) fprintf(stderr, "hd textures: the one at %d,%d written over: made again\n", s->x, s->y);
            }
            continue;
        }
        if ((hit && vram_crc(s->x, s->y, s->w16, s->h) != s->pix_crc) || (hitc && vram_crc(s->cx, s->cy, s->cw, s->ch) != s->clut_crc)) {
            s->on = 0;
            if (shown) Psyz_VideoClearTextureHD(s->at);
            if (getenv("TM2PC_HD_DEBUG")) fprintf(stderr, "hd textures: the one at %d,%d written over: the PS1's\n", s->x, s->y);
        }
    }
}

/* (Options, Video, Textures) */
void hdtex_setting_changed(void)
{
    show(settings_video.textures == 0);
}

int hdtex_available(void) /* the PC version's pictures there */
{
    if (npics < 0) load();
    return npics > 0;
}
