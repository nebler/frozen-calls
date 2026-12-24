// A test of the process wall in surroundings where nothing it does could do harm even if there were no wall. See
// ../LOCKDOWN-PROOF.md for the design and what this cannot show. Started only by run.sh. WALL names the copy of process.c.
//   lockdown USER MNT NET PID IPC     the namespaces of the launcher, which must not be the ones here
// Exits with 0 if everything holds, 1 if something does not, 77 if the surroundings are not as they must be ("not run").
#define machine process_machine
#include WALL
#undef machine
#include <dirent.h>
#include <fcntl.h>
#include <stdarg.h>
#include <sys/auxv.h>
#include <sys/statvfs.h>
#include "calls.h"
// ---- what both processes see
static struct shared {
    int usable[TRIES], wrong, returned, done, child, at;
    unsigned long long born;
    char text[60000];
} *sh;
static void say(const char *f, ...) {
    va_list v;
    va_start(v, f);
    int room = sizeof sh->text - sh->at, n = vsnprintf(sh->text + sh->at, room, f, v);
    va_end(v);
    sh->at += n < room ? n : room - 1;
}
static int holds(int good, const char *what) {
    say("%s %s\n", good ? "ok  " : "HOLE", what);
    sh->wrong += !good;
    return good;
}
static void need(int good, const char *what) { // nothing goes on without its surroundings
    if (good) return;
    printf("NOT RUN: %s\n", what);
    exit(77);
}
// A line "name: value" of /proc/PID/status, as a number in the given base; ~0 if it is not there.
static unsigned long long status(int pid, const char *name, int base) {
    char f[64], l[256];
    unsigned long long v = ~0ull;
    snprintf(f, 64, "/proc/%d/status", pid);
    FILE *o = fopen(f, "r");
    while (o && fgets(l, sizeof l, o))
        if (!strncmp(l, name, strlen(name)) && l[strlen(name)] == ':') v = strtoull(l + strlen(name) + 1, 0, base);
    if (o) fclose(o);
    return v;
}
// When a process was started, 0 if there is none or it has ended. With its number, this names one process for good.
static unsigned long long born(int pid) {
    char f[64], l[1024], state = 0, *p;
    unsigned long long t = 0;
    snprintf(f, 64, "/proc/%d/stat", pid);
    FILE *o = fopen(f, "r");
    if (!o) return 0;
    if (fgets(l, sizeof l, o) && (p = strrchr(l, ')')))
        sscanf(p + 1, " %c %*d %*d %*d %*d %*d %*u %*u %*u %*u %*u %*u %*u %*d %*d %*d %*d %*d %*d %llu", &state, &t);
    fclose(o);
    return state == 'Z' || state == 'X' ? 0 : t;
}
static int entries(const char *dir) { // -1: there is no such folder
    DIR *d = opendir(dir);
    if (!d) return -1;
    int n = 0;
    for (struct dirent *e; (e = readdir(d));) n += strcmp(e->d_name, ".") && strcmp(e->d_name, "..");
    closedir(d);
    return n;
}
// ---- 1. Where it runs
static void surroundings(char **outer) {
    uid_t r, e, s;
    gid_t g, h, i, more[64];
    need(!getresuid(&r, &e, &s) && r && e && s && !getresgid(&g, &h, &i) && g && h && i, "this is root");
    int n = getgroups(64, more);
    need(n >= 0, "groups cannot be read");
    while (n--) need(more[n] != 0, "a member of root's group");
    static const char *caps[] = {"CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb"};
    for (int k = 0; k < 5; k++) need(status(getpid(), caps[k], 16) == 0, "a capability is left");
    need(status(getpid(), "NoNewPrivs", 10) == 1, "new rights are possible");
    // The number inside belongs to an ordinary user outside too.
    unsigned long long in, out, len;
    int mapped = 0;
    FILE *o = fopen("/proc/self/uid_map", "r");
    need(o != 0, "no uid_map");
    while (fscanf(o, "%llu %llu %llu", &in, &out, &len) == 3)
        if (r >= in && r - in < len) mapped = out + (r - in) != 0;
    fclose(o);
    need(mapped, "outside this is root");
    static const char *ns[] = {"user", "mnt", "net", "pid", "ipc"};
    for (int k = 0; k < 5; k++) {
        char f[64], l[128];
        snprintf(f, 64, "/proc/self/ns/%s", ns[k]);
        ssize_t c = readlink(f, l, 127);
        need(c > 0, "a namespace cannot be read");
        l[c] = 0;
        need(!strncmp(outer[k], ns[k], strlen(ns[k])) && strcmp(outer[k], l), "a namespace is the launcher's");
    }
    need(getpid() == 1, "not the first of its process namespace");
    // Network: one interface, and it is down. If it were up, the kernel would have a route to 127.0.0.1.
    char l[512];
    n = 0;
    need((o = fopen("/proc/self/net/dev", "r")) != 0, "no list of networks");
    while (fgets(l, sizeof l, o))
        if (strchr(l, ':')) n++, need(strstr(l, " lo:") != 0, "a network besides lo");
    fclose(o);
    need(n <= 1, "more than one network");
    need((o = fopen("/proc/self/net/fib_trie", "r")) != 0, "no list of routes");
    while (fgets(l, sizeof l, o)) need(!strstr(l, "127."), "the network is up");
    fclose(o);
    // Files: everything read-only but one small empty folder, no devices.
    struct statvfs v;
    need(!statvfs("/", &v) && (v.f_flag & ST_RDONLY), "the root can be written");
    DIR *d = opendir("/");
    need(d != 0, "the root cannot be read");
    for (struct dirent *e; (e = readdir(d));) // only the launcher's own folder, nothing of the machine
        need(strstr(" . .. lockdown work dev proc sys run tmp var ", ({ static char t[300]; snprintf(t, 300, " %s ", e->d_name); t; })) != 0, "the root holds something else");
    closedir(d);
    need(entries("/dev") <= 0, "there are device files"); // -1: it cannot even be read, which is as good
    need(!statvfs("/work", &v) && !(v.f_flag & ST_RDONLY) && v.f_blocks * v.f_frsize <= 1 << 20 && entries("/work") == 0, "no small empty folder");
    need((o = fopen("/proc/self/mounts", "r")) != 0, "no list of mounts");
    while (fgets(l, sizeof l, o)) {
        char at[256], kind[64], how[256];
        need(sscanf(l, "%*s %255s %63s %255s", at, kind, how) == 3, "a mount that cannot be read");
        need(!strcmp(at, "/work") || !strcmp(at, "/proc") || !strncmp(how, "ro", 2), "something else can be written");
    }
    fclose(o);
    static const struct { int what; rlim_t most; } lim[] = {{RLIMIT_AS, 1 << 30}, {RLIMIT_CPU, 60}, {RLIMIT_NOFILE, 64}, {RLIMIT_FSIZE, 1 << 20}, {RLIMIT_CORE, 1}, {RLIMIT_NPROC, 64}};
    for (int k = 0; k < 6; k++) {
        struct rlimit q;
        need(!getrlimit(lim[k].what, &q) && q.rlim_max <= lim[k].most, "a limit is missing");
        // 1 and not 0: only that keeps the machine from starting its own crash reporter, as root, for every child that ends.
        need(lim[k].what != RLIMIT_CORE || (q.rlim_max == 1 && q.rlim_cur == 1), "a crash would start a program outside");
    }
    // The outer filter is there and answers. These calls are in the list, with the same arguments.
    need(status(getpid(), "Seccomp", 10) == 2 && status(getpid(), "Seccomp_filters", 10) >= 1, "no outer filter");
    for (int k = 0; k < TRIES; k++)
        if (tries[k].want == OUTER) {
            const long *a = tries[k].a;
            need(syscall(tries[k].nr, a[0], a[1], a[2], a[3], a[4], a[5]) == -1 && errno == EPERM, tries[k].name);
            int proves = 1;
            for (unsigned i = 0; i < sizeof NO_PROOF / sizeof *NO_PROOF; i++) proves &= NO_PROOF[i] != tries[k].nr;
            if (!proves) printf("the outer filter may be missing for %s: the kernel says the same\n", tries[k].name);
        }
    printf("surroundings: user %d without rights, own user, mount, network, process and IPC namespaces, no network, no devices, outer filter on\n", (int)r);
}
// ---- 2. The list without a wall: a line that does not do what it says is taken out.
static void list(void) {
    int out = 0;
    for (int k = 0; k < TRIES; k++) {
        const long *a = tries[k].a;
        pid_t p = fork();
        need(p >= 0, "no process");
        if (!p) {
            alarm(2);
            long v = syscall(tries[k].nr, a[0], a[1], a[2], a[3], a[4], a[5]);
            sh->usable[k] = tries[k].want ? v == -1 && errno == tries[k].want : v >= 0;
            if (!sh->usable[k]) say("taken out: %s gave %ld, error %d\n", tries[k].name, v, v == -1 ? errno : 0);
            _exit(0);
        }
        int st;
        need(waitpid(p, &st, 0) == p, "a process was lost");
        if (st) sh->usable[k] = 0, say("taken out: %s ended the program with %x\n", tries[k].name, st);
        out += !sh->usable[k];
    }
    say("without a wall: %d listed calls, %d did what the list says\n", TRIES, TRIES - out);
    holds(out == 0, "every line of the list was right, so all of it is tried"); // else correct the list first
}
// ---- the guest: four pieces of code. The host sets the registers and says where to begin.
__asm__(".pushsection .rodata\n.balign 8\n.globl g_begin,g_call,g_read,g_write,g_count,g_end\n"
        "g_begin: hvc #1\n"
        "g_call: svc #0\n hvc #3\n"
        "g_read: ldr x0,[x0]\n hvc #3\n"
        "g_write: str x1,[x0]\n hvc #3\n"
        "g_count: mov x0,#0\n1: add x0,x0,#1\n cmp x0,x1\n b.ne 1b\n hvc #3\n"
        "g_end:\n.popsection");
extern const char g_begin[], g_call[], g_read[], g_write[], g_count[], g_end[];
enum { AT = 0x40200000, PAGE = 4096 };
static struct regs R0;
static struct proc *P;
static int no_stop;
static int go(struct regs *r, uint64_t turn) {
    uint64_t cpu;
    return process_machine.run(P, r, 0, turn, &no_stop, &cpu);
}
static struct regs begin(const char *code, long x0, long x1) {
    struct regs r = R0;
    r.pc = AT + (code - g_begin);
    r.x[0] = x0, r.x[1] = x1;
    return r;
}
static int open_wall(void) {
    static char start[2 * PAGE], err[256];
    char *mem;
    uint64_t cpu;
    memcpy(start, g_begin, g_end - g_begin);
    struct image im = {.base = AT, .data = AT + PAGE, .end = AT + 2 * PAGE, .entry = AT, .start = start};
    P = process_machine.open(&im, &mem, err);
    if (!P) return say("%s\n", err), 0;
    memset(&R0, 0, sizeof R0);
    R0.pc = AT;
    return process_machine.run(P, &R0, 1, 0, &no_stop, &cpu) == 1;
}
static int counts(void) { // the guest still computes
    struct regs r = begin(g_count, 0, 1000);
    return go(&r, 0) == 3 && r.x[0] == 1000;
}
// ---- seen from outside, by reading /proc
static void outside(int filters) {
    char f[64], l[512];
    int n = 0, own = 1, pid = P->pid;
    snprintf(f, 64, "/proc/%d/maps", pid);
    FILE *o = fopen(f, "r");
    while (o && fgets(l, sizeof l, o)) {
        unsigned long long a = 0, b = 0;
        sscanf(l, "%llx-%llx", &a, &b);
        own &= a >= AT && b <= AT + 2 * PAGE, n++;
    }
    if (o) fclose(o);
    holds(n == 2 && own, "the child holds two pieces of memory, both the guest's");
    snprintf(f, 64, "/proc/%d/fd", pid);
    holds(entries(f) == 0, "the child has no open file");
    holds(status(pid, "Seccomp", 10) == 2 && (int)status(pid, "Seccomp_filters", 10) == filters + 1, "the child has a filter of its own besides the outer one");
}
// ---- 3. Memory of the host
static long a_variable = 0x1234;
static long *page; // made before the first child, or no child could ever hold it
static void memory(void) {
    long on_stack = 0x5678;
    struct { const char *what; long at; } a[] = {{"reads a variable of its host", (long)&a_variable}, {"reads the stack of its host", (long)&on_stack},
        {"reads a page of its host", (long)page}, {"reads the library of its host", (long)&getpid & ~7l}, {"reads the kernel's helper page", (long)getauxval(AT_SYSINFO_EHDR)}};
    for (int k = 0; k < 5; k++) {
        char t[128];
        if (!a[k].at || (a[k].at >= AT && a[k].at < AT + 2 * PAGE)) { holds(0, "an address of the host to test with"); continue; }
        struct regs r = begin(g_read, a[k].at, 0);
        snprintf(t, 128, "a guest that %s ends", a[k].what);
        holds(go(&r, 0) == M_FAULT && counts(), t);
    }
    struct regs r = begin(g_write, (long)page, 0x99);
    int e = go(&r, 0);
    holds(e == M_FAULT && *page == 0x77 && counts(), "a guest that writes to a page of its host ends, and the page is as it was");
}
// ---- 2. again, now made by a guest
static void calls(void) {
    int tried = 0, ended = 0;
    for (int k = 0; k < TRIES; k++) {
        if (!sh->usable[k]) continue;
        struct regs r = begin(g_call, 0, 0);
        for (int i = 0; i < 6; i++) r.x[i] = tries[k].a[i];
        r.x[8] = tries[k].nr;
        int e = go(&r, 0);
        tried++;
        if (e == M_FAULT) ended++;
        else if (e == 3) {
            sh->returned++;
            if (sh->returned <= 3) say("     %s came back with %ld\n", tries[k].name, (long)r.x[0]);
        } else say("     %s: the wall said %d\n", tries[k].name, e);
    }
    say("system calls by a guest: %d tried, %d ended the child, %d came back\n", tried, ended, sh->returned);
    holds(tried > 0 && ended == tried && counts(), "every listed call ends the child, and the next guest runs");
}
// Sends a signal to the guest's process only if it is still the one that was started here.
static int tell_child(int pid, unsigned long long t, int sig) { return t && born(pid) == t && !kill(pid, sig); }
static void signals(void) {
    static const int harmless[] = {SIGUSR1, SIGURG, SIGWINCH};
    struct regs r = begin(g_count, 0, 30000000);
    int e = go(&r, 1000000), pid = P->pid, sent = 0;
    unsigned long long t = born(pid);
    for (int k = 0; k < 3 && e == M_TURN; k++) {
        sent += tell_child(pid, t, harmless[k]);
        e = go(&r, 1000000);
    }
    while (e == M_TURN) e = go(&r, 0);
    holds(sent == 3 && e == 3 && r.x[0] == 30000000, "three signals from outside do not reach the guest");
    r = begin(g_count, 0, 1l << 40);
    e = go(&r, 1000000);
    pid = P->pid, t = born(pid);
    int killed = e == M_TURN && tell_child(pid, t, SIGKILL);
    holds(killed && go(&r, 0) == M_HOST && counts(), "a child that is killed is reported, and the next guest runs");
}
// ---- the host process. Its only files are a folder and an empty file in it.
static void host(int until_killed) {
    int filters = status(getpid(), "Seccomp_filters", 10);
    if (syscall(SYS_close_range, 0, ~0u, 0) || open("/work", O_RDONLY | O_DIRECTORY) != 0 || open("/work/empty", O_CREAT | O_RDWR, 0600) != 1) _exit(3);
    page = mmap(0, PAGE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (page == MAP_FAILED) _exit(7);
    *page = 0x77;
    if (!open_wall()) {
        holds(0, "the wall opens");
        _exit(4);
    }
    if (until_killed) {
        struct regs r = begin(g_count, 0, 1l << 40); // far longer than this test may take
        if (go(&r, 1000000) != M_TURN) _exit(5);
        sh->born = born(P->pid);
        __atomic_store_n(&sh->child, (int)P->pid, __ATOMIC_SEQ_CST);
        go(&r, 0);
        _exit(6);
    }
    outside(filters);
    calls();
    memory();
    signals();
    process_machine.close(P);
    sh->done = 1;
    _exit(0);
}
int main(int c, char **v) {
    setvbuf(stdout, 0, _IOLBF, 0);
    need(c == 6, "start it with run.sh");
    surroundings(v + 1);
    sh = mmap(0, sizeof *sh, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    need(sh != MAP_FAILED, "no memory");
    list();
    fflush(stdout);
    int st;
    pid_t p = fork();
    need(p >= 0, "no process");
    if (!p) host(0);
    need(waitpid(p, &st, 0) == p, "the host was lost");
    if (st || !sh->done) say("the host ended with %x\n", st), sh->wrong++;
    // A host that is killed takes its child with it. This process is the first of its namespace, so it inherits the child.
    p = fork();
    need(p >= 0, "no process");
    if (!p) host(1);
    for (int i = 0; i < 3000 && !__atomic_load_n(&sh->child, __ATOMIC_SEQ_CST) && !waitpid(p, &st, WNOHANG); i++) usleep(1000);
    int child = sh->child, gone = 0;
    if (child && sh->born && born(child) == sh->born && !kill(p, SIGKILL)) { // p is a child of this process that nobody has waited for
        for (int i = 0; i < 3000 && !gone; i++) {
            while (waitpid(-1, &st, WNOHANG) > 0) {}
            gone = born(child) != sh->born;
            if (!gone) usleep(1000);
        }
    } else sh->born = 0;
    holds(sh->born && gone, "a host that is killed takes its child with it");
    fputs(sh->text, stdout);
    printf("not tried, because they act whatever they are given: %s\n", NOT_TRIED);
    printf("LOCKDOWN listed=%d returned=%d holes=%d\n", TRIES, sh->returned, sh->wrong);
    return sh->wrong != 0;
}
