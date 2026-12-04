/* HD movies made on the player's machine (OpenTM2-Remastered): every movie on the player's disc upscaled 4x by
 * Real-ESRGAN (realesrgan-ncnn-vulkan, any Vulkan graphics) into ui/movies/<NAME>.mpg, which movie.c plays in place
 * of the disc's pictures. Nothing of the game is downloaded: only the upscaler and its models, the first time. */
#ifndef HD_MOVIES_H
#define HD_MOVIES_H

enum { HD_QUALITY_FAST, HD_QUALITY_BEST };
enum { HD_IDLE, HD_RUNNING, HD_DONE, HD_FAILED };

/* the movies still to make (0: all made) and the disc's count; the disc must be open (cd_open) */
int hd_movies_missing(int *total);
/* start making them in the background (the disc open); 0 if it can't (already running, no disc) */
int hd_movies_start(int quality);
/* stop (the upscaler's run cut short): what is made stays, the next start goes on from there */
void hd_movies_stop(void);
/* the state (HD_x), and as it goes: frames made of all, seconds left (-1: not known yet), the movie, the reason it
 * failed (HD_FAILED); any pointer may be NULL */
int hd_movies_status(int *done, int *total, int *seconds_left, const char **movie, const char **error);
/* --make-hd-movies: the same, in the foreground, its progress on stdout; returns 0 when all are made */
int hd_movies_cli(int quality);

#endif
