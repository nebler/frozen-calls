// A call that asks another actor: what the program asks for, how it is saved, sent and answered. Bytes only; calls.c does the rest.
//
// While a call asks, its row holds the request and the call's place behind it. Every attempt sends the bytes of that row, so a call that
// would compute another request the second time cannot. The form has a format number of its own, by which older servers leave the
// row alone.
#pragma once
#include <stdbool.h>
#include "codec.h"
#include "owner.h"
#define ASKED "ask:" // the numbers of requests between actors begin with this. Nobody can use one without a seal
struct request { // as door 28 has it; everything points into the bytes that were read
    rk_str whom, action, args; // whom: name, parts of the key, id, whether it may be created (post.h). args: one value in CBOR
    int64_t deadline_ms;       // -1: none
};
const char *request_read(rk_str bytes, struct request *); // 0, or what is wrong with it
struct asked { rk_str child, request; struct buf place; };
void asked_write(struct buf *out, rk_str child, rk_str request, const struct buf *place);
bool asked_is(const struct buf *row);                 // is this the row of a call that asks?
bool asked_read(const struct buf *row, struct asked *); // points into `row`. false: it is damaged
// The number of the request: from whose call it is, the call's number and its step. It says nothing about an attempt.
enum { CHILD = 4 + 64 };
void child_number(const struct owner *, const char *call, int64_t step, char out[CHILD + 1]);
void request_input(const struct request *, char out[65]); // the hash that the other side makes of the same input
void request_args(struct buf *out, const struct request *, rk_str child, const struct owner *); // what is sent, sealed
void thanks_args(struct buf *out, rk_str child, const struct owner *);
// The other side's reply. 0: not an outcome, ask again. Otherwise `out` is what the program gets; 1 an answer, 2 a failure.
int reply_read(const uint8_t *p, size_t n, struct buf *out);
void failure(struct buf *out, const char *group, const char *code, const char *message); // the same form
void to_text(struct buf *out, rk_str bytes);  // as a text without zeros, for decide.c
bool from_text(struct buf *out, const char *);
