// The little of CBOR that the table of calls and the watcher need.
#pragma once
#include "codec.h"
void cbor_text(struct buf *b, const char *p, size_t n);
void cbor_count(struct buf *b, u n);
int64_t cbor_number(const uint8_t *p, size_t n);
size_t cbor_skip(const uint8_t *p, size_t n, int deep);
int cbor_text_at(const uint8_t *p, size_t n, rk_str *out);
int cbor_field(const uint8_t *p, size_t n, const char *name, rk_str *value); // in a map: the bytes of the value called `name`
int cbor_is(rk_str s, const char *t);
