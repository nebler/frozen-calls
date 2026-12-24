// Whose saved calls these are: one actor in one namespace. A copied database belongs to somebody else.
#pragma once
#include "codec.h"
struct owner {
    char space[16], actor[16]; // the first half of the SHA-256 of each name
};
// Asks Rivet. Returns 0, or -1 if it cannot say. Then nothing of this actor may be continued or saved.
int owner_ask(rk_runtime *, u ctx, struct owner *);
