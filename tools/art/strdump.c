/* A PS1 STR movie's frames as PPM files (tools/art/intro_hd.py): strdump in.raw outprefix [every]
 * in.raw: the movie's raw 2352-byte sectors. Built with the runtime's decoder:
 *     cc -O2 -Isrc/runtime tools/art/strdump.c src/runtime/mdec.c -o strdump */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "mdec.h"
int main(int argc, char **argv)
{
    FILE *f = fopen(argv[1], "rb");
    int every = argc > 3 ? atoi(argv[3]) : 1;
    uint8_t raw[2352], *frame = malloc(2016 * 64), *rgb = malloc(640 * 480 * 3);
    uint32_t cur = 0xFFFFFFFFu, have = 0, need = 0; int index = 0;
    while (fread(raw, 1, 2352, f) == 2352) {
        const uint8_t *sub = raw + 16, *data = raw + 24;
        if (sub[2] & 0x04) continue;
        if (data[0] != 0x60 || data[1] != 0x01) continue;
        uint32_t secno = data[4] | data[5] << 8, count = data[6] | data[7] << 8;
        uint32_t fno = data[8] | data[9] << 8 | data[10] << 16 | (uint32_t)data[11] << 24;
        uint32_t w = data[16] | data[17] << 8, h = data[18] | data[19] << 8;
        if (fno != cur) { cur = fno; have = 0; need = count; }
        if (secno >= 64 || need > 64) continue;
        memcpy(frame + secno * 2016, data + 32, 2016);
        if (++have < need) continue;
        int k = index++;
        if (k % every) continue;
        if (w > 640 || h > 480 || !mdec_decode_frame(frame, need * 2016, (int)w, (int)h, rgb)) { fprintf(stderr, "frame %d fails\n", k); continue; }
        char p[512]; snprintf(p, sizeof p, "%s_%04d.ppm", argv[2], k);
        FILE *o = fopen(p, "wb"); fprintf(o, "P6 %u %u 255\n", w, h); fwrite(rgb, 3, w * h, o); fclose(o);
    }
    printf("%d frames\n", index);
    return 0;
}
