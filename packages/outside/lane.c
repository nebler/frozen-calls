// The one thread that runs the computers. A caller's thread waits here only while its computer runs or waits its turn.
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "wall.h"
struct job {
    struct comp c;
    const char *in;
    size_t n;
    int ready;
    pthread_cond_t cv;
    struct job *next;
};
static pthread_mutex_t m = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t work = PTHREAD_COND_INITIALIZER, booted = PTHREAD_COND_INITIALIZER;
static struct job *head, *tail;
static int up;
static u calls, crashes, turns;
static u limit = 1000000000; // a call may compute for one second in total
static void put(struct job *j) {
    j->next = 0;
    if (tail)
        tail->next = j;
    else
        head = j;
    tail = j;
}
static void *lane(void *p) {
    wall_boot(p);
    pthread_mutex_lock(&m);
    up = 1;
    pthread_cond_broadcast(&booted);
    for (;;) {
        while (!head)
            pthread_cond_wait(&work, &m);
        struct job *j = head;
        head = j->next;
        if (!head)
            tail = 0;
        pthread_mutex_unlock(&m);
        wall_step(&j->c, j->in, j->n);
        if (j->c.state == W_PREEMPTED && j->c.cpu > limit) {
            wall_drop(&j->c);
            j->c.state = W_CRASHED;
            j->c.why = -1;
        }
        pthread_mutex_lock(&m);
        turns++;
        if (j->c.state == W_PREEMPTED)
            put(j);
        else {
            if (j->c.state == W_CRASHED)
                crashes++;
            j->ready = 1;
            pthread_cond_signal(&j->cv);
        }
    }
    return 0;
}
static void turn(struct job *j, const char *in, size_t n) {
    pthread_mutex_lock(&m);
    j->in = in;
    j->n = n;
    j->ready = 0;
    put(j);
    pthread_cond_signal(&work);
    while (!j->ready)
        pthread_cond_wait(&j->cv, &m);
    pthread_mutex_unlock(&m);
}
void wall_lane_open(const char *path) {
    pthread_mutex_lock(&m);
    if (!up) {
        pthread_t t;
        pthread_create(&t, 0, lane, strdup(path));
        while (!up)
            pthread_cond_wait(&booted, &m);
        fprintf(stderr, "wall: %llu KB code, %llu KB private memory, started in %.0f us\n", wall_code_bytes() / 1024,
                wall_private_bytes() / 1024, wall_boot_ns / 1e3);
    }
    pthread_mutex_unlock(&m);
}
u wall_lane_start(const char *in, size_t n) {
    struct job *j = calloc(1, sizeof *j);
    pthread_cond_init(&j->cv, 0);
    turn(j, in, n);
    return (u)j;
}
void wall_lane_answer(u h, const char *in, size_t n) {
    turn((void *)h, in, n);
}
int wall_lane_state(u h) {
    return ((struct job *)h)->c.state;
}
int wall_lane_why(u h) {
    return ((struct job *)h)->c.why;
}
u wall_lane_len(u h) {
    return ((struct job *)h)->c.len;
}
void wall_lane_take(u h, char *out, size_t n) {
    struct comp *c = &((struct job *)h)->c;
    memcpy(out, c->box, n < c->len ? n : c->len);
}
void wall_lane_end(u h) {
    struct job *j = (void *)h;
    wall_drop(&j->c);
    pthread_cond_destroy(&j->cv);
    free(j);
}
