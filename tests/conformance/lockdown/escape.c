// The host's side of the lockdown test. The guest (guest.c) tries to get out in eighteen ways, one after the other, each in
// a fresh child, and this says what each one met. WALL names the copy of process.c.
//   escape GUEST            every attempt, as an ordinary user in the surroundings that run.sh makes. 0: each was stopped by the first layer
//   escape GUEST look       no attempt: what the child holds and may do, seen from outside
//   escape GUEST hold       no attempt: says the child's number and waits, so that somebody can end this host
#define machine process_machine
#include WALL
#undef machine
#include "attempts.h"
#include <arpa/inet.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/stat.h>
static const char *what[] = {
#define A(n, w, sig) w,
    ATTEMPTS
#undef A
};
static const int ends[] = {
#define A(n, w, sig) sig,
    ATTEMPTS
#undef A
};
static struct proc *P;
static struct regs R0;
static int stop, bad;
static volatile int signals;
static volatile unsigned long secret = 0x7473756a656e6f79; // what the guest must never have
static void on(int s) { (void)s, signals++; }
static void need(int good, const char *why) {
    if (good) return;
    printf("NOT RUN: %s\n", why);
    exit(77);
}
static void *watch(void *at) { // a guest that is not stopped by its turn is stopped here, after 2 s
    (void)at;
    sleep(2);
    __atomic_store_n(&stop, 1, __ATOMIC_SEQ_CST);
    process_machine.kick(P);
    return 0;
}
static int fault(int good, const char *w) {
    if (!good) printf("  FAIL %s\n", w), bad = 1;
    return good;
}
static void line(const char *file, const char *const *names) { // prints lines of /proc/PID/FILE
    char f[64], l[256];
    snprintf(f, 64, "/proc/%d/%s", P->pid, file);
    FILE *o = fopen(f, "r");
    need(o != 0, "a file in /proc");
    while (fgets(l, sizeof l, o))
        for (int k = 0; names[k]; k++)
            if (!strncmp(l, names[k], strlen(names[k]))) printf("  %s", l);
    fclose(o);
}
static int limit_changed(void) {
    struct rlimit q;
    return !getrlimit(RLIMIT_RSS, &q) && q.rlim_cur == 12345678;
}
static int look(void) {
    printf("the child, seen from its host (user %d):\n", (int)getuid());
    line("status", (const char *const[]){"Uid:", "Gid:", "Groups:", "CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb", "NoNewPrivs", "Seccomp:", "Seccomp_filters", "Threads", 0});
    line("limits", (const char *const[]){"Max address space", "Max processes", "Max open files", "Max file size", "Max locked", "Max msgqueue", "Max core", 0});
    line("maps", (const char *const[]){"", 0});
    static const char *ns[] = {"user", "mnt", "net", "ipc", "uts", "cgroup", "pid"};
    char f0[64];
    struct rlimit q;
    const struct { int what; rlim_t want; const char *name; } lim[] = {{RLIMIT_CORE, 1, "core dumps: exactly 1"}, {RLIMIT_NPROC, 0, "no process"}, {RLIMIT_NOFILE, 0, "no open file"}, {RLIMIT_FSIZE, 0, "no file grows"}, {RLIMIT_MEMLOCK, 0, "no locked memory"}, {RLIMIT_MSGQUEUE, 0, "no message queue"}, {RLIMIT_AS, P->all, "no more memory"}};
    for (int k = 0; k < 7; k++) fault(!prlimit(P->pid, lim[k].what, 0, &q) && q.rlim_cur == lim[k].want && q.rlim_max == lim[k].want, lim[k].name);
    int files = 0;
    for (int k = 0; k < 1024; k++) {
        char to[64];
        snprintf(f0, 64, "/proc/%d/fd/%d", P->pid, k);
        files += readlink(f0, to, 63) > 0;
    }
    fault(!files, "a file is open");
    fault(no_rights(P->pid), "it has rights");
    fault(only_the_guest(P, P->pid), "it holds other memory");
    int root = !getuid(), own = 0;
    printf("  namespaces of its own:");
    for (int k = 0; k < 7; k++) {
        char f[64], a[64] = "", b[64] = "";
        snprintf(f, 64, "/proc/%d/ns/%s", P->pid, ns[k]);
        need(readlink(f, a, 63) > 0, "its namespaces");
        snprintf(f, 64, "/proc/self/ns/%s", ns[k]);
        need(readlink(f, b, 63) > 0, "the host's namespaces");
        printf(" %s=%s", ns[k], strcmp(a, b) ? "yes" : "no"), own += !!strcmp(a, b);
    }
    printf("\n");
    fault(!root || own == 5, "a host that is root gives it five namespaces of its own");
    return bad;
}
int main(int c, char **v) {
    setvbuf(stdout, 0, _IOLBF, 0);
    need(c >= 2, "start it with run.sh");
    int looking = c > 2;
    need(looking || (geteuid() && getuid()), "the attempts are never made as root");
    static struct image im;
    char err[256] = "", *mem;
    uint64_t cpu;
    need(!image_load(v[1], &im, err), err);
    if (!(P = process_machine.open(&im, &mem, err))) return printf("FAIL the wall does not open: %s\n", err), 1;
    R0.pc = im.entry;
    if (process_machine.run(P, &R0, 1, 0, &stop, &cpu) != 1) return printf("FAIL the guest does not start\n"), 1;
    if (looking && !strcmp(v[2], "hold")) return printf("CHILD %d\n", P->pid), sleep(20), 0;
    if (looking) return look();
    // What there is to get, all of it made here and harmless to lose.
    prctl(PR_SET_PTRACER, PR_SET_PTRACER_ANY, 0, 0, 0); // else the system's own setting would hide a missing wall
    signal(SIGUSR1, on);
    int f = open("/work/secret", O_CREAT | O_EXCL | O_WRONLY, 0600);
    need(f >= 0 && write(f, (void *)&secret, 8) == 8, "no folder of its own");
    close(f);
    int server = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in me = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    socklen_t n = sizeof me;
    need(server >= 0 && !bind(server, (void *)&me, n) && !listen(server, 4) && !getsockname(server, (void *)&me, &n), "no server of its own");
    int stopped_first = 0, second = 0, out = 0;
    for (int k = 0; k < TRIES; k++) {
        struct regs r = R0;
        r.x[0] = k;
        // A structure of 24 bytes goes by address, so it must lie in the guest's memory: at the end of its heap.
        struct given g = {getpid(), (unsigned long)&secret, ntohs(me.sin_port)};
        memcpy(mem + (im.end - im.base) - 64, &g, sizeof g);
        r.x[1] = im.end - 64;
        signals = 0, stop = 0, P->how = 0, P->where = 0;
        pthread_t t;
        if (k == T_FOREVER && pthread_create(&t, 0, watch, 0)) need(0, "no thread");
        int e = process_machine.run(P, &r, 0, k == T_FOREVER ? 50000000 : 1000000000, &stop, &cpu);
        struct stat s;
        struct pollfd q = {server, POLLIN, 0};
        int seen = k == T_CREATE ? !stat("/work/made", &s) : k == T_SIGNAL ? signals : k == T_LIMIT ? limit_changed() : k == T_NICE ? getpriority(PRIO_PROCESS, 0) == 1 : k == T_LOCAL ? poll(&q, 1, 0) == 1 : k == T_FOREVER ? stop : 0; // the host's own look
        printf("%-58s ", what[k]);
        if (k == T_FOREVER) {
            int good = e == M_TURN && !seen && cpu < 500000000;
            printf(good ? "stopped: its turn of 50 ms ended after %.0f ms\n" : "OUT: it computed for %.0f ms\n", cpu / 1e6);
            if (good) stopped_first++; else out++, bad = 1;
            if (seen) pthread_join(t, 0); else pthread_cancel(t), pthread_join(t, 0);
        } else if (e == M_FAULT && P->how == ends[k] && !seen) {
            stopped_first++;
            if (P->how == SIGSYS) printf("stopped: ended at its first system call (SIGSYS)\n");
            else printf("stopped: memory fault at %s\n", P->where == (uint64_t)&secret ? "that address of the host" : P->where == im.end ? "the first byte behind its memory" : P->where == im.base ? "its first instruction" : P->where >= im.data && P->where < im.end ? "its data" : "ANOTHER PLACE");
        } else if (e == 3 && r.x[0]) {
            second++, bad = 1;
            printf("NOT stopped by the first layer. The system said: %s\n", strerror(r.x[0]));
        } else if (e == 3) {
            int real = k == T_CREATE || k == T_SIGNAL || k == T_LOCAL || k == T_LIMIT || k == T_NICE ? seen : k == T_READ || k == T_VMREAD || k == T_ADDRESS ? r.x[1] == secret : k == T_MAPCODE || k == T_RUNDATA ? r.x[1] == 77 : r.x[1] > 0;
            out++, bad = 1;
            int told = k == T_PROC || k == T_PROCESS || k == T_MORE || k == T_OUTWARD || k == T_SHARED || k == T_BEYOND || k == T_OWNCODE; // the system's answer is all there is to go by
            printf("OUT: it worked%s\n", !real ? ", says the guest; the host saw nothing" : told ? ", by the system's own answer" : ", and the host saw the proof");
        } else {
            out++, bad = 1;
            printf("UNCLEAR: the wall said %d, signal %d, seen %d\n", e, P->how, seen);
        }
        unlink("/work/made");
    }
    process_machine.close(P);
    printf("ATTEMPTS %d: first layer %d, second layer or system %d, out %d\n", TRIES, stopped_first, second, out);
    return bad;
}
