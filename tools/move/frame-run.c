// Runs one step of a paused Blood function: from its start or from a frame, up to its next wait or its end. The same file
// is linked into a normal program (no wall) and, with GUEST, into a guest that a wall starts afresh for every step.
//
// in:  0 seed                      start
//      1 answer request frame      continue the frame, whose open request gets this answer
//      2 seed                      (GUEST) run to the end and ask through the wall's door: a memory row, for comparison
//      3                           the numbers of the layout and of the code, as text
//      4 seed                      run to the end at once, for comparison. The answer to request r is r + 1
// out: 0 result requests           it ended; how often it asked in this step
//      1 request frames bytes      it waits. `frames` is how many functions were saved, the outermost first
// All numbers have 8 bytes. Nothing here checks a frame: that is done before, by provider-frame.c.
#include "frame-table.h"
#include <stddef.h>
#include <stdint.h>
typedef uint64_t u;
void *memcpy(void *, const void *, size_t);
void *memset(void *, int, size_t);
extern u start_sum(u seed); // the generated code

// What the generated code expects of its runtime: 512 bytes for each thread. Three fields of them are used.
_Thread_local _Alignas(16) unsigned char __blood_rt_tls[512];
#define FIELD(at) (*(u *)(__blood_rt_tls + (at)))
#define FLAGS FIELD(0)   // bit 32: this thread can save and continue
#define STATE FIELD(288) // 0 runs, 1 continues, -2 saves
#define PLACE FIELD(336) // when it saves: the reservation below. When it continues: the next frame
enum { ROOM = 4096 };
static _Alignas(16) unsigned char room[ROOM];
static u low, frames;
static u request, answer, asks;
static int through_door, at_once;

// A saved function asks for the bytes of its frame, innermost function first. Frames grow downwards.
int64_t blood_rt_cont_scratch_reserve(int64_t place, int64_t bytes, int64_t align, int64_t position) {
    (void)place;
    u to = (low - (u)bytes) & ~((u)align - 1), gap = low - (u)bytes - to;
    if (to < (u)room || to > low || gap > 65535) __builtin_trap();
    memset((void *)to, 0, low - to); // bytes that no field covers must not carry anything
    *(uint16_t *)to = position, *(uint16_t *)(to + 2) = gap;
    low = to, frames++;
    return to;
}
#ifdef GUEST
u wall_door(const char *, u);
void wall_take(char *, u);
int blood_cdylib_last_trap(void) { return 0; }
#endif
u host_wait(u asked) {
    if (at_once) return asks++, asked + 1;
#ifdef GUEST
    if (through_door) {
        u a = 0;
        wall_door((char *)&asked, 8);
        wall_take((char *)&a, 8);
        return a;
    }
#endif
    if (STATE == 1) { // every frame must be used up when the innermost function arrives here
        if (PLACE != (u)room + ROOM) __builtin_trap();
        STATE = 0;
        return answer;
    }
    request = asked;
    STATE = -2, PLACE = (u)&low;
    return 0;
}
u cell_call(const char *in, u n, char *out, u cap) {
    u head[3] = {0}, r;
    if (n < 8 || cap < 24 + ROOM) return 0;
    memcpy(head, in, n < 24 ? n : 24);
    if (head[0] == 3) return memcpy(out, FRAME_LAYOUT FRAME_CODE, 128), 128;
    memset(__blood_rt_tls, 0, sizeof __blood_rt_tls);
    low = (u)room + ROOM, frames = 0;
    through_door = head[0] == 2, at_once = head[0] == 4, asks = 0;
    FLAGS = through_door || at_once ? 0 : (u)1 << 32;
    if (head[0] == 1) {
        if (n <= 24 || n - 24 > ROOM) return 0;
        answer = head[1];
        PLACE = low - (n - 24);
        memcpy((void *)PLACE, in + 24, n - 24);
        STATE = 1;
    }
    r = start_sum(head[0] == 1 ? 0 : head[1]);
    head[0] = STATE == (u)-2;
    if (!head[0]) return head[1] = r, head[2] = asks, memcpy(out, head, 24), 24;
    head[1] = request, head[2] = frames;
    n = (u)room + ROOM - low;
    memcpy(out, head, 24), memcpy(out + 24, (void *)low, n);
    return 24 + n;
}
