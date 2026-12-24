// Skeleton of a provider for paused Blood functions. See FRAMES.md: what is known, the proposed payload, the questions.
#include <stdint.h>
#include <stdio.h>
#include <string.h>
// To be written with the compiler's own save and resume code. Both return 0 when done.
static int frame_freeze(uint64_t number, const char *file) { (void)number, (void)file; return -1; }
static int frame_resume(const char *directory) { (void)directory; return -1; }
int main(int c, char **v) {
    if (c == 3 && !strcmp(v[1], "info")) // build 0 on purpose: nothing real may ever match it
        return printf("kind 2\npayload_format 1\nfamily arm64\nfeatures 1\nprogram %064d\nstart %064d\nmaker frame-skeleton\n", 0, 0), 0;
    int r = c == 6 && !strcmp(v[1], "freeze") ? frame_freeze(0, v[5]) : c == 4 && !strcmp(v[1], "resume") ? frame_resume(v[3]) : -2;
    if (r == -1) fprintf(stderr, "saving and continuing Blood frames is not written yet\n");
    return r ? 3 : 0;
}
