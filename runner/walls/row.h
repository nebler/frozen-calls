// A saved call as bytes: writing and strict reading. See tools/move/FORMAT.md. Knows nothing about walls or guests in memory.
#ifndef FROZEN_ROW_H
#define FROZEN_ROW_H
#include <stddef.h>
#include <stdint.h>
enum { ROW_HEADER = 200, ROW_SEAL = 32, ROW_FORMAT = 1, ROW_BOX_WORDS = 8192, ROW_MAX_WORDS = 1 << 23, ROW_BOX = 65536 - 64 };
enum { DOOR_REGISTERS = 1 }; // door rules 1: all registers in the row
enum { STAGE_ASKED = 0, STAGE_ANSWERED = 1, STAGE_WAITING = 2 };
enum row_verdict {
    ROW_OK, ROW_NOT_A_ROW, ROW_BAD_FORMAT, ROW_BAD_DOOR_RULES, ROW_BAD_PROCESSOR, ROW_BAD_KEY, ROW_BAD_LENGTH, ROW_BAD_SEAL,
    ROW_BAD_STAGE, ROW_BAD_CHANGES, ROW_BAD_REGISTERS,
    ROW_OTHER_STAGE,
    ROW_WRONG_PROGRAM, ROW_WRONG_START, // only a wall can say these two
    ROW_NO_MEMORY, ROW_VERDICTS
};
extern const char *const row_verdicts[];
// Whether the call of a refused row must stay as it is: it is of a form, a program or a processor that is not known here, or
// there was no memory. Another build or machine may continue it, so nobody may end it. The other verdicts are damage.
int row_stays(enum row_verdict);
struct row {
    uint8_t program[32], start[32], space[16], actor[16], call[16];
    uint64_t life, saves, cpu_ns, deadline, clock, saved_at;
    uint32_t stage, data_words;
    const uint8_t *regs, *changes, *request, *answer; // point into the bytes that were read
    uint32_t changes_n, request_n, answer_n;
};
enum { ROW_REGS = 101 * 8 };
enum row_verdict row_read(const uint8_t *, size_t, struct row *);
size_t row_size(const struct row *);
void row_write(const struct row *, uint8_t *); // row_size bytes
uint64_t row_u64(const uint8_t *);
uint32_t row_u32(const uint8_t *);
void row_put(uint8_t *, uint64_t, int bytes);
#endif
