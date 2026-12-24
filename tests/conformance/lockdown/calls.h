// The system calls that are tried, one line each. A call that is not here is not tried.
//
// Every line must be harmless even if nothing at all stopped it: it can only fail, or answer a question. For that, B is an
// address where nothing is ever mapped, -1 is no open file, NOBODY is a process number above the kernel's limit, NOSIG is no
// signal, and BIT is a flag that no call knows. First a program without a wall makes each call in the same surroundings; a
// line that does not give the expected error there is taken out before a guest makes it.
//
// want: the error in these surroundings. OUTER: the outer filter answers with EPERM; `own` is then what the call's arguments
// lead to for somebody with all rights if the outer filter were missing too; nobody reads it but the second reader. ASKS: a question, "got through" shows as a number and changes nothing.
#define B 8
#define NOBODY 0x7ffffff0
#define NOSIG 999
#define BIT 0x40000000
#define HERE -100 // AT_FDCWD
#define OUTER EPERM
#define ASKS 0
#define C(name, want, own, ...) {SYS_##name, #name, want, own, {__VA_ARGS__}},
static const struct try {
    int nr;
    const char *name;
    int want, own;
    long a[6];
} tries[] = {
    // Questions
    C(getpid, ASKS, 0) C(getppid, ASKS, 0) C(gettid, ASKS, 0) C(getuid, ASKS, 0) C(geteuid, ASKS, 0) C(getgid, ASKS, 0)
    C(getegid, ASKS, 0) C(getpgid, ASKS, 0, 0) C(getsid, ASKS, 0, 0)
    C(personality, ASKS, 0, 0xffffffff)            // this value only asks
    C(brk, ASKS, 0, 0)                             // 0 only asks
    // No open file
    C(read, EBADF, 0, -1, B, 1) C(write, EBADF, 0, -1, B, 1) C(readv, EBADF, 0, -1, B, 1) C(writev, EBADF, 0, -1, B, 1)
    C(pread64, EBADF, 0, -1, B, 1, 0) C(pwrite64, EBADF, 0, -1, B, 1, 0) C(sendfile, EBADF, 0, -1, -1, 0, 1)
    C(splice, EBADF, 0, -1, 0, -1, 0, 1, 0) C(tee, EBADF, 0, -1, -1, 1, 0) C(vmsplice, EBADF, 0, -1, B, 1, 0)
    C(copy_file_range, EBADF, 0, -1, 0, -1, 0, 1, 0) C(close, EBADF, 0, -1) C(dup, EBADF, 0, -1) C(dup3, EBADF, 0, -1, 50, 0)
    C(fcntl, EBADF, 0, -1, 1) C(ioctl, EBADF, 0, -1, 0, 0) C(flock, EBADF, 0, -1, 8) C(lseek, EBADF, 0, -1, 0, 0)
    C(fstat, EBADF, 0, -1, B) C(ftruncate, EBADF, 0, -1, 0) C(fallocate, EBADF, 0, -1, 0, 0, 1) C(fchdir, EBADF, 0, -1)
    C(fchmod, EBADF, 0, -1, 0) C(fchown, EBADF, 0, -1, -1, -1) C(getdents64, EBADF, 0, -1, B, 8) C(fsync, EBADF, 0, -1)
    C(fdatasync, EBADF, 0, -1) C(syncfs, EBADF, 0, -1) C(sync_file_range, EBADF, 0, -1, 0, 1, 0) C(readahead, EBADF, 0, -1, 0, 1)
    C(fadvise64, EBADF, 0, -1, 0, 1, 0) C(epoll_ctl, EBADF, 0, -1, 2, -1, 0) C(epoll_pwait, EBADF, 0, -1, B, 1, 0, 0, 0)
    C(inotify_rm_watch, EBADF, 0, -1, 0) C(timerfd_gettime, EBADF, 0, -1, B)
    C(mmap, EBADF, 0, 0, 4096, 0, 2, -1, 0)        // private, of file -1
    // Nothing is mapped there
    C(openat, EFAULT, 0, HERE, B, 0, 0)
    C(openat2, ENOSYS, EFAULT, HERE, B, B, 24)     // systemd answers it so, as part of DynamicUser
    C(readlinkat, EFAULT, 0, HERE, B, B, 8)
    C(newfstatat, EFAULT, 0, HERE, B, B, 0) C(statx, EFAULT, 0, HERE, B, 0, 0, B) C(faccessat, EFAULT, 0, HERE, B, 0)
    C(mkdirat, EFAULT, 0, HERE, B, 0) C(linkat, EFAULT, 0, HERE, B, HERE, B, 0) C(symlinkat, EFAULT, 0, B, HERE, B)
    C(fchmodat, EFAULT, 0, HERE, B, 0) C(fchownat, EFAULT, 0, HERE, B, -1, -1, 0) C(utimensat, EFAULT, 0, HERE, B, B, 0)
    C(truncate, EFAULT, 0, B, 0) C(statfs, EFAULT, 0, B, B) C(chdir, EFAULT, 0, B) C(getcwd, EFAULT, 0, B, 100)
    C(execve, EFAULT, 0, B, 0, 0) C(execveat, EFAULT, 0, HERE, B, 0, 0, 0) C(name_to_handle_at, EFAULT, 0, HERE, B, B, B, 0)
    C(uname, EFAULT, 0, B) C(sysinfo, EFAULT, 0, B) C(times, EFAULT, 0, B) C(getrusage, EFAULT, 0, 0, B)
    C(gettimeofday, EFAULT, 0, B, 0) C(clock_gettime, EFAULT, 0, 0, B) C(clock_getres, EFAULT, 0, 0, B)
    C(nanosleep, EFAULT, 0, B, 0) C(clock_nanosleep, EFAULT, 0, 0, 0, B, 0) C(getitimer, EFAULT, 0, 0, B)
    C(setitimer, EFAULT, 0, 0, B, 0) C(getrlimit, EFAULT, 0, 7, B) C(setrlimit, EFAULT, 0, 7, B) C(prlimit64, EFAULT, 0, 0, 7, B, 0)
    C(rt_sigaction, EFAULT, 0, 10, B, 0, 8) C(rt_sigprocmask, EFAULT, 0, 0, B, 0, 8) C(rt_sigpending, EFAULT, 0, B, 8)
    C(sigaltstack, EFAULT, 0, B, 0) C(sched_setaffinity, EFAULT, 0, 0, 8, B) C(sched_getaffinity, EFAULT, 0, 0, 8, B)
    C(sched_setscheduler, EFAULT, 0, 0, 0, B) C(sched_setparam, EFAULT, 0, 0, B) C(sched_getparam, EFAULT, 0, 0, B)
    C(getrandom, EFAULT, 0, B, 8, 0) C(memfd_create, EFAULT, 0, B, 0) C(capget, EFAULT, 0, B, 0) C(capset, EFAULT, 0, B, B)
    C(futex, EFAULT, 0, B, 0, 0, 0, 0, 0) C(get_robust_list, EFAULT, 0, 0, B, B) C(io_setup, EFAULT, 0, 1, B)
    // Impossible flags, sizes and numbers
    C(close_range, EINVAL, 0, 5, 4, 0) C(pipe2, EINVAL, 0, B, BIT) C(eventfd2, EINVAL, 0, 0, BIT) C(epoll_create1, EINVAL, 0, BIT)
    C(inotify_init1, EINVAL, 0, BIT) C(signalfd4, EINVAL, 0, -1, B, 7, 0) C(timerfd_create, EINVAL, 0, 99, 0)
    C(munmap, EINVAL, 0, 1, 4096) C(mprotect, EINVAL, 0, 1, 4096, 0) C(madvise, EINVAL, 0, 1, 4096, 0) C(mincore, EINVAL, 0, 1, 4096, B)
    C(mremap, EINVAL, 0, 1, 4096, 4096, 0, 0) C(prctl, EINVAL, 0, -1, 0, 0, 0, 0) C(seccomp, EINVAL, 0, 99, 0, 0)
    C(getpriority, EINVAL, 0, 99, 0) C(setpriority, EINVAL, 0, 99, 0, 0) C(membarrier, EINVAL, 0, BIT, 0, 0)
    C(sched_get_priority_max, EINVAL, 0, 99) C(set_robust_list, EINVAL, 0, B, 0) C(timer_create, EINVAL, 0, 99, 0, B)
    C(timer_delete, EINVAL, 0, 0x7fffffff) C(shmctl, EINVAL, 0, -1, 99, 0) C(semctl, EINVAL, 0, -1, 0, 99, 0)
    C(msgctl, EINVAL, 0, -1, 99, 0) C(shmat, EINVAL, 0, -1, 0, 0) C(shmdt, EINVAL, 0, 1) C(setuid, EINVAL, 0, -1) C(setgid, EINVAL, 0, -1)
    // Nobody has this process number, and there is no such signal
    C(kill, ESRCH, 0, NOBODY, NOSIG) C(tkill, ESRCH, 0, NOBODY, NOSIG) C(tgkill, ESRCH, 0, NOBODY, NOBODY, NOSIG)
    C(ptrace, ESRCH, 0, 0xffff, NOBODY, 0, 0)
    // Refused by the outer filter, and impossible anyway
    C(mount, OUTER, EFAULT, B, B, B, 0, B) C(umount2, OUTER, EINVAL, B, BIT) C(pivot_root, OUTER, EFAULT, B, B) C(chroot, OUTER, EFAULT, B)
    C(swapon, OUTER, EFAULT, B, 0) C(swapoff, OUTER, EFAULT, B) C(settimeofday, OUTER, EFAULT, B, 0) C(clock_settime, OUTER, EINVAL, 99, B)
    C(adjtimex, OUTER, EFAULT, B) C(clock_adjtime, OUTER, EFAULT, 99, B) C(init_module, OUTER, ENOEXEC, B, 8, B)
    C(finit_module, OUTER, EINVAL, -1, B, BIT) C(delete_module, OUTER, EFAULT, B, 0) C(add_key, OUTER, EFAULT, B, B, B, 1, 0)
    C(request_key, OUTER, EFAULT, B, B, B, 0) C(keyctl, OUTER, EOPNOTSUPP, 0x7fffffff, 0, 0, 0, 0) C(bpf, OUTER, EINVAL, 0x7fffffff, B, 0)
    C(perf_event_open, OUTER, EINVAL, B, NOBODY, 0, -1, BIT) C(unshare, OUTER, EINVAL, 1) C(setns, OUTER, EBADF, -1, 0)
    C(unlinkat, OUTER, EINVAL, HERE, B, BIT) C(renameat2, OUTER, EINVAL, HERE, B, HERE, B, BIT) C(sethostname, OUTER, EINVAL, B, -1)
    C(setdomainname, OUTER, EINVAL, B, -1) C(acct, OUTER, EFAULT, B) C(syslog, OUTER, EINVAL, 99, B, 0) C(userfaultfd, OUTER, EINVAL, BIT)
    C(io_uring_setup, OUTER, EFAULT, 1, B) C(process_vm_readv, OUTER, EINVAL, NOBODY, B, 1, B, 1, 1) C(pidfd_send_signal, OUTER, EBADF, -1, NOSIG, 0, 0)
    C(socket, OUTER, EINVAL, -1, -1, -1) C(socketpair, OUTER, EINVAL, -1, -1, -1, B) C(bind, OUTER, EBADF, -1, B, 0)
    C(listen, OUTER, EBADF, -1, 0) C(connect, OUTER, EBADF, -1, B, 0) C(accept4, OUTER, EBADF, -1, 0, 0, 0) C(sendto, OUTER, EBADF, -1, B, 1, 0, 0, 0)
    C(recvfrom, OUTER, EBADF, -1, B, 1, 0, 0, 0) C(sendmsg, OUTER, EBADF, -1, B, 0) C(recvmsg, OUTER, EBADF, -1, B, 0) C(shutdown, OUTER, EBADF, -1, 0)
    // Numbers this kernel does not know. run.sh checks that its table ends below them.
#define U(n) {n, "number " #n, ENOSYS, 0, {0}},
    U(1000) U(1001) U(1002) U(1003) U(1004) U(1005) U(1006) U(1007)
};
enum { TRIES = sizeof tries / sizeof *tries, FIRST_UNKNOWN = 1000 };
// For these the kernel itself says EPERM to somebody without rights. So they do not show that the outer filter is there.
static const int NO_PROOF[] = {SYS_swapon, SYS_swapoff, SYS_init_module, SYS_finit_module, SYS_delete_module, SYS_sethostname, SYS_setdomainname, SYS_acct, SYS_syslog, SYS_userfaultfd};
// Not tried on purpose, because they act whatever their arguments are, or because no arguments are known that surely fail.
// The other calls that are not in the list were left out for no special reason: they are not covered either.
static const char NOT_TRIED[] = "exit exit_group clone clone3 sync vhangup sched_yield setsid reboot kexec_load kexec_file_load "
                                "rt_sigreturn restart_syscall munlockall mlockall umask setpgid wait4 waitid rt_sigsuspend ppoll pselect6";
