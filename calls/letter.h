// Messages that only a server may send to an actor, and their replies: sealed as docs/seal.md describes under "In a message".
// An action with such a message has two arguments, the body and an envelope. Both sides keep a `struct letter`: it ties the reply to
// the request. A message is sealed each time it is sent, and a seal is never saved.
//
// Who the receiver is: the ID of an actor for a message sent to an ID, or else its name and key, because the sender knows no more. A
// receiver accepts both.
#pragma once
#include <stdbool.h>
#include "codec.h"
#include "owner.h"
#include "post.h"
struct letter { uint8_t from[16], random[16], to[16]; };
void letter_keys(void);  // reads FROZEN_KEY and takes it out of the environment. Ends the server if it is wrong
bool letter_ready(void); // is there a key
void letter_own(rk_str name, rk_str key_json, uint8_t out[16]); // an actor by its name and key, as Rivet tells them to itself
void letter_to(enum post_to, rk_str whom, uint8_t out[16]);     // the same of whom a message goes to, as in post.h
void letter_write(struct buf *args, struct letter *, const struct owner *me, const char *action, const struct buf *body); // letter: `to` is given
void letter_send(const struct owner *me, enum post_to, rk_str whom, const char *action, struct buf *body, u after_ms, void (*then)(void *, int, const uint8_t *, size_t), void *, struct letter *); // frees the body. letter: 0 if nobody looks at the reply
enum { NO_LETTER, GOOD_LETTER, BAD_LETTER };
int letter_read(rk_str args, rk_str action, const struct owner *me, const uint8_t named[16], struct letter *, rk_str *body); // named: by letter_own
void letter_answer(struct buf *reply, const struct letter *, const struct owner *me, const struct buf *body);
bool letter_answered(rk_str reply, const struct letter *, const struct owner *me, rk_str *body); // false: this is no reply to it
