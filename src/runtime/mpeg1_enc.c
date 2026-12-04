/* A small MPEG-1 video encoder: see mpeg1_enc.h. The code tables are pl_mpeg's own decoder trees, walked
 * (tools: scratch vlcdump), so the two agree; the rest follows ISO/IEC 11172-2. */
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "mpeg1_enc.h"

typedef struct { uint16_t code; uint8_t len; } Vlc;

/* dct_coeff_next: run, level, code, length (a sign bit follows); (0, 1) is "11" */
static const struct { uint8_t run, level; uint16_t code; uint8_t len; } AC[] = {
    { 0,  1, 0x0003,  2},
    { 1, 18, 0x0010, 16}, { 1, 17, 0x0011, 16}, { 1, 16, 0x0012, 16}, { 1, 15, 0x0013, 16},
    { 6,  3, 0x0014, 16}, {16,  2, 0x0015, 16}, {15,  2, 0x0016, 16}, {14,  2, 0x0017, 16},
    {13,  2, 0x0018, 16}, {12,  2, 0x0019, 16}, {11,  2, 0x001a, 16}, {31,  1, 0x001b, 16},
    {30,  1, 0x001c, 16}, {29,  1, 0x001d, 16}, {28,  1, 0x001e, 16}, {27,  1, 0x001f, 16},
    { 0, 40, 0x0010, 15}, { 0, 39, 0x0011, 15}, { 0, 38, 0x0012, 15}, { 0, 37, 0x0013, 15},
    { 0, 36, 0x0014, 15}, { 0, 35, 0x0015, 15}, { 0, 34, 0x0016, 15}, { 0, 33, 0x0017, 15},
    { 0, 32, 0x0018, 15}, { 1, 14, 0x0019, 15}, { 1, 13, 0x001a, 15}, { 1, 12, 0x001b, 15},
    { 1, 11, 0x001c, 15}, { 1, 10, 0x001d, 15}, { 1,  9, 0x001e, 15}, { 1,  8, 0x001f, 15},
    { 0, 31, 0x0010, 14}, { 0, 30, 0x0011, 14}, { 0, 29, 0x0012, 14}, { 0, 28, 0x0013, 14},
    { 0, 27, 0x0014, 14}, { 0, 26, 0x0015, 14}, { 0, 25, 0x0016, 14}, { 0, 24, 0x0017, 14},
    { 0, 23, 0x0018, 14}, { 0, 22, 0x0019, 14}, { 0, 21, 0x001a, 14}, { 0, 20, 0x001b, 14},
    { 0, 19, 0x001c, 14}, { 0, 18, 0x001d, 14}, { 0, 17, 0x001e, 14}, { 0, 16, 0x001f, 14},
    {10,  2, 0x0010, 13}, { 9,  2, 0x0011, 13}, { 5,  3, 0x0012, 13}, { 3,  4, 0x0013, 13},
    { 2,  5, 0x0014, 13}, { 1,  7, 0x0015, 13}, { 1,  6, 0x0016, 13}, { 0, 15, 0x0017, 13},
    { 0, 14, 0x0018, 13}, { 0, 13, 0x0019, 13}, { 0, 12, 0x001a, 13}, {26,  1, 0x001b, 13},
    {25,  1, 0x001c, 13}, {24,  1, 0x001d, 13}, {23,  1, 0x001e, 13}, {22,  1, 0x001f, 13},
    { 0, 11, 0x0010, 12}, { 8,  2, 0x0011, 12}, { 4,  3, 0x0012, 12}, { 0, 10, 0x0013, 12},
    { 2,  4, 0x0014, 12}, { 7,  2, 0x0015, 12}, {21,  1, 0x0016, 12}, {20,  1, 0x0017, 12},
    { 0,  9, 0x0018, 12}, {19,  1, 0x0019, 12}, {18,  1, 0x001a, 12}, { 1,  5, 0x001b, 12},
    { 3,  3, 0x001c, 12}, { 0,  8, 0x001d, 12}, { 6,  2, 0x001e, 12}, {17,  1, 0x001f, 12},
    {16,  1, 0x0008, 10}, { 5,  2, 0x0009, 10}, { 0,  7, 0x000a, 10}, { 2,  3, 0x000b, 10},
    { 1,  4, 0x000c, 10}, {15,  1, 0x000d, 10}, {14,  1, 0x000e, 10}, { 4,  2, 0x000f, 10},
    { 2,  2, 0x0004,  7}, { 9,  1, 0x0005,  7}, { 0,  4, 0x0006,  7}, { 8,  1, 0x0007,  7},
    { 7,  1, 0x0004,  6}, { 6,  1, 0x0005,  6}, { 1,  2, 0x0006,  6}, { 5,  1, 0x0007,  6},
    {13,  1, 0x0020,  8}, { 0,  6, 0x0021,  8}, {12,  1, 0x0022,  8}, {11,  1, 0x0023,  8},
    { 3,  2, 0x0024,  8}, { 1,  3, 0x0025,  8}, { 0,  5, 0x0026,  8}, {10,  1, 0x0027,  8},
    { 0,  3, 0x0005,  5}, { 4,  1, 0x0006,  5}, { 3,  1, 0x0007,  5}, { 0,  2, 0x0004,  4},
    { 2,  1, 0x0005,  4}, { 1,  1, 0x0003,  3},  
};
static const Vlc DC_LUMA[9] = {{0x4, 3}, {0x0, 2}, {0x1, 2}, {0x5, 3}, {0x6, 3}, {0xe, 4}, {0x1e, 5}, {0x3e, 6}, {0x7e, 7}};
static const Vlc DC_CHROMA[9] = {{0x0, 2}, {0x1, 2}, {0x2, 2}, {0x6, 3}, {0xe, 4}, {0x1e, 5}, {0x3e, 6}, {0x7e, 7}, {0xfe, 8}};
static const Vlc MB_INC[34] = { /* [1..33]; the escape (+33) is 0000 0001 000 */
    {0, 0}, {0x1, 1}, {0x3, 3}, {0x2, 3}, {0x3, 4}, {0x2, 4}, {0x3, 5}, {0x2, 5}, {0x7, 7}, {0x6, 7}, {0xb, 8}, {0xa, 8},
    {0x9, 8}, {0x8, 8}, {0x7, 8}, {0x6, 8}, {0x17, 10}, {0x16, 10}, {0x15, 10}, {0x14, 10}, {0x13, 10}, {0x12, 10},
    {0x23, 11}, {0x22, 11}, {0x21, 11}, {0x20, 11}, {0x1f, 11}, {0x1e, 11}, {0x1d, 11}, {0x1c, 11}, {0x1b, 11},
    {0x1a, 11}, {0x19, 11}, {0x18, 11}};
static const uint8_t ZIGZAG[64] = {
    0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
    35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47,
    55, 62, 63};
static const uint8_t INTRA_Q[64] = { /* the default intra matrix, row by row */
    8, 16, 19, 22, 26, 27, 29, 34, 16, 16, 22, 24, 27, 29, 34, 37, 19, 22, 26, 27, 29, 34, 34, 38, 22, 22, 26, 27, 29,
    34, 37, 40, 22, 26, 27, 29, 32, 35, 40, 48, 26, 27, 29, 32, 35, 40, 48, 58, 26, 27, 29, 34, 38, 46, 56, 69, 27, 29,
    35, 38, 46, 56, 69, 83};

struct Mpeg1Enc {
    FILE *f;
    int w, h, mbw, mbh, q, ok;
    uint32_t acc; /* bits waiting (the low `nacc`) */
    int nacc;
    int16_t ac_index[32][41]; /* AC[] by run and level, -1: escape */
    float cosines[8][8];
    uint8_t *y, *cb, *cr;
    uint32_t pictures;
};

static void put(Mpeg1Enc *e, uint32_t v, int n)
{
    while (n > 0) {
        int take = n > 24 ? 24 : n;
        n -= take;
        e->acc = (e->acc << take) | ((v >> n) & ((1u << take) - 1));
        e->nacc += take;
        while (e->nacc >= 8) {
            e->nacc -= 8;
            if (fputc((int)((e->acc >> e->nacc) & 0xFF), e->f) == EOF) e->ok = 0;
        }
    }
}
static void align(Mpeg1Enc *e)
{
    if (e->nacc) put(e, 0, 8 - e->nacc);
}
static void start_code(Mpeg1Enc *e, uint32_t code)
{
    align(e);
    put(e, 0x000001, 24);
    put(e, code, 8);
}

Mpeg1Enc *mpeg1_enc_open(FILE *f, int w, int h, int qscale)
{
    if (!f || w <= 0 || h <= 0 || w % 16 || h % 16 || w > 4095 || h > 4095) return NULL;
    Mpeg1Enc *e = calloc(1, sizeof *e);
    if (!e) return NULL;
    e->f = f;
    e->w = w;
    e->h = h;
    e->mbw = w / 16;
    e->mbh = h / 16;
    e->q = qscale < 1 ? 1 : qscale > 31 ? 31 : qscale;
    e->ok = 1;
    e->y = malloc((size_t)w * h);
    e->cb = malloc((size_t)w * h / 4);
    e->cr = malloc((size_t)w * h / 4);
    if (!e->y || !e->cb || !e->cr) {
        free(e->y), free(e->cb), free(e->cr), free(e);
        return NULL;
    }
    memset(e->ac_index, 0xFF, sizeof e->ac_index);
    for (int i = 0; i < (int)(sizeof AC / sizeof AC[0]); i++) e->ac_index[AC[i].run][AC[i].level] = (int16_t)i;
    for (int u = 0; u < 8; u++)
        for (int x = 0; x < 8; x++)
            e->cosines[u][x] = (float)((u ? 0.5 : sqrt(0.125)) * cos((2 * x + 1) * u * M_PI / 16));
    /* the sequence header: size, square pixels, 30 frames a second, a variable bit rate, the default matrices */
    start_code(e, 0xB3);
    put(e, (uint32_t)w, 12);
    put(e, (uint32_t)h, 12);
    put(e, 1, 4);
    put(e, 5, 4);
    put(e, 0x3FFFF, 18);
    put(e, 1, 1);
    put(e, 1023, 10); /* (vbv buffer: the largest) */
    put(e, 0, 1);
    put(e, 0, 2);
    return e;
}

/* the forward DCT of an 8x8 block (rows of `stride`), as the decoder's inverse expects: F(0,0) is 8 times the mean */
static void fdct(Mpeg1Enc *e, const uint8_t *src, int stride, float out[64])
{
    float tmp[64];
    for (int y = 0; y < 8; y++)
        for (int u = 0; u < 8; u++) {
            float s = 0;
            for (int x = 0; x < 8; x++) s += e->cosines[u][x] * src[y * stride + x];
            tmp[y * 8 + u] = s;
        }
    for (int u = 0; u < 8; u++)
        for (int v = 0; v < 8; v++) {
            float s = 0;
            for (int y = 0; y < 8; y++) s += e->cosines[v][y] * tmp[y * 8 + u];
            out[v * 8 + u] = s;
        }
}

static void block(Mpeg1Enc *e, const uint8_t *src, int stride, int chroma, int *dc_pred)
{
    float F[64];
    fdct(e, src, stride, F);
    int dc = (int)lrintf(F[0] / 8);
    dc = dc < 0 ? 0 : dc > 255 ? 255 : dc;
    int diff = dc - *dc_pred, size = 0;
    *dc_pred = dc;
    for (int a = diff < 0 ? -diff : diff; a; a >>= 1) size++;
    const Vlc *t = chroma ? DC_CHROMA : DC_LUMA;
    put(e, t[size].code, t[size].len);
    if (size) put(e, (uint32_t)(diff > 0 ? diff : diff + (1 << size) - 1), size);
    int run = 0;
    for (int n = 1; n < 64; n++) {
        int i = ZIGZAG[n];
        /* level = 8 F / (q W), rounded toward zero a little (fewer small levels: smaller, as encoders do) */
        float l = 8 * F[i] / (float)(e->q * INTRA_Q[i]);
        int level = (int)(l < 0 ? l - 0.375f : l + 0.375f);
        if (!level) { run++; continue; }
        if (level > 255) level = 255;
        if (level < -255) level = -255;
        int a = level < 0 ? -level : level, k = a <= 40 && run < 32 ? e->ac_index[run][a] : -1;
        if (k >= 0) {
            put(e, AC[k].code, AC[k].len);
            put(e, level < 0, 1);
        } else { /* escape: 000001, run, level in 8 bits (or 16 past 127) */
            put(e, 0x01, 6);
            put(e, (uint32_t)run, 6);
            if (level > 127) put(e, 0x00, 8), put(e, (uint32_t)level, 8);
            else if (level < -127) put(e, 0x80, 8), put(e, (uint32_t)(level + 256), 8);
            else put(e, (uint32_t)level & 0xFF, 8);
        }
        run = 0;
    }
    put(e, 0x2, 2); /* end of block */
}

static void picture_header(Mpeg1Enc *e, int temporal, int type)
{
    start_code(e, 0x00);
    put(e, (uint32_t)temporal, 10);
    put(e, (uint32_t)type, 3);
    put(e, 0xFFFF, 16); /* vbv delay: variable */
    if (type == 2) put(e, 0, 1), put(e, 1, 3); /* full pel forward: no; forward f code 1 */
    put(e, 0, 1); /* extra bit */
}

static void mb_increment(Mpeg1Enc *e, int inc)
{
    while (inc > 33) put(e, 0x008, 11), inc -= 33;
    put(e, MB_INC[inc].code, MB_INC[inc].len);
}

int mpeg1_enc_frame(Mpeg1Enc *e, const uint8_t *rgb, int repeats)
{
    int w = e->w, h = e->h;
    /* RGB to Y'CbCr (BT.601, studio range: pl_mpeg's conversion back), chroma averaged over each 2x2 */
    for (int y = 0; y < h; y += 2)
        for (int x = 0; x < w; x += 2) {
            float cb = 0, cr = 0;
            for (int k = 0; k < 4; k++) {
                const uint8_t *p = rgb + ((size_t)(y + (k >> 1)) * w + x + (k & 1)) * 3;
                float r = p[0], g = p[1], b = p[2];
                float Y = 16 + 0.256788f * r + 0.504129f * g + 0.097906f * b;
                e->y[(size_t)(y + (k >> 1)) * w + x + (k & 1)] = (uint8_t)(Y + 0.5f);
                cb += 128 - 0.148223f * r - 0.290993f * g + 0.439216f * b;
                cr += 128 + 0.439216f * r - 0.367788f * g - 0.071427f * b;
            }
            e->cb[(size_t)(y / 2) * (w / 2) + x / 2] = (uint8_t)(cb / 4 + 0.5f);
            e->cr[(size_t)(y / 2) * (w / 2) + x / 2] = (uint8_t)(cr / 4 + 0.5f);
        }
    /* a group of pictures: this one and its repeats (time code: the picture count, at 30 a second) */
    start_code(e, 0xB8);
    uint32_t t = e->pictures, s = t / 30;
    put(e, 0, 1); /* drop frame */
    put(e, (s / 3600) % 24, 5);
    put(e, (s / 60) % 60, 6);
    put(e, 1, 1);
    put(e, s % 60, 6);
    put(e, t % 30, 6);
    put(e, 1, 1); /* closed */
    put(e, 0, 1);
    picture_header(e, 0, 1);
    for (int my = 0; my < e->mbh; my++) {
        start_code(e, (uint32_t)(my + 1)); /* a slice a row */
        put(e, (uint32_t)e->q, 5);
        put(e, 0, 1);
        int pred[3] = {128, 128, 128};
        for (int mx = 0; mx < e->mbw; mx++) {
            put(e, 1, 1); /* address increment 1 */
            put(e, 1, 1); /* intra */
            const uint8_t *yp = e->y + (size_t)my * 16 * w + mx * 16;
            block(e, yp, w, 0, &pred[0]);
            block(e, yp + 8, w, 0, &pred[0]);
            block(e, yp + 8 * w, w, 0, &pred[0]);
            block(e, yp + 8 * w + 8, w, 0, &pred[0]);
            size_t c = (size_t)my * 8 * (w / 2) + mx * 8;
            block(e, e->cb + c, w / 2, 1, &pred[1]);
            block(e, e->cr + c, w / 2, 1, &pred[2]);
        }
    }
    e->pictures++;
    for (int r = 0; r < repeats; r++) { /* P pictures: each row's first and last macroblock "motion compensated, not
                                         * coded" (no motion), the ones between skipped: all copied */
        picture_header(e, r + 1, 2);
        for (int my = 0; my < e->mbh; my++) {
            start_code(e, (uint32_t)(my + 1));
            put(e, (uint32_t)e->q, 5);
            put(e, 0, 1);
            for (int k = 0; k < (e->mbw > 1 ? 2 : 1); k++) {
                mb_increment(e, k ? e->mbw - 1 : 1);
                put(e, 0x1, 3); /* 001: motion compensated, not coded */
                put(e, 1, 1);   /* horizontal motion 0 */
                put(e, 1, 1);   /* vertical motion 0 */
            }
        }
        e->pictures++;
    }
    return e->ok;
}

int mpeg1_enc_close(Mpeg1Enc *e, int end_sequence)
{
    if (!e) return 0;
    if (end_sequence) start_code(e, 0xB7);
    align(e);
    int ok = e->ok;
    free(e->y), free(e->cb), free(e->cr), free(e);
    return ok;
}

/* ---- the program stream ---- */

static void put_time(uint8_t *p, int prefix, uint64_t t) /* a 33-bit time with its markers: 5 bytes */
{
    p[0] = (uint8_t)(prefix << 4 | ((t >> 29) & 0x0E) | 1);
    p[1] = (uint8_t)(t >> 22);
    p[2] = (uint8_t)(((t >> 14) & 0xFE) | 1);
    p[3] = (uint8_t)(t >> 7);
    p[4] = (uint8_t)(((t << 1) & 0xFE) | 1);
}
static int write_pack(FILE *o, uint64_t scr, int system_header)
{
    uint8_t p[32] = {0, 0, 1, 0xBA};
    put_time(p + 4, 2, scr);
    const uint32_t mux = 0x3FFFFF; /* (50 bytes a second units: the largest) */
    p[9] = (uint8_t)(0x80 | mux >> 15);
    p[10] = (uint8_t)(mux >> 7);
    p[11] = (uint8_t)(mux << 1 | 1);
    int n = 12;
    if (system_header) {
        static const uint8_t sh[] = {0, 0, 1, 0xBB, 0, 9, 0xFF, 0xFF, 0xFF, /* rate bound (largest), markers */
                                     0x00 << 2 | 0x3,                      /* audio bound 0, fixed 1, CSPS 1 */
                                     0xE1,                                 /* locks, marker, video bound 1 */
                                     0xFF,                                 /* reserved */
                                     0xE0, 0xE0 | 0x20 | 0x1F, 0xFF};      /* stream E0: scale 1, the largest buffer */
        memcpy(p + n, sh, sizeof sh);
        n += sizeof sh;
    }
    return fwrite(p, 1, (size_t)n, o) == (size_t)n;
}

static uint8_t *read_all(const char *path, size_t *len)
{
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *b = n > 0 ? malloc((size_t)n) : NULL;
    if (b && fread(b, 1, (size_t)n, f) != (size_t)n) free(b), b = NULL;
    fclose(f);
    *len = b ? (size_t)n : 0;
    return b;
}

int mpeg1_mux(const char *const *segments, int count, const char *out_path)
{
    FILE *o = fopen(out_path, "wb");
    if (!o) return 0;
    int ok = 1, first = 1;
    uint64_t picture = 0;
    const uint64_t delay = 9000; /* (the first picture at 0.1 s: a decoder's usual start) */
    for (int s = 0; ok && s < count; s++) {
        size_t len;
        uint8_t *b = read_all(segments[s], &len);
        if (!b) { ok = 0; break; }
        /* each picture (from its start code, with any headers before it) as packets; the first one timed */
        size_t pos = 0;
        while (ok && pos < len) {
            size_t pic = pos, end;
            for (; pic + 3 < len && !(b[pic] == 0 && b[pic + 1] == 0 && b[pic + 2] == 1 && b[pic + 3] == 0); pic++) ;
            if (pic + 3 >= len) pic = len; /* (no picture: the rest, as the sequence end) */
            end = pic + 4;
            for (; end + 3 < len && !(b[end] == 0 && b[end + 1] == 0 && b[end + 2] == 1 &&
                                      (b[end + 3] == 0 || b[end + 3] == 0xB8 || b[end + 3] == 0xB3 || b[end + 3] == 0xB7)); end++) ;
            if (end + 3 >= len) end = len;
            int timed = pic < len;
            uint64_t pts = delay + picture * 3000; /* (90 kHz, 30 a second) */
            for (size_t at = pos; ok && at < end;) {
                size_t n = end - at > 16000 ? 16000 : end - at;
                ok = write_pack(o, pts > 3000 ? pts - 3000 : 0, first);
                first = 0;
                uint8_t h[11] = {0, 0, 1, 0xE0};
                int hl = 0;
                if (timed) put_time(h + 6, 2, pts), hl = 5;
                else h[6] = 0x0F, hl = 1;
                size_t plen = (size_t)hl + n;
                h[4] = (uint8_t)(plen >> 8);
                h[5] = (uint8_t)plen;
                ok = ok && fwrite(h, 1, (size_t)(6 + hl), o) == (size_t)(6 + hl) && fwrite(b + at, 1, n, o) == n;
                at += n;
                timed = 0;
            }
            if (pic < len) picture++;
            pos = end;
        }
        free(b);
    }
    static const uint8_t end_code[4] = {0, 0, 1, 0xB9};
    ok = ok && fwrite(end_code, 1, 4, o) == 4;
    if (fclose(o)) ok = 0;
    return ok;
}
