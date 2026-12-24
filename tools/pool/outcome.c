// What a call ended with, taken from the server's own record of it when it asks Rivet to remove the saved call. A call that
// went on elsewhere has nobody to answer, so its outcome never reaches Rivet's interface. Apart, because journal.c has
// other things by the same names.
#include "call.h"
rk_bytes server_outcome(uint64_t k) {
    const struct call *c = (const void *)k;
    return (rk_bytes){(const uint8_t *)c->pend.p, c->pend.n};
}
