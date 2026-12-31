// The store of program images: where a server finds the program of a call that another build has saved. Today a folder
// that all servers see (FROZEN_IMAGES). Without one, only this server's own image is there.
#pragma once
#include "codec.h"
#include "wall.h"
// Leaves this server's own image in the store, before it takes any call. Returns 0, or 1 when that failed.
int images_keep_own(const char *elf);
// The image, from memory or from the store; 0 if it is not there or damaged. A bad answer is remembered until
// `images_look_again`, because one actor can have thousands of calls that need the same image.
struct image *images_get(u id);
void images_look_again(void);
// Says in the store that this program runs, for tools/programs.py: a file <number>.<namespace>.names with the names of
// its actors, one in each line, that gets a new time every minute until this server ends. `names` stays as it is.
// Returns 0, or 1 when that failed.
int images_note(const char *elf, const struct buf *names);
