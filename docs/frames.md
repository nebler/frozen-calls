# A saved call that is a frame

25 December 2026. Built for the test actor, off by default. No actor written in Blood offers a frame yet. Labels: **ran**, **read**, **inferred**.

Today a saved call is the memory that the call changed: 5 to 7 KB for the test actors, and only good on the same image. A compiler can split a function at a wait. The function then saves its live values itself: 24 bytes for a loop with a running total (**ran**, outside this server). A released Blood cannot do this yet. This page adds that as a second kind of saved call. The memory kind stays, stays the default, and stays the fallback for code that the compiler cannot split.

## Inside the computer

At a wait, a split function writes its live values into a buffer and returns, and so does each caller up to the root (**read** in the generated code). The root is a small piece of runtime in the image. It then holds everything that matters in one **frame record**:

| Field | Bytes | Meaning |
|---|---|---|
| function | 8 | which root function to enter again |
| layout | 8 | a number for that function's pause positions, and the size, place and type of every field. Taken from the compiler's own description |
| argument | 8 | what the root needs again, such as the call's own input |
| pending | 8 | which request is open, so that the answer is given to the right one and nothing is asked twice |
| frame | the rest | the bytes that the compiled code wrote: position 2, padding count 2, unused 4, values |

No address may be in it. The compiler refuses some of them; the rest is the author's promise until the compiler hands over a list of fields.

## Through the door

The request itself does not change: same bytes, same limit of 65,472, same `hvc #2`. Two calls are new.

1. `hvc #4`, before a request: *this is my frame*. The record lies in the box. The server copies it and lets the computer go on at once.
2. `hvc #2`: the request, as today. If the server uses frames, it now throws the computer's memory away. If not, it ignores the record and keeps the memory, as today. The image cannot tell and does not need to.
3. To go on, the server starts a **fresh computer** from the image, with the input "continue" and the record. No memory is restored.
4. `hvc #5`, in that computer: *the frame is mine, give me the answer*. The server puts the answer in the box. The record and the answer never share the box, so neither limit shrinks. A computer that offers two frames for one request, or asks for its answer twice, is ended as crashed, so that these calls cannot hold the server up.
5. `hvc #6`: *I cannot continue this frame*. The root checks the function, the layout, the position, the length and the unused bytes before it enters compiled code.

A call without a server stop takes the same way as one after a stop: fresh computer, frame, answer. So the way back is used all the time and not only after accidents. The choice is made at each request: a call can be saved as a frame at one wait and, where it gives none, as memory at the next.

### Another way, and where it differs

The generated wait may never call the door itself: that would stop the computer before the compiler's code has written the frame. It marks the pause and returns, every caller saves and returns, and only the root speaks to the server. That is common to both ways. The other way sends frame and request together as a special result, through the exit that ends a call.

| | Here | The other way |
|---|---|---|
| Frame and request | two calls, each with the whole box | one message, so both share the 65,472 bytes |
| A server that does not want frames | answers the request as always; the same image runs | must know the special result |
| A computer that has given its frame | thrown away, no memory is compared | the same |
| Checks | when the frame is continued, before compiled code runs | also before the request is carried out |

The last line is a real difference: a program that offers a bad frame hears of it only when it goes on, after its write. The frame comes from the same program that later reads it, so this would be a mistake in the image.

## In the row

The table `_frozen` and its columns stay. The head of 104 bytes stays; it names the owner, the image, the call, its due time, its computing time and its clock. The format word becomes `5 | kind << 16`: kind 0 is memory, byte for byte as today, kind 1 is a frame. A server that does not know frames reads another format, says so and leaves the row alone. For kind 1 the count field is the record's length, and the record takes the place of the changes. The answer and the sum over everything follow as before.

For the test function that is 176 bytes and the answer (**inferred**: head 104, record 32 + 24, length 8, sum 8).

## What refuses what

| What is wrong | Who notices | What happens |
|---|---|---|
| A bit changed by accident | the sum of the row | the call ends as `wall.damaged`, like a damaged memory row |
| Another actor, namespace or build | the head | by name, the row stays; with a store of images it goes on in its own image |
| Another layout or function, impossible position or length, put into the row with a right sum | the root in the image, `hvc #6` | `wall.damaged`, with `frame` as the message |
| Another **value**, put into the row with a right sum | nobody | the call goes on with that value. The same holds for memory rows today: an actor can forge its own calls, and hurts only itself. A keyed seal would end this for both kinds |

The image number still decides, not the layout number. Two builds with the same layout can differ in what the code does, and the contract (A12) says that a call goes on in its own build. **Ran:** the second test build has its two variables in each other's places; both are whole numbers, so the description and its number are the same, and a frame that is forged to be the other build's gives a wrong total without an error. The layout number is a second check, never a replacement.

## What stays the same

- **One transaction.** The row is written in the transaction of the call's statement, with the answer in it, through the same `INSERT` in `store.c`.
- **Everything around it**: the table of calls, the wake-up job, leaving in order, reading a row again after an unknown commit, limits, images of older builds. They know a call by its number, due time and row, not by what is in it. The Cluster team's models found no difference between the kinds.
- **The contract**: A1 to A19 as they are. The tests must give the same verdict for both kinds at every stop.
- **Isolation.** The compiled code still runs in the computer.

## What is new to worry about

- **Frames hold no heap.** Text, lists and records are not covered by the compiler test. A call that needs them across a wait stays memory.
- **State outside the frame is gone**, such as a counter in a global variable. With the memory kind it survives. A split program must not rely on it.
- **A wait inside code that is not split** must not offer a frame, or the caller's half would be lost. Only the root offers one, and only when everything has returned to it.

## Tests, written before the code

The test actor holds a split function: a loop with a total, two rounds that write and two that wait. After it, code that is not split writes the total, so one call uses both kinds. The split function is not in this repository. `FRAME_PROGRAM` names the folder that holds it; without it the tests of this page say `skipped: no frame program` and do not count as passed.

- `run.py split frames`: the server is stopped at every moment and again after each restart, with split calls beside an unsplit one. Every story must get the same verdict in both kinds, so the stand-in gives calls the same numbers in both. `split-notx` and `frames-notx` are the controls that must fail, in the same stories.
- `faults.py`: `a split call is saved as a frame`, `a changed frame is refused`, `a frame of another build is refused by name`. The second build keeps the same variables in each other's places: read wrongly, a frame gives a wrong total and no error.

## Setting

`FROZEN_FRAMES`, 0 or 1, default 0: whether offered frames are used when saving. Reading does not depend on it, so it can be switched back while calls are saved.
