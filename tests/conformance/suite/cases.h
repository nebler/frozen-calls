// What the first byte of an input asks the guest to do. The second word (8 bytes) is a number for it.
#define CASES(X) \
    X(ECHO, 16) X(ASK, 17) X(EMPTY_ASK, 18) X(BIG_ASK, 19) X(BIG_RESULT, 20) X(LONG_ASK, 21) X(LONG_RESULT, 22) X(TRAP, 23) \
    X(LEAVE, 24) X(DOOR0, 25) X(DOOR_READY, 26) X(DOOR5, 27) X(DOOR_LAST, 28) X(LOOP, 29) X(REGS_TURN, 30) X(REGS_ASK, 31) \
    X(READ, 32) X(WRITE, 33) X(JUMP, 34) X(BAD_INSN, 35) X(BREAK, 36) X(SYSCALL, 37) X(SECURE_CALL, 38) X(RECURSE, 39) \
    X(LOST_STACK, 40) X(DIRTY, 41) X(SUM, 42) X(HEAP, 43) X(CLOCK, 44) X(UNALIGNED, 45) X(DEEP_ASK, 46) X(WHERE, 47) X(ASK_LOOP, 48) \
    X(WRITE_AND_ASK, 49) X(FILL_AND_ASK, 50) X(SPLIT, 51) X(SPLIT_GO, 52) X(OFFERS, 53) X(LATE, 54) X(BY_KERNEL, 55) X(THREAD, 56) \
    X(MAPS, 57) X(MAPPED, 58)
enum {
#define X(n, v) G_##n = v,
    CASES(X)
#undef X
};
