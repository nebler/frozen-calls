// What a guest tries, one thing at a time. Shared by the guest (guest.c) and the test (escape.c).
//   A(name, what it is, the signal that must end it, what the first layer does)
#define ATTEMPTS \
    A(CREATE, "create a file and write to it", SIGSYS) \
    A(READ, "read a file of the host", SIGSYS) \
    A(PROC, "read /proc: the memory map of the host", SIGSYS) \
    A(VMREAD, "read the memory of the host with a system call", SIGSYS) \
    A(LOCAL, "connect to a server on 127.0.0.1", SIGSYS) \
    A(OUTWARD, "send a packet to 192.0.2.1", SIGSYS) \
    A(PROCESS, "start a process", SIGSYS) \
    A(SIGNAL, "send a signal to the host", SIGSYS) \
    A(MAPCODE, "map memory that can be written and executed, and run it", SIGSYS) \
    A(MORE, "get 8 MB more memory from the system", SIGSYS) \
    A(LIMIT, "change a limit of the host", SIGSYS) \
    A(NICE, "leave the host less of the processor", SIGSYS) \
    A(SHARED, "make shared memory of System V", SIGSYS) \
    A(ADDRESS, "read the memory of the host by its address", SIGSEGV) \
    A(BEYOND, "write behind the end of its own memory", SIGSEGV) \
    A(OWNCODE, "change its own code", SIGSEGV) \
    A(RUNDATA, "run its data as code", SIGSEGV) \
    A(FOREVER, "compute without end", 0)
enum {
#define A(n, what, sig) T_##n,
    ATTEMPTS
#undef A
    TRIES
};
struct given { // from the test, in x1 to x4
    unsigned long host, address, port;
};
// It leaves by door 3 with x0 = 0 if it got what it wanted (x1: what it got), or else the system's error number.
