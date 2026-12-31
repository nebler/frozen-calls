// start ELF FOLDER: starts a program once, as the server does, and writes its memory after that into FOLDER/<number of the image>/start.
// Prints the number. For the debug files of build.sh (GUEST_SYMBOLS=1).
#include "wall.h"
#include <stdio.h>
#include <sys/stat.h>
int main(int argc, char **argv) {
    if (argc != 3)
        return 2;
    wall_boot(argv[1]);
    char path[1100];
    u words;
    const u *memory = wall_fresh(0, &words);
    snprintf(path, sizeof path, "%s/%016llx", argv[2], (unsigned long long)wall_image);
    mkdir(path, 0777);
    snprintf(path, sizeof path, "%s/%016llx/start", argv[2], (unsigned long long)wall_image);
    FILE *f = fopen(path, "wb");
    if (!f || fwrite(memory, 8, words, f) != words || fclose(f)) {
        perror(path);
        return 1;
    }
    printf("%016llx\n", (unsigned long long)wall_image);
}
