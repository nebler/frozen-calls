"""A hard limit on the programs that a test starts, for tests that start any: `atmost.programs(30)` as its first step.

It counts, and refuses the next start: the count is one number for the test and all copies of itself that it starts, however deep, so a test
that starts itself again by mistake ends after so many programs. A time limit would let it fill the machine first. Every way in which
Python starts a program is counted (audit events). Programs that are not Python and start others need a bound of their own."""
import atexit, fcntl, os, sys, tempfile
NAME, on = "FROZEN_TEST_STARTS", False


class TooMany(RuntimeError): pass


def programs(most):
    """`most`: how many starts, all together. In a copy the limit of the outermost one stays."""
    global on
    if on: return
    if NAME not in os.environ:
        f, path = tempfile.mkstemp(prefix="starts-"); os.close(f); os.environ[NAME] = f"{most}:{path}"; me = os.getpid()
        atexit.register(lambda: os.getpid() == me and os.unlink(path))
    limit, path = os.environ[NAME].split(":", 1); on = True
    def one(event, _):
        if event not in ("subprocess.Popen", "os.fork", "os.forkpty", "os.posix_spawn", "os.system"): return
        try: f = os.open(path, os.O_RDWR)
        except FileNotFoundError: raise TooMany("the test that this belongs to is over: no program is started") from None
        try:
            fcntl.flock(f, fcntl.LOCK_EX); n = int(os.read(f, 20) or 0) + 1
            if n > int(limit): raise TooMany(f"this test has started {limit} programs, its limit: no more")
            os.lseek(f, 0, 0); os.write(f, b"%d" % n)
        finally: os.close(f)
    sys.addaudithook(one)


def count(): return int(open(os.environ[NAME].split(":", 1)[1]).read() or 0)


def test():
    """A program that starts two copies of itself, each of which does the same: with a limit of 20, 20 are started and no more."""
    import subprocess
    if sys.argv[1:] == ["copy"]:
        programs(10**6)    # a copy cannot raise it
        ps = []
        for _ in range(2):
            try: ps.append(subprocess.Popen([sys.executable, os.path.abspath(__file__), "copy"]))
            except TooMany: pass
        for p in ps: p.wait()
        return 0
    programs(20); subprocess.run([sys.executable, os.path.abspath(__file__), "copy"]); n = count()
    try: os.system("true"); refused = False
    except TooMany: refused = True
    print(f"started {n} of at most 20, the next one refused: {refused}"); return n != 20 or not refused


if __name__ == "__main__": sys.exit(test())
