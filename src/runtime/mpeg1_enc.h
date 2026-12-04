/* A small MPEG-1 video encoder (OpenTM2-Remastered, hd_movies.c): the HD movies the player makes from its own disc,
 * played by pl_mpeg (movie.c). Intra pictures only, each followed by repeats (P pictures with every macroblock
 * copied: a few bytes), so a 15 frames a second movie plays at MPEG-1's 30. */
#ifndef MPEG1_ENC_H
#define MPEG1_ENC_H
#include <stdint.h>
#include <stdio.h>

typedef struct Mpeg1Enc Mpeg1Enc;

/* An elementary video stream (a segment of a movie) to f: w x h (multiples of 16), 30 frames a second, qscale 1-31
 * (lower: sharper and bigger). first_temporal: unused (each picture starts its own group). */
Mpeg1Enc *mpeg1_enc_open(FILE *f, int w, int h, int qscale);
/* one picture (rgb: w*h*3), then `repeats` copies of it */
int mpeg1_enc_frame(Mpeg1Enc *e, const uint8_t *rgb, int repeats);
/* the stream ended (sequence end code); returns 0 if a write failed */
int mpeg1_enc_close(Mpeg1Enc *e, int end_sequence);

/* Elementary streams (the segments, in order) wrapped as one MPEG-1 program stream (what pl_mpeg reads), each picture
 * with its time (30 a second). Returns 0 on failure. */
int mpeg1_mux(const char *const *segments, int count, const char *out_path);
#endif
