/* HD movies made on the player's machine: see hd_movies.h.
 *
 * Each movie on the disc (\MOVIES\*.STR) is read as movie.c reads it, in runs of CHUNK frames: the frames decoded
 * (mdec.c) and written as PNG, upscaled 4x by realesrgan-ncnn-vulkan (a separate program, the first time downloaded
 * from its own releases into tools/realesrgan), read back and encoded (mpeg1_enc.c) as a segment. A stop loses at most
 * the run under way: the next start goes on from the segments made. When a movie's segments are all there they are
 * joined into ui/movies/<NAME>.mpg (written as .part, then renamed: never half a movie under its name), and its work
 * folder emptied. The disc's 15 frames a second become MPEG-1's 30 (each picture shown twice, as movie.c expects).
 *
 * The deblocking the first HD movies had (ffmpeg's spp, tools/art/intro_hd.py) is left out: Real-ESRGAN takes the
 * MDEC's blocks out itself, nearly as well. Measured times on several machines: docs/HD_MOVIES.md. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <SDL3/SDL.h>
#include "runtime.h"
#include "mdec.h"
#include "mpeg1_enc.h"
#include "hd_movies.h"
#include "miniz.h"
#define STB_IMAGE_STATIC
#define STB_IMAGE_IMPLEMENTATION
#define STBI_ONLY_PNG
#define STBI_ONLY_JPEG
#define STBI_NO_STDIO
#include "stb_image.h"
#ifndef _WIN32
#include <sys/stat.h>
#endif

const char *ui_folder(void);
int update_fetch_file(const char *url, const char *path); /* update.c: GET url into a file, 1 when it came */

#define CHUNK 120  /* frames a run of the upscalers makes (8 s of a movie: a stop loses at most these) */
#define QSCALE 4   /* the encoder's quantizer: 39 dB, about 105 KB a 1280 x 960 picture */
#define MAX_MOVIES 24
#define MAX_PAR 4   /* upscalers at once, at most */
#define STALL_S 600       /* seconds without a new picture: the upscaler stuck (a CPU-only machine: ~31 s a picture) */
#define STALL_FIRST_S 180 /* seconds to its first picture: under Proton a start now and then hangs before it runs */

#ifdef _WIN32
#define UPSCALER "realesrgan-ncnn-vulkan.exe"
#define UPSCALER_ZIP "realesrgan-ncnn-vulkan-20220424-windows.zip"
#elif defined(__APPLE__)
#define UPSCALER "realesrgan-ncnn-vulkan"
#define UPSCALER_ZIP "realesrgan-ncnn-vulkan-20220424-macos.zip"
#else
#define UPSCALER "realesrgan-ncnn-vulkan"
#define UPSCALER_ZIP "realesrgan-ncnn-vulkan-20220424-ubuntu.zip"
#endif
#define UPSCALER_URL "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/" UPSCALER_ZIP
static const char *const MODELS[2] = {"realesr-animevideov3-x4", "realesrgan-x4plus"}; /* HD_QUALITY_FAST, _BEST */

/* the disc's movies (TM2's \MOVIES folder: the intro's road, the story's intro, the logos, the endings) */
static const char *const NAMES[] = {"TM2IN", "SLOGO15S", "INTRO", "YOUWON", "AXEL", "COPCAR", "DUNE", "FRONTL", "HEARSE",
                                    "HUMVEE", "IMPALLA", "INDY", "MINION", "MONSTERT", "MRGRIM", "ROADKILL", "SWEET",
                                    "VETTE"};

typedef struct { char name[16]; uint32_t lba, sectors, frames; } Movie;

static struct {
    SDL_Thread *thread;
    SDL_AtomicInt state, done, total, eta, stop;
    SDL_Mutex *lock;      /* procs, movie, error */
    SDL_Process *procs[MAX_PAR]; /* the upscalers while they run */
    char movie[16], error[200];
    Movie m[MAX_MOVIES];
    int count, quality;
    Uint64 work_ns;       /* time spent on the frames made this run (for the time left) */
    int work_frames;
} G;

static void path_in(char *out, size_t n, const char *fmt, const char *a, int k)
{
    char rel[256];
    snprintf(rel, sizeof rel, fmt, a, k);
    snprintf(out, n, "%s%s", ui_folder(), rel);
}
static int exists(const char *path)
{
    SDL_PathInfo info;
    return SDL_GetPathInfo(path, &info) && info.type == SDL_PATHTYPE_FILE && info.size > 0;
}
/* why it stopped: msg for the menu (short), detail only in the log */
static void set_error(const char *msg, const char *detail)
{
    SDL_LockMutex(G.lock);
    snprintf(G.error, sizeof G.error, "%s", msg);
    SDL_UnlockMutex(G.lock);
    fprintf(stderr, "hd movies: %s (%s)\n", msg, detail);
}

/* ---- the disc ---- */

/* the movies on the disc, and which are made (the disc open: cd_find_file reads it, so the caller's thread) */
static int scan(void)
{
    if (!G.lock) G.lock = SDL_CreateMutex();
    G.count = 0;
    const char *only = getenv("TM2PC_HD_MOVIES_ONLY"); /* (tests, timings: those movies alone, "YOUWON,AXEL") */
    for (size_t i = 0; i < sizeof NAMES / sizeof NAMES[0] && G.count < MAX_MOVIES; i++) {
        char p[64];
        uint32_t lba, size;
        if (only && *only) {
            const char *f = strstr(only, NAMES[i]);
            size_t n = strlen(NAMES[i]);
            if (!f || (f > only && f[-1] != ',') || (f[n] && f[n] != ',')) continue;
        }
        snprintf(p, sizeof p, "\\MOVIES\\%s.STR;1", NAMES[i]);
        if (!cd_find_file(p, &lba, &size)) continue;
        Movie *m = &G.m[G.count++];
        snprintf(m->name, sizeof m->name, "%s", NAMES[i]);
        m->lba = lba;
        m->sectors = (size + 2047) / 2048;
        m->frames = 0;
    }
    return G.count;
}
static int made(const Movie *m)
{
    char p[1100];
    path_in(p, sizeof p, "ui/movies/%s.mpg", m->name, 0);
    return exists(p);
}

/* a movie's sectors read in order from its track's file (once open: cd_read_raw opens it for each sector) */
typedef struct {
    FILE *f;
    uint32_t left, cur, have, need, w, h;
    uint8_t raw[2352], frame[2016 * 64];
} Str;
static int str_open(Str *s, const Movie *m)
{
    memset(s, 0, sizeof *s);
    s->cur = 0xFFFFFFFFu;
    for (int i = 0; i < cd_track_count; i++) {
        Track *t = &cd_tracks[i];
        if (m->lba < t->start || m->lba >= t->start + t->sectors) continue;
        s->f = fopen(t->path, "rb");
        uint32_t base = t->file_lba != t->file_start ? t->file_lba : t->start; /* (as cd_read_raw) */
        if (s->f && fseek(s->f, (long)(m->lba - base) * 2352, SEEK_SET)) fclose(s->f), s->f = NULL;
        s->left = m->sectors;
        return s->f != NULL;
    }
    return 0;
}
/* the next whole video frame (s->frame, s->need sectors' worth, s->w x s->h): 0 at the end */
static int str_next(Str *s)
{
    while (s->left) {
        s->left--;
        if (fread(s->raw, 1, 2352, s->f) != 2352) { s->left = 0; break; }
        const uint8_t *sub = s->raw + 16, *data = s->raw + 24;
        if (sub[2] & 0x04) continue; /* (sound) */
        if (data[0] != 0x60 || data[1] != 0x01) continue;
        uint32_t secno = data[4] | data[5] << 8, count = data[6] | data[7] << 8;
        uint32_t fno = data[8] | data[9] << 8 | data[10] << 16 | (uint32_t)data[11] << 24;
        if (fno != s->cur) { s->cur = fno; s->have = 0; s->need = count; }
        if (secno >= 64 || count > 64) continue;
        memcpy(s->frame + secno * 2016, data + 32, 2016);
        if (++s->have < s->need) continue;
        s->w = data[16] | data[17] << 8;
        s->h = data[18] | data[19] << 8;
        if (s->w > 640 || s->h > 480 || !s->w || !s->h) continue;
        return 1;
    }
    return 0;
}
static void str_close(Str *s)
{
    if (s->f) fclose(s->f);
    s->f = NULL;
}

/* ---- the upscaler ---- */

static void tool_paths(char *exe, char *models, size_t n)
{
    snprintf(exe, n, "%stools/realesrgan/" UPSCALER, ui_folder());
    snprintf(models, n, "%stools/realesrgan/models", ui_folder());
}

/* the upscaler and its two models in tools/realesrgan (from its release zip, the first time) */
static int tool_ready(void)
{
    char exe[1100], models[1100], p[1200];
    tool_paths(exe, models, sizeof exe);
    int have = exists(exe);
    for (int q = 0; q < 2 && have; q++) {
        snprintf(p, sizeof p, "%s/%s.bin", models, MODELS[q]);
        have = exists(p);
    }
    if (have) return 1;
    char dir[1100], zip[1200];
    snprintf(dir, sizeof dir, "%stools/realesrgan", ui_folder());
    SDL_CreateDirectory(models);
    snprintf(zip, sizeof zip, "%s/download.zip", dir);
    SDL_LockMutex(G.lock);
    snprintf(G.movie, sizeof G.movie, "%s", "");
    SDL_UnlockMutex(G.lock);
    fprintf(stderr, "hd movies: downloading the upscaler (%s)\n", UPSCALER_URL);
    if (!update_fetch_file(UPSCALER_URL, zip)) {
        set_error("could not download the upscaler: check the internet connection", UPSCALER_URL);
        return 0;
    }
    mz_zip_archive z;
    memset(&z, 0, sizeof z);
    if (!mz_zip_reader_init_file(&z, zip, 0)) { set_error("the upscaler's download is not a zip", zip); return 0; }
    int ok = 1;
    for (mz_uint i = 0; ok && i < mz_zip_reader_get_num_files(&z); i++) {
        char name[512];
        if (!mz_zip_reader_get_filename(&z, i, name, sizeof name)) continue;
        const char *base = strrchr(name, '/');
        base = base ? base + 1 : name;
        int want = !strcmp(base, UPSCALER) || !strcmp(base, "vcomp140.dll");
        for (int q = 0; q < 2; q++)
            if (!strncmp(base, MODELS[q], strlen(MODELS[q])) && base[strlen(MODELS[q])] == '.') want = 2;
        if (!want) continue;
        snprintf(p, sizeof p, "%s/%s%s", dir, want == 2 ? "models/" : "", base);
        ok = mz_zip_reader_extract_to_file(&z, i, p, 0);
#ifndef _WIN32
        if (ok && want == 1) chmod(p, 0755);
#endif
    }
    mz_zip_reader_end(&z);
    remove(zip);
    if (!ok || !exists(exe)) { set_error("the upscaler's download did not have it", UPSCALER); return 0; }
    return 1;
}

#ifdef _WIN32
#include <windows.h>
static int under_wine(void)
{
    HMODULE nt = GetModuleHandleA("ntdll.dll");
    return nt && GetProcAddress(nt, "wine_get_version") != NULL;
}
#endif

/* in/0 .. in/<par - 1> (PNGs) to out (JPEGs), 4x, by par upscalers at once; tile 0: the upscaler's own choice. 1 when
 * they ran (the caller counts what they made). JPEG: the Windows build writes a 1280 x 960 PNG in about 0.25 s, on one
 * core, longer than the light model's GPU work (0.065 s on a Legion Go); its JPEGs differ from the PNGs by 37 dB, mostly
 * color, not to be seen once the movie is MPEG. */
static int upscale(const char *in, const char *out, int tile, int expect, int par)
{
    char exe[1100], models[1100], t[16], dirs[MAX_PAR][1210];
    tool_paths(exe, models, sizeof exe);
    snprintf(t, sizeof t, "%d", tile);
    SDL_Process *procs[MAX_PAR] = {0};
    int started = 0;
    for (int j = 0; j < par; j++) {
        snprintf(dirs[j], sizeof dirs[j], "%s/%d", in, j);
        const char *args[] = {exe, "-i", dirs[j], "-o", out, "-n", MODELS[G.quality], "-s", "4", "-f", "jpg", "-m",
                              models, "-t", t, NULL};
        SDL_PropertiesID props = SDL_CreateProperties();
        SDL_SetPointerProperty(props, SDL_PROP_PROCESS_CREATE_ARGS_POINTER, (void *)args);
#ifdef _WIN32
        /* Windows: in the background (CREATE_NO_WINDOW: no console window over the game). Under Wine (Proton: the
         * Steam Deck, Linux) that start hangs before the program runs (Proton 11, 2026-12-04): no window there anyway */
        if (!under_wine())
            SDL_SetBooleanProperty(props, SDL_PROP_PROCESS_CREATE_BACKGROUND_BOOLEAN, true);
        else
#endif
        {
            SDL_SetNumberProperty(props, SDL_PROP_PROCESS_CREATE_STDIN_NUMBER, SDL_PROCESS_STDIO_NULL);
            SDL_SetNumberProperty(props, SDL_PROP_PROCESS_CREATE_STDOUT_NUMBER, SDL_PROCESS_STDIO_NULL);
            SDL_SetNumberProperty(props, SDL_PROP_PROCESS_CREATE_STDERR_NUMBER, SDL_PROCESS_STDIO_NULL);
        }
        procs[j] = SDL_CreateProcessWithProperties(props);
        SDL_DestroyProperties(props);
        started += procs[j] != NULL;
    }
    SDL_LockMutex(G.lock);
    memcpy(G.procs, procs, sizeof procs);
    SDL_UnlockMutex(G.lock);
    /* waited on while they make pictures: none new for STALL_S (a start that hangs, a driver stuck) and they are
     * stopped (the caller tries smaller tiles) */
    int seen = 0, alive = started;
    Uint64 last = SDL_GetTicksNS();
    while (alive) {
        SDL_Delay(250);
        alive = 0;
        for (int j = 0; j < par; j++)
            if (procs[j]) alive += !SDL_WaitProcess(procs[j], false, NULL);
        char f[1300];
        for (int k = 0; k < expect; k++) { /* (in any order: count them all) */
            snprintf(f, sizeof f, "%s/f_%04d.jpg", out, k);
            if (k >= seen && exists(f)) seen = k + 1, last = SDL_GetTicksNS();
        }
        int limit = seen ? STALL_S : STALL_FIRST_S;
        if (alive && SDL_GetTicksNS() - last > (Uint64)limit * 1000000000u) {
            fprintf(stderr, "hd movies: the upscaler made nothing new in %d s: stopped\n", limit);
            for (int j = 0; j < par; j++)
                if (procs[j]) SDL_KillProcess(procs[j], true), SDL_WaitProcess(procs[j], true, NULL);
            break;
        }
    }
    SDL_LockMutex(G.lock);
    memset(G.procs, 0, sizeof G.procs);
    SDL_UnlockMutex(G.lock);
    for (int j = 0; j < par; j++)
        if (procs[j]) SDL_DestroyProcess(procs[j]);
    return started == par;
}

/* ---- making the movies ---- */

static void remove_files(const char *dir, const char *ext, int count)
{
    char p[1200];
    for (int k = 0; k < count; k++) {
        snprintf(p, sizeof p, "%s/f_%04d.%s", dir, k, ext);
        remove(p);
    }
}

static int write_png(const char *path, const uint8_t *rgb, int w, int h)
{
    size_t len = 0;
    void *png = tdefl_write_image_to_png_file_in_memory_ex(rgb, w, h, 3, &len, 1, 0);
    if (!png) return 0;
    FILE *f = fopen(path, "wb");
    int ok = f && fwrite(png, 1, len, f) == len;
    if (f && fclose(f)) ok = 0;
    mz_free(png);
    return ok;
}
static uint8_t *read_image(const char *path, int *w, int *h)
{
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *b = n > 0 ? malloc((size_t)n) : NULL;
    int ok = b && fread(b, 1, (size_t)n, f) == (size_t)n;
    fclose(f);
    int c;
    uint8_t *px = ok ? stbi_load_from_memory(b, (int)n, w, h, &c, 3) : NULL;
    free(b);
    return px;
}

static void update_eta(void)
{
    int left = SDL_GetAtomicInt(&G.total) - SDL_GetAtomicInt(&G.done);
    if (G.work_frames >= 20)
        SDL_SetAtomicInt(&G.eta, (int)((double)G.work_ns / G.work_frames * left / 1e9 + 0.5));
}

/* one movie, from where it was left: 1 when made, 0 stopped or failed (G.error) */
static int make_movie(Movie *m)
{
    char dir[1100], in[1200], out[1200], p[1300];
    path_in(dir, sizeof dir, "ui/movies/work/%s", m->name, 0);
    snprintf(in, sizeof in, "%s/in", dir);
    snprintf(out, sizeof out, "%s/out", dir);
    int par = G.quality == HD_QUALITY_FAST ? 2 : 1; /* (the light model: a fast card's GPU work is shorter than one
                                                    * upscaler's reading and writing) */
    if (getenv("TM2PC_HD_MOVIES_PAR")) par = SDL_clamp(atoi(getenv("TM2PC_HD_MOVIES_PAR")), 1, MAX_PAR); /* (timings) */
    for (int j = 0; j < par; j++) {
        snprintf(p, sizeof p, "%s/%d", in, j);
        SDL_CreateDirectory(p);
    }
    SDL_CreateDirectory(out);
    int chunks = (int)((m->frames + CHUNK - 1) / CHUNK);
    { /* the segments made before with the other model: made again (not a movie half of each) */
        char q[1300], had[64] = "";
        snprintf(q, sizeof q, "%s/model.txt", dir);
        FILE *f = fopen(q, "rb");
        if (f) { size_t n = fread(had, 1, sizeof had - 1, f); had[n] = 0; fclose(f); }
        if (strcmp(had, MODELS[G.quality])) {
            for (int c = 0; c < chunks; c++) {
                snprintf(p, sizeof p, "%s/seg_%04d.m1v", dir, c);
                remove(p);
            }
            f = fopen(q, "wb");
            if (f) fputs(MODELS[G.quality], f), fclose(f);
        }
    }
    SDL_LockMutex(G.lock);
    snprintf(G.movie, sizeof G.movie, "%s", m->name);
    SDL_UnlockMutex(G.lock);
    Str *s = malloc(sizeof *s);
    uint8_t *rgb = malloc(640 * 480 * 3);
    int ok = s && rgb && str_open(s, m);
    if (!ok) set_error("could not read a movie from the disc", m->name);
    for (int c = 0; ok && c < chunks; c++) {
        if (SDL_GetAtomicInt(&G.stop)) { ok = 0; break; }
        int n = (int)(m->frames - (uint32_t)c * CHUNK < CHUNK ? m->frames - (uint32_t)c * CHUNK : CHUNK);
        char seg[1300];
        snprintf(seg, sizeof seg, "%s/seg_%04d.m1v", dir, c);
        if (exists(seg)) { /* made before: its frames passed over */
            for (int k = 0; k < n; k++) str_next(s);
            SDL_AddAtomicInt(&G.done, n);
            continue;
        }
        Uint64 t0 = SDL_GetTicksNS();
        for (int j = 0; j < MAX_PAR; j++) { /* (a stopped run's pictures: not upscaled again) */
            snprintf(p, sizeof p, "%s/%d", in, j);
            remove_files(p, "png", CHUNK);
        }
        remove_files(out, "jpg", CHUNK);
        int got = 0, w = 0, h = 0;
        for (int k = 0; k < n && str_next(s); k++) {
            if (!mdec_decode_frame(s->frame, s->need * 2016, (int)s->w, (int)s->h, rgb)) memset(rgb, 0, s->w * s->h * 3);
            snprintf(p, sizeof p, "%s/%d/f_%04d.png", in, k % par, k);
            if (!write_png(p, rgb, (int)s->w, (int)s->h)) { set_error("could not write its files: is the disk full?", p); ok = 0; break; }
            w = (int)s->w, h = (int)s->h;
            got++;
        }
        if (!ok || !got) break;
        Uint64 t1 = SDL_GetTicksNS();
        /* the upscaler: its own tile size (twice: a start that hung), then smaller ones (a card with little memory makes
         * nothing at the first) */
        static const int tiles[4] = {0, 0, 128, 64};
        int made_all = 0;
        for (int t = 0; t < 4 && !made_all && !SDL_GetAtomicInt(&G.stop); t++) {
            if (!upscale(in, out, tiles[t], got, par)) { set_error("could not start the upscaler", UPSCALER); ok = 0; break; }
            made_all = 1;
            for (int k = 0; k < got && made_all; k++) {
                snprintf(p, sizeof p, "%s/f_%04d.jpg", out, k);
                made_all = exists(p);
            }
            if (!made_all) fprintf(stderr, "hd movies: %s: the upscaler made nothing (tile %d): trying smaller tiles\n", m->name, tiles[t]);
        }
        if (!ok || SDL_GetAtomicInt(&G.stop)) { ok = 0; break; }
        if (!made_all) {
            set_error("the upscaler made no pictures: it needs graphics with Vulkan", m->name);
            ok = 0;
            break;
        }
        Uint64 t2 = SDL_GetTicksNS();
        /* the segment: each picture (cut to multiples of 16, as MPEG wants) and its repeat */
        char tmp[1320];
        snprintf(tmp, sizeof tmp, "%s.tmp", seg);
        FILE *f = fopen(tmp, "wb");
        int ew = w * 4 / 16 * 16, eh = h * 4 / 16 * 16;
        Mpeg1Enc *e = f ? mpeg1_enc_open(f, ew, eh, QSCALE) : NULL;
        uint8_t *crop = malloc((size_t)ew * eh * 3);
        for (int k = 0; e && crop && k < got && ok; k++) {
            int iw, ih;
            snprintf(p, sizeof p, "%s/f_%04d.jpg", out, k);
            uint8_t *px = read_image(p, &iw, &ih);
            if (!px || iw < ew || ih < eh) { free(px); set_error("the upscaler's pictures are not as expected", p); ok = 0; break; }
            for (int y = 0; y < eh; y++) memcpy(crop + (size_t)y * ew * 3, px + (size_t)y * iw * 3, (size_t)ew * 3);
            free(px);
            ok = mpeg1_enc_frame(e, crop, 1);
        }
        free(crop);
        if (!mpeg1_enc_close(e, 0)) ok = 0;
        if (f && fclose(f)) ok = 0;
        if (!e || !ok) {
            remove(tmp);
            if (!G.error[0]) set_error("could not write its files: is the disk full?", tmp);
            ok = 0;
            break;
        }
        remove(seg);
        if (rename(tmp, seg)) { set_error("could not write its files: is the disk full?", seg); ok = 0; break; }
        for (int j = 0; j < par; j++) {
            snprintf(p, sizeof p, "%s/%d", in, j);
            remove_files(p, "png", got);
        }
        remove_files(out, "jpg", got);
        SDL_AddAtomicInt(&G.done, got);
        if (getenv("TM2PC_HD_MOVIES_TIMES")) /* (timings: where a run's time goes) */
            fprintf(stderr, "hd movies: %s run %d: %d frames, read %.2f s, upscale %.2f s, encode %.2f s\n", m->name, c, got,
                    (t1 - t0) / 1e9, (t2 - t1) / 1e9, (SDL_GetTicksNS() - t2) / 1e9);
        G.work_ns += SDL_GetTicksNS() - t0;
        G.work_frames += got;
        update_eta();
    }
    if (s) str_close(s);
    free(s);
    free(rgb);
    if (!ok) return 0;
    /* all its segments: one movie, under its name */
    const char **segs = calloc((size_t)chunks + 1, sizeof *segs);
    char (*names)[1300] = calloc((size_t)chunks + 1, sizeof *names);
    for (int c = 0; segs && names && c < chunks; c++) {
        snprintf(names[c], sizeof names[c], "%s/seg_%04d.m1v", dir, c);
        segs[c] = names[c];
    }
    char final[1100], part[1200];
    path_in(final, sizeof final, "ui/movies/%s.mpg", m->name, 0);
    snprintf(part, sizeof part, "%s.part", final);
    ok = segs && names && mpeg1_mux(segs, chunks, part);
    if (ok) {
        remove(final);
        ok = !rename(part, final);
    }
    if (!ok) {
        remove(part);
        set_error("could not write its files: is the disk full?", final);
    } else {
        for (int c = 0; c < chunks; c++) remove(names[c]);
        snprintf(p, sizeof p, "%s/model.txt", dir);
        remove(p);
        for (int j = 0; j < MAX_PAR; j++) {
            snprintf(p, sizeof p, "%s/%d", in, j);
            SDL_RemovePath(p);
        }
        SDL_RemovePath(in);
        SDL_RemovePath(out);
        SDL_RemovePath(dir);
        path_in(p, sizeof p, "ui/movies/work", "", 0);
        SDL_RemovePath(p); /* (empty: the last movie made) */
        fprintf(stderr, "hd movies: %s made (%u frames)\n", final, m->frames);
    }
    free(segs);
    free(names);
    return ok;
}

static int SDLCALL worker(void *unused)
{
    (void)unused;
    G.work_ns = 0;
    G.work_frames = 0;
    SDL_SetAtomicInt(&G.eta, -1);
    int ok = tool_ready();
    /* the frames to make (each movie's counted from its sectors) */
    int total = 0;
    for (int i = 0; ok && i < G.count; i++) {
        Movie *m = &G.m[i];
        if (made(m)) continue;
        Str *s = malloc(sizeof *s);
        m->frames = 0;
        if (s && str_open(s, m))
            while (str_next(s)) m->frames++;
        if (s) str_close(s);
        free(s);
        total += (int)m->frames;
    }
    SDL_SetAtomicInt(&G.total, total);
    SDL_SetAtomicInt(&G.done, 0);
    for (int i = 0; ok && i < G.count; i++)
        if (!made(&G.m[i]) && G.m[i].frames) ok = make_movie(&G.m[i]);
    SDL_LockMutex(G.lock);
    snprintf(G.movie, sizeof G.movie, "%s", "");
    SDL_UnlockMutex(G.lock);
    if (ok && G.work_frames)
        fprintf(stderr, "hd movies: done: %d frames in %.0f s (%.3f s a frame, %s)\n", G.work_frames, G.work_ns / 1e9,
                G.work_ns / 1e9 / G.work_frames, MODELS[G.quality]);
    SDL_SetAtomicInt(&G.state, ok ? HD_DONE : SDL_GetAtomicInt(&G.stop) ? HD_IDLE : HD_FAILED);
    return ok;
}

/* ---- the outside ---- */

int hd_movies_missing(int *total)
{
    int running = SDL_GetAtomicInt(&G.state) == HD_RUNNING;
    if (!running) scan();
    int missing = 0;
    for (int i = 0; i < G.count; i++) missing += !made(&G.m[i]);
    if (total) *total = G.count;
    return missing;
}

int hd_movies_start(int quality)
{
    if (SDL_GetAtomicInt(&G.state) == HD_RUNNING) return 0;
    if (G.thread) SDL_WaitThread(G.thread, NULL), G.thread = NULL;
    if (!scan()) {
        if (G.lock) set_error("no movies found on the disc", "\\MOVIES");
        return 0;
    }
    G.quality = quality == HD_QUALITY_FAST ? HD_QUALITY_FAST : HD_QUALITY_BEST;
    G.error[0] = 0;
    SDL_SetAtomicInt(&G.stop, 0);
    SDL_SetAtomicInt(&G.done, 0);
    SDL_SetAtomicInt(&G.total, 0);
    SDL_SetAtomicInt(&G.eta, -1);
    SDL_SetAtomicInt(&G.state, HD_RUNNING);
    fprintf(stderr, "hd movies: making them (%s)\n", MODELS[G.quality]);
    G.thread = SDL_CreateThread(worker, "hd movies", NULL);
    if (!G.thread) SDL_SetAtomicInt(&G.state, HD_FAILED);
    return G.thread != NULL;
}

void hd_movies_stop(void)
{
    if (!G.thread) return;
    SDL_SetAtomicInt(&G.stop, 1);
    SDL_LockMutex(G.lock);
    for (int j = 0; j < MAX_PAR; j++)
        if (G.procs[j]) SDL_KillProcess(G.procs[j], true);
    SDL_UnlockMutex(G.lock);
    SDL_WaitThread(G.thread, NULL);
    G.thread = NULL;
    fprintf(stderr, "hd movies: stopped (made so far kept)\n");
}

int hd_movies_status(int *done, int *total, int *seconds_left, const char **movie, const char **error)
{
    if (done) *done = SDL_GetAtomicInt(&G.done);
    if (total) *total = SDL_GetAtomicInt(&G.total);
    if (seconds_left) *seconds_left = SDL_GetAtomicInt(&G.eta);
    if (movie) *movie = G.movie;
    if (error) *error = G.error;
    return SDL_GetAtomicInt(&G.state);
}

int hd_movies_cli(int quality)
{
    if (!hd_movies_start(quality)) {
        fprintf(stderr, "hd movies: %s\n", G.error[0] ? G.error : "could not start");
        return 1;
    }
    int last = -1;
    Uint64 t0 = SDL_GetTicksNS();
    while (SDL_GetAtomicInt(&G.state) == HD_RUNNING) {
        SDL_Delay(500);
        int d = SDL_GetAtomicInt(&G.done), t = SDL_GetAtomicInt(&G.total), eta = SDL_GetAtomicInt(&G.eta);
        if (d != last && t) {
            last = d;
            SDL_LockMutex(G.lock);
            printf("hd movies: %5.1f%% %-9s %d of %d frames, %.0f s so far", 100.0 * d / t, G.movie, d, t,
                   (SDL_GetTicksNS() - t0) / 1e9);
            SDL_UnlockMutex(G.lock);
            if (eta >= 0) printf(", about %d h %02d min left", eta / 3600, eta / 60 % 60);
            printf("\n");
            fflush(stdout);
        }
    }
    SDL_WaitThread(G.thread, NULL);
    G.thread = NULL;
    int st = SDL_GetAtomicInt(&G.state);
    printf("hd movies: %s%s%s (%.0f s)\n", st == HD_DONE ? "all made" : "failed", st == HD_DONE ? "" : ": ",
           st == HD_DONE ? "" : G.error, (SDL_GetTicksNS() - t0) / 1e9);
    return st == HD_DONE ? 0 : 1;
}
