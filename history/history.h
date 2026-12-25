// The history format of docs/contract.md, section 6, for a writer in C. One header, no other files.
// One line before and one after each act. Each goes to the file with one write(), so a stopped server loses no line it finished.
#ifndef HISTORY_H
#define HISTORY_H
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

typedef struct {
    int fd;               // opened with O_APPEND, or a pipe
    const char *run, *writer, *server;
    uint64_t seed, seq;
} History;

// NULL and HISTORY_NONE mean: this line does not have the field.
#define HISTORY_NONE (-1)
typedef struct {
    const char *event, *namespace_, *actor, *build, *call, *parent_call, *input_hash, *value_hash, *fault;
    const char *effect, *kind, *to; // outward requests and scheduled calls
    const char *receiver;           // only for the writer "receiver"
    int64_t life, step, attempt;
    int64_t due_ns, elapsed_ns;
    int64_t wall_ns;      // 0: read the clock now
} HistoryLine;
static HistoryLine history_line(const char *event) {
    return (HistoryLine){.event = event, .life = HISTORY_NONE, .step = HISTORY_NONE, .attempt = HISTORY_NONE,
                         .due_ns = HISTORY_NONE, .elapsed_ns = HISTORY_NONE};
}

static size_t history_text(char *out, size_t at, size_t max, const char *name, const char *value) {
    if (!value || at >= max) return at;
    at += (size_t)snprintf(out + at, max - at, ",\"%s\":\"", name);
    for (; *value; value++) {
        unsigned char c = (unsigned char)*value;
        if (at + 8 >= max) return max;
        if (c == '"' || c == '\\') { out[at++] = '\\'; out[at++] = (char)c; }
        else if (c < 0x20) at += (size_t)snprintf(out + at, max - at, "\\u%04x", c);
        else out[at++] = (char)c;
    }
    if (at + 1 >= max) return max;
    out[at++] = '"';
    return at;
}
static size_t history_number(char *out, size_t at, size_t max, const char *name, int64_t value) {
    if (value == HISTORY_NONE || at >= max) return at;
    return at + (size_t)snprintf(out + at, max - at, ",\"%s\":%lld", name, (long long)value);
}
// Returns 0 when the line is written, -1 when it is not. A run with a failed write must not count: stop it.
static int history_write(History *h, HistoryLine l) {
    char out[4096];
    size_t max = sizeof out - 2, at;
    struct timespec mono, wall;
    clock_gettime(CLOCK_MONOTONIC, &mono);
    clock_gettime(CLOCK_REALTIME, &wall);
    int64_t wall_ns = l.wall_ns ? l.wall_ns : (int64_t)wall.tv_sec * 1000000000 + wall.tv_nsec;
    at = (size_t)snprintf(out, max, "{\"seq\":%llu,\"seed\":%llu,\"mono_ns\":%lld,\"wall_ns\":%lld", (unsigned long long)h->seq + 1,
        (unsigned long long)h->seed, (long long)mono.tv_sec * 1000000000 + mono.tv_nsec, (long long)wall_ns);
    at = history_text(out, at, max, "run", h->run);
    at = history_text(out, at, max, "writer", h->writer);
    at = history_text(out, at, max, "server", h->server);
    at = history_text(out, at, max, "event", l.event);
    at = history_text(out, at, max, "namespace", l.namespace_);
    at = history_text(out, at, max, "actor", l.actor);
    at = history_text(out, at, max, "build", l.build);
    at = history_text(out, at, max, "call", l.call);
    at = history_text(out, at, max, "parent_call", l.parent_call);
    at = history_text(out, at, max, "input_hash", l.input_hash);
    at = history_text(out, at, max, "value_hash", l.value_hash);
    at = history_text(out, at, max, "fault", l.fault);
    at = history_text(out, at, max, "effect", l.effect);
    at = history_text(out, at, max, "kind", l.kind);
    at = history_text(out, at, max, "to", l.to);
    at = history_text(out, at, max, "receiver", l.receiver);
    at = history_number(out, at, max, "life", l.life);
    at = history_number(out, at, max, "step", l.step);
    at = history_number(out, at, max, "attempt", l.attempt);
    at = history_number(out, at, max, "due_ns", l.due_ns);
    at = history_number(out, at, max, "elapsed_ns", l.elapsed_ns);
    if (at >= max) return -1;
    out[at++] = '}';
    out[at++] = '\n';
    if (write(h->fd, out, at) != (ssize_t)at) return -1;
    h->seq++;
    return 0;
}
#endif
