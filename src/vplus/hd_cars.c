/* (OpenTM2 Remastered) HD cars: a car's body drawn as a modern mesh by the renderer itself (PSY-Z patch 36), in place
 * of its PS1 polygons. Display only: the game still runs every car as before (its model's nodes, hit boxes, the
 * emitter's other meshes); only some draw entries are taken out of the emitter's list and drawn natively.
 *
 * - ui/cars/<CODE>.hdm and <CODE>.jpg (tools/art/car_hd_mesh.py): the mesh in the car's model frame and units in
 *   groups (the body, each wheel with its centre), its texture, and the signatures of the PS1 meshes it stands for
 *   (FNV-1a of the first 4 vertices and the primitive count: vertices are never rewritten at load). Signatures: 3 intact
 *   bodies (its LODs), 3 damaged ones, then the tires and other parts it covers (left out: the HD body has them); HDM3
 *   adds each one's place in its look (a body under an offset node is drawn back in the look's frame). HDM4
 *   (tools/art/car_faithful.py) adds after the signature count how many lead the list as bodies (the HD body drawn
 *   in their place): the 6 above, then car select's own models of the car (SHELLDB1/CARSEL.DMD, the same body moved
 *   in its frame: its place says by how much); the rest are only taken out. A body's sprites stay (sprites_only).
 * - The model emitter (800CDC54, vplus/precise.c's vp_ModelEmit) gets each view's draw entries: {mesh, translation,
 *   shift, light record, rotation slot}. A matching entry of a world view is taken out and recorded with the camera
 *   transform it would have used (the slot's rotation R, R * translation), the projection (OFX, OFY, H) and the PS1
 *   lighting (the slot's light matrix, the light record's colors): the GTE's own numbers, as floats.
 * - The wheels: each car seen is followed from one frame to the next (its translation, which is relative to the
 *   camera: taken against a still arena mesh's, the view's anchor, it is the car's own motion); its motion in its own frame
 *   (the object's rotation O = C^T R, C the camera's: rotation slot 0, the root's) turns the wheels by the distance
 *   rolled and steers the front ones by the turn rate (a bicycle model).
 * - The world order table's walk (runtime/gpu.c) draws the recorded meshes once the sky's slots are done, before the
 *   rest of the 3D (vp_hd_cars_draw): the depth test sorts them with the world's polygons both ways.
 *
 * Tests: TM2PC_HD_CARS=0 off. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "runtime/runtime.h"
#include "runtime/gpu_backend.h"

#define STB_IMAGE_STATIC
#define STB_IMAGE_IMPLEMENTATION
#define STBI_ONLY_JPEG
#define STBI_NO_STDIO
#include "stb_image.h"

const char *ui_folder(void);
int port_ot_is_world(uint32_t madr); /* vplus/port_config.c */

enum { CARS = 16, SIGS = 48, GROUPS = 8, QUEUE = 64, INSTANCES = 32, BODIES = 3 }; /* (CARS: the renderer's mesh slots) */
static const char *const CODES[] = {"RK", "HH", "OT", "WH", "MG", "PV", "TH", "SP", "IR", "AX", "FL", "HS", "ST", "MN", "BB"};
static struct {
    int slot, nsig, ndraw, ngroup; /* (ndraw: the leading signatures the HD body is drawn for, the rest only taken out) */
    uint32_t sig[SIGS];
    float off[SIGS][3]; /* each mesh's place in its look (HDM3): the HD body is drawn in the look's frame */
    struct { int first, count, kind; float pivot[3]; } group[GROUPS];
    float radius, wheelbase;
} cars[CARS];
static int ncars, state = -1; /* -1 not loaded, 0 off, 1 on */

typedef struct {
    uint32_t ot;
    int car, inst;
    float p[64];
} Draw;
static Draw queue[QUEUE];
static int nqueue;
static uint32_t walked_ot[8]; /* order tables walked since their last entries were recorded */
static int nwalked;

static struct { /* each view's anchor: an arena mesh (rotation slot 0) seen in its draw entries */
    uint32_t ot, mesh;
    float t[3];
    int gen;
} anchor[8];

static struct {
    int car, gen;          /* the anchor generation its place is against */
    float t[3], o[9];      /* place against the anchor, object rotation (rows) */
    float spin, steer;
    uint64_t vb;           /* the VBlank last updated */
    int live;
} inst[INSTANCES];

static uint32_t fnv(const uint8_t *b, int n, uint32_t h)
{
    for (int i = 0; i < n; i++) h = (h ^ b[i]) * 0x01000193u;
    return h;
}

static void *read_file(const char *path, long *size)
{
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    fseek(f, 0, SEEK_END);
    *size = ftell(f);
    fseek(f, 0, SEEK_SET);
    void *p = *size > 0 ? malloc((size_t)*size) : NULL;
    if (p && fread(p, 1, (size_t)*size, f) != (size_t)*size) { free(p); p = NULL; }
    fclose(f);
    return p;
}

static void load(void)
{
    const char *e = getenv("TM2PC_HD_CARS");
    state = !(e && !strcmp(e, "0"));
    if (!state || !gpu_backend->mesh_load) { state = 0; return; }
    for (unsigned k = 0; k < sizeof CODES / sizeof CODES[0] && ncars < CARS; k++) {
        char path[1024];
        long n = 0, tn = 0;
        snprintf(path, sizeof path, "%sui/cars/%s.hdm", ui_folder(), CODES[k]);
        uint8_t *m = read_file(path, &n);
        if (!m) continue;
        snprintf(path, sizeof path, "%sui/cars/%s.jpg", ui_folder(), CODES[k]);
        uint8_t *t = read_file(path, &tn);
        uint32_t nv = 0, ni = 0, ns = 0, ng = 0, nd = 2 * BODIES;
        int v4 = n >= 4 && !memcmp(m, "HDM4", 4), v3 = v4 || (n >= 4 && !memcmp(m, "HDM3", 4));
        int ok = t && n >= 24 && (v3 || !memcmp(m, "HDM2", 4));
        if (ok) memcpy(&nv, m + 4, 4), memcpy(&ni, m + 8, 4), memcpy(&ns, m + 12, 4);
        if (ok && v4) memcpy(&nd, m + 16, 4);
        long sb = v4 ? 20 : 16; /* (the signatures) */
        long gs = sb + 4L * ns + (v3 ? 12L * ns : 0); /* (the group count) */
        ok = ok && ns >= BODIES * 2 && ns <= SIGS && nd >= 2 * BODIES && nd <= ns && gs + 4 <= n;
        if (ok) memcpy(&ng, m + gs, 4);
        long at = gs + 4 + 24L * ng;
        ok = ok && ng >= 1 && ng <= GROUPS && at + 32L * nv + 4L * ni <= n;
        int tw = 0, th = 0, comp;
        uint8_t *rgba = ok ? stbi_load_from_memory(t, (int)tn, &tw, &th, &comp, 4) : NULL;
        if (rgba && gpu_backend->mesh_load(ncars, (const float *)(m + at), (int)nv, (const unsigned *)(m + at + 32 * nv), (int)ni,
                                           rgba, tw, th)) {
            cars[ncars].slot = ncars;
            cars[ncars].nsig = (int)ns;
            cars[ncars].ndraw = (int)nd;
            cars[ncars].ngroup = (int)ng;
            memcpy(cars[ncars].sig, m + sb, 4 * ns);
            memset(cars[ncars].off, 0, sizeof cars[ncars].off);
            if (v3) memcpy(cars[ncars].off, m + sb + 4 * ns, 12 * ns);
            float yf = 0, yr = 0, zc = 0, zmin = 1e9f;
            for (uint32_t gi = 0; gi < ng; gi++) {
                const uint8_t *g = m + gs + 4 + 24 * gi;
                uint32_t w[3];
                memcpy(w, g, 12);
                cars[ncars].group[gi].first = (int)w[0], cars[ncars].group[gi].count = (int)w[1], cars[ncars].group[gi].kind = (int)w[2];
                memcpy(cars[ncars].group[gi].pivot, g + 12, 12);
                if (w[2] == 1) yf = cars[ncars].group[gi].pivot[1], zc = cars[ncars].group[gi].pivot[2];
                if (w[2] == 2) yr = cars[ncars].group[gi].pivot[1], zc = zc ? zc : cars[ncars].group[gi].pivot[2]; /* (Axel: rear only) */
            }
            for (uint32_t i = 0; i < nv; i++) { /* (the lowest point: the tires' contact, for the radius) */
                float z;
                memcpy(&z, m + at + 32 * i + 8, 4);
                if (z < zmin) zmin = z;
            }
            cars[ncars].radius = zc - zmin > 1 ? zc - zmin : 9;
            cars[ncars].wheelbase = yf - yr > 1 ? yf - yr : 60;
            fprintf(stderr, "hd cars: %s, %u triangles in %u parts, texture %dx%d, wheels r %.1f base %.1f\n", CODES[k], ni / 3, ng,
                    tw, th, cars[ncars].radius, cars[ncars].wheelbase);
            ncars++;
        } else
            fprintf(stderr, "hd cars: %s not loaded\n", CODES[k]);
        if (rgba) stbi_image_free(rgba);
        free(m);
        free(t);
    }
    if (!ncars) state = 0;
}

static int depth_on(void)
{
    extern int gte_precise_on, gpu_depth_on;
    return gte_precise_on >= 2 && gpu_depth_on && gpu_backend->polygon_depth;
}

/* a car seen this frame: the instance it continues (its wheels moved on by its motion since), or a new one */
static int follow(int car, const float *t, const float *o, int gen)
{
    int best = -1;
    float bd = 80.0f * 80.0f;
    for (int i = 0; i < INSTANCES; i++) {
        if (!inst[i].live || inst[i].car != car || M.vblanks - inst[i].vb > 30) continue;
        float d = 0;
        for (int k = 0; k < 3; k++) d += (t[k] - inst[i].t[k]) * (t[k] - inst[i].t[k]);
        if (d < bd || inst[i].gen != gen) bd = d < bd ? d : bd, best = i;
    }
    if (best < 0) {
        for (int i = 0; i < INSTANCES && best < 0; i++)
            if (!inst[i].live || M.vblanks - inst[i].vb > 30) best = i;
        if (best < 0) best = 0;
        inst[best].live = 1, inst[best].car = car, inst[best].spin = inst[best].steer = 0;
        memcpy(inst[best].t, t, sizeof inst[best].t), memcpy(inst[best].o, o, sizeof inst[best].o);
        inst[best].vb = M.vblanks, inst[best].gen = gen;
        return best;
    }
    if (inst[best].vb == M.vblanks) return best; /* (another view of the same frame) */
    if (inst[best].gen != gen) { /* (another anchor: its place starts again) */
        memcpy(inst[best].t, t, sizeof inst[best].t), memcpy(inst[best].o, o, sizeof inst[best].o);
        inst[best].vb = M.vblanks, inst[best].gen = gen;
        return best;
    }
    float d[3] = {t[0] - inst[best].t[0], t[1] - inst[best].t[1], t[2] - inst[best].t[2]}, dm[3];
    for (int k = 0; k < 3; k++) dm[k] = o[0 * 3 + k] * d[0] + o[1 * 3 + k] * d[1] + o[2 * 3 + k] * d[2]; /* O^T d */
    /* the speed: the ground distance moved, forward or back by the motion's sign along the car (the slot-0 matrix holds
     * a scale and a flip, measured: O's own forward axis came out about -0.8 of the distance) */
    static int flip = -2;
    if (flip == -2) flip = getenv("TM2PC_HD_STEER_FLIP") ? -1 : 1;
    float fwd = (dm[1] < 0 ? 1.0f : -1.0f) * sqrtf(d[0] * d[0] + d[1] * d[1]), r = cars[car].radius;
    if (fabsf(fwd) < 200) inst[best].spin = fmodf(inst[best].spin - fwd / r, 6.2831853f);
    /* the turn since: (O_prev^T O) about the model's z */
    const float *a = inst[best].o;
    float s = 0, c = 0;
    for (int k = 0; k < 3; k++) s += a[k * 3 + 1] * o[k * 3 + 0], c += a[k * 3 + 0] * o[k * 3 + 0];
    float yaw = atan2f(s, c);
    float want = fabsf(fwd) > 0.3f ? flip * atanf(cars[car].wheelbase * yaw / fwd) : inst[best].steer * 0.9f;
    if (want > 0.5f) want = 0.5f;
    if (want < -0.5f) want = -0.5f;
    inst[best].steer += (want - inst[best].steer) * 0.35f;
    static int dbg = -1;
    if (dbg < 0) dbg = getenv("TM2PC_HD_CARS_LOG") != NULL;
    if (dbg && M.vblanks % 30 == 0)
        fprintf(stderr, "hd cars: car %d at %.0f %.0f %.0f: moved %.2f (model %.2f %.2f %.2f), turn %.4f, spin %.2f, steer %.2f\n", best, t[0],
                t[1], t[2], sqrtf(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]), dm[0], dm[1], dm[2], yaw, inst[best].spin, inst[best].steer);
    memcpy(inst[best].t, t, sizeof inst[best].t), memcpy(inst[best].o, o, sizeof inst[best].o);
    inst[best].vb = M.vblanks;
    return best;
}

/* A body's sprites and beams (primitive kinds other than 3 and 4: Sweet Tooth's flaming head and the speaker under it,
 * Mr. Grimm's, Mr. Slam's and Dark Tooth's beams) face the camera: the HD mesh cannot hold them, so they stay the PS1's.
 * Its draw entry is kept, pointed at a copy of the mesh holding only those primitives (the header and the records,
 * in the port's spare RAM below DM_TEXT, one place per mesh: the walker rebuilds the entries for every draw, so
 * nothing is put back). 0: none, or no room (the entry taken out as before). */
enum { CLONE_BASE = 0x80DFC000u, CLONE_SIZE = 0x180u, CLONES = 32 }; /* (0x80DFC000-0x80DFEFFF: no other user) */
static uint32_t clone_of[CLONES]; /* the mesh each place copies (0: free) */
static uint32_t sprites_only(CPU *c, uint32_t mesh)
{
    if (mesh >= CLONE_BASE && mesh < CLONE_BASE + CLONES * CLONE_SIZE) return mesh; /* (an entry seen again) */
    uint32_t prims = mem_r32(c, mesh + 0x0C), n = mem_r32(c, mesh + 0x10), hdr = prims - mesh;
    if ((hdr != 0x2C && hdr != 0x58) || n > 1024) return 0;
    uint32_t at = prims, out = 0, nout = 0, place = 0, k;
    for (k = 0; k < CLONES && clone_of[k] && clone_of[k] != mesh; k++) {}
    for (uint32_t i = 0; i < n; i++) {
        const uint8_t *r = mem_direct(c, at, 16);
        if (!r || !r[2]) return 0;
        uint32_t len = 4u * r[2], kind = (r[14] & 7u);
        if (kind != 3 && kind != 4) {
            if (k == CLONES) return 0;
            if (!out) place = CLONE_BASE + k * CLONE_SIZE, out = place + hdr;
            if (out + len > place + CLONE_SIZE) return 0;
            const uint8_t *src = mem_direct(c, at, (int)len);
            uint8_t *dst = mem_direct(c, out, (int)len);
            if (!src || !dst) return 0;
            memcpy(dst, src, len);
            out += len, nout++;
        }
        at += len;
    }
    if (!nout) return 0;
    uint8_t *dst = mem_direct(c, place, (int)hdr);
    const uint8_t *src = mem_direct(c, mesh, (int)hdr);
    if (!dst || !src) return 0;
    memcpy(dst, src, hdr);
    mem_w32(c, place + 0x0C, place + hdr);
    mem_w32(c, place + 0x10, nout);
    clone_of[k] = mesh;
    return place;
}

/* the emitter's draw entries (r5, r6 entries of 32 bytes), its context (r4: the order table at +0), the rotation slots
 * (r7) and the light slots (the 5th argument): matching entries recorded and taken out of the list */
void vp_hd_cars_emit(CPU *c)
{
    if (state < 0) load();
    {   /* tests: TM2PC_HD_CARS_ENTRIES=1, each view's draw entries once a second (the mesh, its signature, its slot) */
        static int dbg = -1;
        if (dbg < 0) dbg = getenv("TM2PC_HD_CARS_ENTRIES") != NULL;
        if (dbg && M.vblanks % 60 == 0) {
            uint32_t ot0 = mem_r32(c, c->r[4]);
            for (int i = 0; i < (int)c->r[6] && i < 400; i++) {
                uint32_t e = c->r[5] + 32u * (uint32_t)i, mesh = mem_r32(c, e);
                const uint8_t *vp = mem_direct(c, mem_direct(c, mesh, 0x14) ? mem_r32(c, mesh + 4) : 0, 32);
                uint32_t prims = mem_direct(c, mesh, 0x14) ? mem_r32(c, mesh + 0x10) : 0;
                fprintf(stderr, "hd entries: vb %llu ot %08X world %d depth %d entry %d/%d mesh %08X sig %08X slot %u\n",
                        (unsigned long long)M.vblanks, ot0, port_ot_is_world(ot0), depth_on(), i, (int)c->r[6], mesh,
                        vp ? fnv((const uint8_t *)&prims, 4, fnv(vp, 32, 0x811C9DC5u)) : 0, mem_r32(c, e + 0x18));
            }
        }
    }
    if (!state || !depth_on()) return;
    uint32_t ctx = c->r[4], entries = c->r[5], rot = c->r[7];
    int count = (int)c->r[6];
    uint32_t light = mem_r32(c, c->r[29] + 16);
    uint32_t ot = mem_r32(c, ctx);
    if (!port_ot_is_world(ot)) return;
    for (int w = 0; w < nwalked; w++) /* (a view drawn since: its old entries go) */
        if (walked_ot[w] == ot) {
            int k = 0;
            for (int q = 0; q < nqueue; q++)
                if (queue[q].ot != ot) queue[k++] = queue[q];
            nqueue = k;
            walked_ot[w] = walked_ot[--nwalked];
            break;
        }
    const uint32_t *g = M.cpu.gte_ctrl;
    float ofx = (float)(int32_t)g[24] / 65536.0f, ofy = (float)(int32_t)g[25] / 65536.0f, h = (float)(g[26] & 0xFFFF);
    const uint8_t *cam = mem_direct(c, rot, 20); /* (slot 0: the root's, the camera alone) */
    int an = 0; /* the view's anchor: its arena mesh again (its translation now), else the first arena mesh here */
    while (an < 8 && anchor[an].ot && anchor[an].ot != ot) an++;
    if (an == 8) an = 0, memset(anchor, 0, sizeof anchor);
    anchor[an].ot = ot;
    int found = 0, first_still = -1;
    for (int i = 0; i < count && i < 4096; i++) {
        uint32_t e = entries + 32u * (uint32_t)i;
        if (mem_r32(c, e + 0x18) != 0) continue;
        if (first_still < 0) first_still = i;
        if (mem_r32(c, e) == anchor[an].mesh) {
            for (int k = 0; k < 3; k++) anchor[an].t[k] = (float)(int32_t)mem_r32(c, e + 4 + 4u * (uint32_t)k);
            found = 1;
            break;
        }
    }
    if (!found && first_still >= 0 && (!anchor[an].mesh || count > 0)) {
        uint32_t e = entries + 32u * (uint32_t)first_still;
        anchor[an].mesh = mem_r32(c, e);
        for (int k = 0; k < 3; k++) anchor[an].t[k] = (float)(int32_t)mem_r32(c, e + 4 + 4u * (uint32_t)k);
        anchor[an].gen++;
    }
    for (int i = 0; i < count && i < 4096; i++) {
        uint32_t e = entries + 32u * (uint32_t)i, mesh = mem_r32(c, e);
        if (!mem_direct(c, mesh, 0x14)) continue;
        const uint8_t *vp = mem_direct(c, mem_r32(c, mesh + 4), 32);
        if (!vp) continue;
        int car = -1, sigi = -1;
        uint32_t prims = mem_r32(c, mesh + 0x10), sig = fnv((const uint8_t *)&prims, 4, fnv(vp, 32, 0x811C9DC5u));
        for (int k = 0; k < ncars && car < 0; k++)
            for (int s = 0; s < cars[k].nsig; s++)
                if (sig == cars[k].sig[s]) { car = k, sigi = s; break; }
        if (car < 0) continue;
        int body = sigi < cars[car].ndraw; /* (the intact and damaged LODs, then car select's models: HDM4) */
        if (body && nqueue < QUEUE) {
            int slot = (int)mem_r32(c, e + 0x18);
            const uint8_t *r = mem_direct(c, rot + 32u * (uint32_t)slot, 20);
            const uint8_t *l = mem_direct(c, light + 32u * (uint32_t)slot, 20);
            const uint8_t *lr = mem_direct(c, mem_r32(c, mem_r32(c, e + 0x14) + 4), 32);
            if (r && l && lr && cam) {
                Draw *d = &queue[nqueue];
                float *p = d->p;
                int16_t R[9], L[9], LR[9], C[9];
                int32_t bk[3];
                memcpy(R, r, 18), memcpy(L, l, 18), memcpy(LR, lr + 12, 18), memcpy(bk, lr, 12), memcpy(C, cam, 18);
                float t[3]; /* (less the mesh's place in its look: the HD body is in the look's frame) */
                for (int k = 0; k < 3; k++) t[k] = (float)(int32_t)mem_r32(c, e + 4 + 4u * (uint32_t)k) - cars[car].off[sigi][k];
                memset(p, 0, sizeof d->p);
                for (int row = 0; row < 3; row++) {
                    for (int col = 0; col < 3; col++) p[row * 4 + col] = R[row * 3 + col] / 4096.0f;
                    p[row * 4 + 3] = p[row * 4] * t[0] + p[row * 4 + 1] * t[1] + p[row * 4 + 2] * t[2];
                    p[16 + row * 5] = 1.0f; /* (the part: identity) */
                    for (int col = 0; col < 3; col++) {
                        p[28 + row * 4 + col] = L[row * 3 + col] / 4096.0f;
                        p[40 + row * 4 + col] = LR[row * 3 + col] / 4096.0f;
                    }
                    p[52 + row] = (float)bk[row] * 16.0f / 4096.0f; /* (the GTE's BK: lr << 4, 4096 = 1) */
                }
                p[12] = ofx, p[13] = ofy, p[14] = h;
                p[55] = 127.0f / 128.0f;
                for (int k = 0; k < 3; k++) /* the eye in the model frame: -R^T T */
                    p[56 + k] = -(p[0 * 4 + k] * p[3] + p[1 * 4 + k] * p[7] + p[2 * 4 + k] * p[11]);
                p[59] = 0.55f;                        /* gloss */
                p[60] = sigi >= BODIES && sigi < 2 * BODIES ? 1.0f : 0.0f; /* damaged */
                float o[9]; /* O = C^T R (rows) */
                for (int a = 0; a < 3; a++)
                    for (int b = 0; b < 3; b++)
                        o[a * 3 + b] = (C[0 * 3 + a] * R[0 * 3 + b] + C[1 * 3 + a] * R[1 * 3 + b] + C[2 * 3 + a] * R[2 * 3 + b]) / (4096.0f * 4096.0f);
                float rel[3] = {t[0] - anchor[an].t[0], t[1] - anchor[an].t[1], t[2] - anchor[an].t[2]};
                d->ot = ot, d->car = car, d->inst = follow(car, rel, o, anchor[an].gen);
                nqueue++;
            }
        }
        uint32_t keep = body ? sprites_only(c, mesh) : 0;
        if (keep) { /* (its sprites still drawn by the emitter: the entry now holds them alone) */
            mem_w32(c, e, keep);
            continue;
        }
        for (int j = i; j + 1 < count; j++) /* (taken out: the rest moved down one) */
            for (uint32_t w = 0; w < 32; w += 4) mem_w32(c, entries + 32u * (uint32_t)j + w, mem_r32(c, entries + 32u * (uint32_t)(j + 1) + w));
        count--, i--;
    }
    c->r[6] = (uint32_t)count;
}

/* a part's transform in the model: a wheel turned by spin about its axle (x) and, in front, steered about z */
static void wheel_part(float *part, const float *pv, float spin, float steer)
{
    float cs = cosf(spin), ss = sinf(spin), ct = cosf(steer), st = sinf(steer);
    /* Rz(steer) * Rx(spin) */
    float m[9] = {ct, -st * cs, st * ss, st, ct * cs, -ct * ss, 0, ss, cs};
    for (int row = 0; row < 3; row++) {
        for (int col = 0; col < 3; col++) part[row * 4 + col] = m[row * 3 + col];
        part[row * 4 + 3] = pv[row] - (m[row * 3] * pv[0] + m[row * 3 + 1] * pv[1] + m[row * 3 + 2] * pv[2]);
    }
}

/* the world order table at madr is being walked, its sky done: its recorded meshes drawn now */
void vp_hd_cars_draw(uint32_t madr)
{
    if (state <= 0 || !nqueue) return;
    uint32_t ot = 0;
    uint32_t best = 0x10000u; /* (the DMA's address: physical; the nearest table below it: double-buffered tables sit 0x4000 apart) */
    for (int q = 0; q < nqueue; q++) {
        uint32_t d = (madr & 0xFFFFFFu) - (queue[q].ot & 0xFFFFFFu);
        if (d < best) best = d, ot = queue[q].ot;
    }
    if (!ot) return;
    static int told;
    for (int q = 0; q < nqueue; q++) {
        if (queue[q].ot != ot) continue;
        Draw *d = &queue[q];
        int car = d->car;
        for (int gi = 0; gi < cars[car].ngroup; gi++) {
            float p[64];
            memcpy(p, d->p, sizeof p);
            int kind = cars[car].group[gi].kind;
            if (kind) wheel_part(p + 16, cars[car].group[gi].pivot, inst[d->inst].spin, kind == 1 ? inst[d->inst].steer : 0.0f);
            p[61] = (float)cars[car].group[gi].first;
            p[62] = (float)cars[car].group[gi].count;
            gpu_backend->mesh_draw(cars[car].slot, p, 64);
        }
        if (!told++)
            fprintf(stderr, "hd cars: first draw (camera %.0f %.0f %.0f, H %.0f, center %.0f,%.0f, light %.2f %.2f %.2f, eye %.0f %.0f %.0f)\n",
                    d->p[3], d->p[7], d->p[11], d->p[14], d->p[12], d->p[13], d->p[52], d->p[53], d->p[54], d->p[56], d->p[57], d->p[58]);
    }
    int seen = 0;
    for (int w = 0; w < nwalked; w++) seen |= walked_ot[w] == ot;
    if (!seen && nwalked < 8) walked_ot[nwalked++] = ot;
}
