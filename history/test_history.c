#include "history.h"
#include <fcntl.h>

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    History h = {.fd = open(argv[1], O_CREAT | O_APPEND | O_WRONLY, 0600), .run = "c", .writer = "server", .server = "s1", .seed = 7};
    if (h.fd < 0) return 1;
    const char *odd = "c\"1\\\n\x01";
    HistoryLine l = history_line("woke");
    l.namespace_ = "n", l.actor = "a", l.life = 1;
    if (history_write(&h, l)) return 1;
    l.event = "saving", l.call = odd, l.step = 0;
    if (history_write(&h, l)) return 1;
    l.event = "saved", l.value_hash = "v", l.effect = "c#2", l.kind = "request", l.to = "mail";
    if (history_write(&h, l)) return 1;
    // A line that does not fit is refused and takes no number.
    char big[5000];
    memset(big, 'x', sizeof big - 1);
    big[sizeof big - 1] = 0;
    l.call = big;
    return history_write(&h, l) == -1 && h.seq == 3 ? 0 : 1;
}
