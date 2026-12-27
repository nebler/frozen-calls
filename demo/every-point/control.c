// The same picture without any computer, server or actor: control SIDE writes the steps of every point, two bytes each.
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
int main(int argc, char **argv) {
    long side = argc > 1 ? atol(argv[1]) : 1000;
    for (long row = 0; row < side; row++)
        for (long column = 0; column < side; column++) {
            double cx = column * 3.2 / side - 2.3, cy = row * 3.2 / side - 1.6, x = 0, y = 0;
            uint16_t steps = 0;
            for (; steps < 500 && x * x + y * y <= 4; steps++) {
                double next = x * x - y * y + cx;
                y = 2 * x * y + cy, x = next;
            }
            fwrite(&steps, 2, 1, stdout);
        }
    return ferror(stdout) || fflush(stdout);
}
