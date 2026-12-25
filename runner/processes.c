#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "processes.h"
#include "settings.h"
static volatile sig_atomic_t stop;
static pid_t parent; // in a server that was started here
static void on_stop(int s) {
    stop++;
}
struct server {
    pid_t pid; // 0: not running
    time_t since, again;
    int quick; // how often in a row it died soon after its start
};
static time_t seconds(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec;
}
static void start(struct server *s, char **argv) {
    s->since = seconds();
    s->pid = fork();
    if (s->pid < 0) {
        perror("fork");
        s->pid = 0;
        s->again = s->since + 5;
    }
    if (!s->pid && getpid() != parent) {
        char who[20];
        snprintf(who, sizeof who, "%d", parent);
        setenv("FROZEN_PARENT", who, 1); // a server with this never starts others
        signal(SIGINT, SIG_DFL);
        signal(SIGTERM, SIG_DFL);
        execvp(argv[0], argv);
        perror(argv[0]);
        _exit(127);
    }
}
int processes_alone(void) {
    return parent && getppid() != parent;
}
void processes_run(char **argv) {
    const char *p = getenv("FROZEN_PARENT");
    if (p) {
        parent = atoi(p);
        return;
    }
    int n = (int)set.processes;
    if (n == 1)
        return;
    parent = getpid();
    static struct server all[MOST_PROCESSES];
    struct sigaction a = {.sa_handler = on_stop}; // without SA_RESTART, so that a signal ends the pause below
    sigaction(SIGINT, &a, 0);
    sigaction(SIGTERM, &a, 0);
    for (int i = 0; i < n; i++)
        start(all + i, argv);
    for (int told = 0;;) {
        pid_t gone;
        int how, left = 0;
        while ((gone = waitpid(-1, &how, WNOHANG)) > 0)
            for (int i = 0; i < n; i++)
                if (all[i].pid == gone) {
                    struct server *s = all + i;
                    s->quick = seconds() - s->since < 10 ? s->quick + 1 : 0;
                    s->pid = 0;
                    s->again = seconds() + (s->quick < 2 ? 0 : s->quick < 6 ? 1 << (s->quick - 2) : 30);
                    if (!stop)
                        fprintf(stderr, "one: server process %d ended (%s %d)\n", (int)gone,
                                WIFSIGNALED(how) ? "signal" : "exit",
                                WIFSIGNALED(how) ? WTERMSIG(how) : WEXITSTATUS(how));
                }
        for (; told < stop && told < 2; told++) // the first signal asks, the second ends them
            for (int i = 0; i < n; i++)
                if (all[i].pid)
                    kill(all[i].pid, told ? SIGKILL : SIGTERM);
        for (int i = 0; i < n; i++) {
            if (!stop && !all[i].pid && seconds() >= all[i].again)
                start(all + i, argv);
            left += all[i].pid != 0;
        }
        if (stop && !left)
            exit(0);
        usleep(100000);
    }
}
