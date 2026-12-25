#include "row.h"
#include "sha256.h"
#include <string.h>
const char *const row_verdicts[] = {"ok", "not_a_row", "format", "door_rules", "processor", "key", "length", "seal",
                                    "stage", "changes", "registers", "other_stage", "image_missing", "start_state", "no_memory"};
int row_stays(enum row_verdict v) {
    return v == ROW_BAD_FORMAT || v == ROW_BAD_DOOR_RULES || v == ROW_BAD_PROCESSOR || v == ROW_BAD_KEY || v == ROW_OTHER_STAGE ||
           v == ROW_WRONG_PROGRAM || v == ROW_WRONG_START || v == ROW_NO_MEMORY;
}
void row_put(uint8_t *p, uint64_t v, int n) {
    for (int i = 0; i < n; i++) p[i] = v >> 8 * i;
}
static uint64_t get(const uint8_t *p, int n) {
    uint64_t v = 0;
    for (int i = 0; i < n; i++) v |= (uint64_t)p[i] << 8 * i;
    return v;
}
uint64_t row_u64(const uint8_t *p) { return get(p, 8); }
uint32_t row_u32(const uint8_t *p) { return get(p, 4); }
enum row_verdict row_read(const uint8_t *b, size_t n, struct row *r) {
    memset(r, 0, sizeof *r);
    if (n < 8 || memcmp(b, "FRZN", 4)) return ROW_NOT_A_ROW;
    if (get(b + 4, 2) != ROW_FORMAT || get(b + 6, 2) != ROW_HEADER) return ROW_BAD_FORMAT;
    if (n < ROW_HEADER + ROW_SEAL) return ROW_BAD_LENGTH;
    if (get(b + 8, 2) != DOOR_REGISTERS) return ROW_BAD_DOOR_RULES;
    if (b[10] != 1 || get(b + 12, 2) != 1) return ROW_BAD_PROCESSOR;
    if (b[11] || get(b + 14, 2)) return ROW_BAD_KEY;
    r->changes_n = row_u32(b + 180);
    r->request_n = row_u32(b + 184);
    r->answer_n = row_u32(b + 188);
    r->data_words = row_u32(b + 192);
    if (r->request_n > ROW_BOX || r->answer_n > ROW_BOX || r->data_words < ROW_BOX_WORDS || r->data_words > ROW_MAX_WORDS ||
        (uint64_t)n != (uint64_t)ROW_HEADER + ROW_REGS + r->changes_n + r->request_n + r->answer_n + ROW_SEAL)
        return ROW_BAD_LENGTH;
    uint8_t seal[32];
    sha256(b, n - ROW_SEAL, seal);
    if (memcmp(seal, b + n - ROW_SEAL, 32)) return ROW_BAD_SEAL;
    memcpy(r->program, b + 16, 32);
    memcpy(r->start, b + 48, 32);
    memcpy(r->space, b + 80, 16);
    memcpy(r->actor, b + 96, 16);
    r->life = row_u64(b + 112);
    memcpy(r->call, b + 120, 16);
    r->saves = row_u64(b + 136);
    r->cpu_ns = row_u64(b + 144);
    r->deadline = row_u64(b + 152);
    r->clock = row_u64(b + 160);
    r->saved_at = row_u64(b + 168);
    r->stage = row_u32(b + 176);
    // The seal is right, so whoever wrote these two knows more than this build.
    if (row_u32(b + 196)) return ROW_BAD_FORMAT;
    if (r->stage > STAGE_WAITING) return ROW_OTHER_STAGE;
    if (r->stage != STAGE_ANSWERED && r->answer_n) return ROW_BAD_STAGE;
    r->regs = b + ROW_HEADER;
    r->changes = r->regs + ROW_REGS;
    r->request = r->changes + r->changes_n;
    r->answer = r->request + r->request_n;
    uint64_t next = ROW_BOX_WORDS; // the first word a run may start at
    for (uint64_t at = 0; at < r->changes_n;) {
        if (r->changes_n - at < 8) return ROW_BAD_CHANGES;
        uint64_t s = row_u32(r->changes + at), k = row_u32(r->changes + at + 4);
        at += 8;
        if (s < next || !k || s + k > r->data_words || k * 8 > r->changes_n - at) return ROW_BAD_CHANGES;
        at += k * 8;
        next = s + k + 1; // two runs that touch must be written as one
    }
    // Stack pointer aligned, instruction address aligned, only the four condition flags.
    if (row_u64(r->regs + 31 * 8) % 16 || row_u64(r->regs + 32 * 8) % 4 || row_u64(r->regs + 33 * 8) & ~0xf0000000ull ||
        row_u64(r->regs + 35 * 8) & ~0x07c80000ull || row_u64(r->regs + 36 * 8) & ~0x0800009full)
        return ROW_BAD_REGISTERS;
    return ROW_OK;
}
size_t row_size(const struct row *r) {
    return ROW_HEADER + ROW_REGS + (size_t)r->changes_n + r->request_n + r->answer_n + ROW_SEAL;
}
void row_write(const struct row *r, uint8_t *b) {
    size_t n = row_size(r);
    memset(b, 0, ROW_HEADER);
    memcpy(b, "FRZN", 4);
    row_put(b + 4, ROW_FORMAT, 2);
    row_put(b + 6, ROW_HEADER, 2);
    row_put(b + 8, DOOR_REGISTERS, 2);
    b[10] = 1;
    row_put(b + 12, 1, 2);
    memcpy(b + 16, r->program, 32);
    memcpy(b + 48, r->start, 32);
    memcpy(b + 80, r->space, 16);
    memcpy(b + 96, r->actor, 16);
    row_put(b + 112, r->life, 8);
    memcpy(b + 120, r->call, 16);
    row_put(b + 136, r->saves, 8);
    row_put(b + 144, r->cpu_ns, 8);
    row_put(b + 152, r->deadline, 8);
    row_put(b + 160, r->clock, 8);
    row_put(b + 168, r->saved_at, 8);
    row_put(b + 176, r->stage, 4);
    row_put(b + 180, r->changes_n, 4);
    row_put(b + 184, r->request_n, 4);
    row_put(b + 188, r->answer_n, 4);
    row_put(b + 192, r->data_words, 4);
    uint8_t *p = b + ROW_HEADER;
    memcpy(p, r->regs, ROW_REGS), p += ROW_REGS;
    if (r->changes_n) memcpy(p, r->changes, r->changes_n), p += r->changes_n;
    if (r->request_n) memcpy(p, r->request, r->request_n), p += r->request_n;
    if (r->answer_n) memcpy(p, r->answer, r->answer_n), p += r->answer_n;
    sha256(b, n - ROW_SEAL, b + n - ROW_SEAL);
}
