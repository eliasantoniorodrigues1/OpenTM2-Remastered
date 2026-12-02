/* (OpenTM2 Remastered) The world's post-processing: after each view's 3D order table, before its HUD, the picture is
 * lit again from its depth (PSY-Z patch 35, shaders/post.frag.glsl): sky light and a key light from each surface's
 * facing, ambient occlusion, distance haze toward the sky's color, a filmic grade and a light sharpen. Display only:
 * nothing of the game's simulation reads it.
 *
 * Tests and tuning: TM2PC_POSTFX=0 turns it off; TM2PC_POSTFX=ao,light,haze,grade[,haze start,haze range,sharpen,
 * occlusion radius[,saturation[,sun share]]] sets the amounts (0..1) and distances (w units, 8 a world unit). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "runtime/runtime.h"
#include "runtime/gpu_backend.h"

static float params[20] = {
    0, 0, 0, 0,                /* the projection's center and H: each view's own (below) */
    1.0f, 0.85f, 0.35f, 1.0f,  /* amount: occlusion, light, haze, grade */
    450.0f, 6000.0f, 0.8f, 45.0f, /* shape: haze start, haze range, sharpen, occlusion radius (w: Los Angeles's near walls ~300) */
    0.78f, 0.70f, 0.80f, 1.3f, /* haze color without a sky (dusk), saturation */
    -0.45f, 0.65f, -0.35f, 0.6f, /* sun: from the upper left, a little behind the eye; its share of the light */
};
static int state = -1; /* -1 unread, 0 off, 1 on */

void vp_post_world(void)
{
    if (state < 0) {
        const char *e = getenv("TM2PC_POSTFX");
        state = !(e && !strcmp(e, "0"));
        if (e && strchr(e, ',')) {
            float v[10];
            int n = sscanf(e, "%f,%f,%f,%f,%f,%f,%f,%f,%f,%f", &v[0], &v[1], &v[2], &v[3], &v[4], &v[5], &v[6], &v[7],
                           &v[8], &v[9]);
            for (int i = 0; i < n && i < 8; i++) params[4 + i] = v[i];
            if (n >= 9) params[15] = v[8];
            if (n >= 10) params[19] = v[9];
        }
        fprintf(stderr, "postfx: %s (occlusion %.2f, light %.2f, haze %.2f, grade %.2f)\n", state ? "on" : "off",
                params[4], params[5], params[6], params[7]);
    }
    if (!state) return;
    const uint32_t *c = M.cpu.gte_ctrl;
    params[0] = (float)(int32_t)c[24] / 65536.0f; /* OFX */
    params[1] = (float)(int32_t)c[25] / 65536.0f; /* OFY */
    params[2] = (float)(c[26] & 0xFFFF);          /* H */
    if (params[2] < 16.0f) return;
    static int told;
    int done = gpu_backend->post_world(params, 20);
    if (!told && done) {
        told = 1;
        fprintf(stderr, "postfx: first view (center %.0f,%.0f, H %.0f)\n", params[0], params[1], params[2]);
    }
}
