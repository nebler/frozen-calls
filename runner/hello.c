// The first thing to run after build.sh: a call that stops in the middle of its function and goes on, and another one
// that crashes among a thousand others. Needs no engine and no database. Exits with 1 if anything is not as it says.
#include "talk.h"
#include <stdio.h>
#include <time.h>
static int one_row(char *s) { // for printing: without line breaks, and only its beginning
    for (char *p = s; *p; p++)
        if (*p == '\n')
            *p = ' ';
    return 48;
}
int main(int n, char **v) {
    char sql[500];
    struct comp order = {0};
    u t = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
    wall_boot(n > 1 ? v[1] : "build/images/waiter.elf");
    printf("One virtual machine, made in %.1f ms. Every call below gets a computer of its own in it.\n\n",
           (clock_gettime_nsec_np(CLOCK_UPTIME_RAW) - t) / 1e6);
    printf("A call begins: order(\"coffee\")\n");
    say_order("coffee");
    step(&order);
    if (say_answer(&order, "n", 1, sql, sizeof sql) != A_STATEMENT)
        return puts("It did not write."), 1;
    printf("  it writes: %.*s...\n", one_row(sql), sql);
    step(&order);
    if (say_answer(&order, 0, 0, 0, 0) != A_WAIT)
        return puts("It did not wait."), 1;
    printf("  it waits for 2 s, in the middle of its function. Its computer is gone; %u bytes of it are kept.\n\n",
           order.n * (unsigned)sizeof *order.c + order.len);
    u count = 0, right = 0, crashed = 0, trap = 0;
    for (int i = 0; i < 1001; i++) {
        struct comp c = {0};
        if (i == 500) {
            say_split(0);
            step(&c);
            crashed += c.state == W_CRASHED;
            trap = c.why;
        } else {
            say_increment(i % 7);
            step(&c);
            for (count += i % 7; c.state == W_DOOR; step(&c))
                say_answer(&c, "count", count, 0, 0);
            right += counted(&c, count);
        }
        wall_drop(&c);
    }
    printf("Meanwhile 1001 other calls run in the same machine. One divides by zero.\n");
    printf("  %llu crashed (trap %llu), and %llu of the other 1000 got the right answer.\n\n", crashed, trap, right);
    printf("The 2 s are over. The first call gets its memory back, in another computer:\n");
    say_answer(&order, 0, 0, 0, 0);
    step(&order);
    if (say_answer(&order, "n", 1, sql, sizeof sql) != A_STATEMENT)
        return puts("It did not go on."), 1;
    printf("  it writes: %.*s...\n", one_row(sql), sql);
    step(&order);
    static const char want[] = "order coffee was number 1";
    int good = order.state == W_DONE && memmem(order.box, order.len, want, sizeof want - 1);
    printf("  it answers: \"%s\"\n", good ? want : "something else");
    return !good || right != 1000 || crashed != 1;
}
