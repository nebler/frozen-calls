# The three doors for calls that the compiler split

Built in `core.c`, so both walls have them (`process.c` on Linux, `apple.c` on a Mac). The interface is `wall_record` and `wall_continue` in `api.h`. The reason for them is the design "A saved call that is a frame"; this page says what a host and a guest can rely on.

| Door | The guest says | What the wall does |
|---|---|---|
| `hvc 4` | this is my record (in the box, length in the box's length) | copies it and lets the guest go on in the same turn. It belongs to the next request and is gone when that request is answered |
| `hvc 5` | give me the answer to this request (its name, a number, in the box's length) | compares the name with the last 8 bytes of the input. If they are equal, puts the answer into the box, sets the length, lets the guest go on. Only in a guest that `wall_continue` started |
| `hvc 6` | I cannot continue this record; the box's length says why: 1 it is another program's, 0 it is damaged | ends the call: `WALL_TRAPPED` with `WHY_FRAME_OTHER` for 1 and `WHY_FRAME_REFUSED` for anything else. Only in such a guest, and only until its next request |

**The host chooses at each request.** `wall_record` gives the record of a call that asks, or nothing. The host keeps the memory and answers with `wall_run`, as before; or it keeps the record, drops the call, and later calls `wall_continue` with an input that holds the record, the answer, and the computing time used so far. The result is the same.

**Ended as crashed** (`WHY_BAD_FRAME`): two records for one request, also in different turns; an empty record or one longer than the box; naming another request than the record's, or none; any request before the answer was taken; ending with a result, but without it (a trap of its own is told as that trap); asking twice for it, also in different turns. Nothing of such a guest reaches the host: neither the request it made first nor its result.

**In a guest that was started normally, doors 5 and 6 do not exist** (`WHY_UNKNOWN_DOOR`).

**What counts.** Record and answer count in `wall_state_bytes` and for its limit. Neither door ends a turn, and the time of all parts of a turn counts together, so they cannot be used to stay longer.

**The name of a request.** The last 8 bytes of a record. `runner/kernel.c` computes them from the kind of the request and, for SQL, the text of the statement, and the program does not see them. So a guest that went on at another place than its record says cannot take the answer for its own, and cannot send a request a second time.

**What the wall does not check.** What else is in a record. It is the guest's own data, and the guest has to check it before use. `wall_export` saves the memory of a call and leaves the record out.

**A limit to know.** The record travels back inside the input, and an input has at most 65,472 bytes. A record of exactly that size can be offered, but leaves no room for what the host wants to add. Such a call has to stay memory.

Tests: the last four cases of `tests/conformance/suite`, and the lies `record-lost`, `record-wrong`, `late-lost`, `other-name`, `refusal-is-fault`, `reason-lost` and `reason-is-other`.
