// Outbound HTTP requests from inside a frozen call (door 29, FROZEN_HTTP=1).
// Every request is assigned a deterministic Idempotency-Key derived from the call identity
// and its effect counter, and for durable calls is persisted in _frozen (stage 2) before
// being sent, so retries after a crash present the exact same Idempotency-Key.
#pragma once
#include "call.h"
enum { HTTP_OP = 29, HTTP_KEY_LEN = 69 }; // "http:" + 64 lowercase hex digits
// Callback invoked from http_run() when an outbound HTTP request completes or fails.
// `hdrs` is already encoded in wire format: u64 nheaders followed by (text name, text value) pairs.
typedef void (*http_done_fn)(struct call *k, int ok, long status, const char *body, size_t body_n, const char *hdrs,
                             size_t hdrs_n, const char *err);
// Initializes libcurl (via dlopen) for outbound HTTP. Returns 0 on success, or why it cannot start.
const char *http_ready(void);
// Validates a door-29 request in `req`, enforces FROZEN_HTTP_ALLOW, derives the deterministic
// Idempotency-Key, and writes the canonical outbound request into `k->pend` (with op = HTTP_OP).
// Returns 0 on success, or an error message (and sets `*code_out` to the error code).
const char *http_make(struct call *k, rk_str req, const char **code_out);
// Starts the asynchronous HTTP request stored in `k->pend`. Sets `k->http = 1`.
void http_send(struct call *k, http_done_fn done);
// Cancels and frees any in-flight HTTP request belonging to `k`.
void http_drop(struct call *k);
// Advances in-flight HTTP requests and delivers completions.
// `idle` is 1 when the event loop has no Rivet completions and no ready calls to run.
void http_run(int idle);
// How many milliseconds the main loop may wait before calling http_run() again (~0ull if idle).
u http_wait(void);
