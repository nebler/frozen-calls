# A saved call that is a frame

25 December 2026. Built for the test actor, off by default. One method of an actor written in Blood has a frame while it waits, through an adapter made by hand for that method. The released compiler cannot do it. Labels: **ran**, **read**, **inferred**.

Today a saved call is the memory that the call changed: 5 to 7 KB for the test actors, and only good on the same image. A compiler can split a function at a wait. The function then saves its live values itself: 24 bytes for a loop with a running total (**ran**, outside this server). A released Blood cannot do this yet. This page adds that as a second kind of saved call. The memory kind stays, stays the default, and stays the fallback for code that the compiler cannot split.

## Before a deploy that changes frames

A change to how a frame is checked or laid out ends every open frame call of an older image: on the new server such a call ends once as `wall.damaged`, `frame`, with nothing saved or sent after it, and its actor takes new calls (4 of 4 on Rivet's engine, with a real row from the image before the request binding). The caller gets a failure, never a wrong result. Whoever has frames on must let open frame calls finish on the old server first. Calls saved as memory go on as usual (4 of 4).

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
4. `hvc #5`, in that computer: *the frame is mine, give me the answer to this request*, with the request's number (see below). The server compares it with the frame and puts the answer in the box. The record and the answer never share the box, so neither limit shrinks. A computer that offers two frames for one request, or asks for its answer twice, is ended as crashed, so that these calls cannot hold the server up.
5. `hvc #6`: *I cannot continue this frame*, with 1 for *it is another program's* and 0 for *it is damaged*. The root checks the function and the layout first, then the length, the position, the unused bytes, and that the open request belongs to that position and those values. Only then it enters compiled code.

A request that is too large is refused inside the computer and never reaches the server. Its frame must not either, or the server would hold a frame of no request. So the kernel keeps the address of the record and sends it together with the request, after the size was checked. The record must stay as it is until then.

A call without a server stop takes the same way as one after a stop: fresh computer, frame, answer. So the way back is used all the time and not only after accidents. The choice is made at each request: a call can be saved as a frame at one wait and, where it gives none, as memory at the next.

### A statement as a stop

A wait has no effect, so its answer can go to whoever asks. The answer to a write must reach the very statement that was carried out, or the next one would take it and never run. Three calls in `runner/kernel.c` serve a program whose compiled code comes back to the request itself:

- `wall_frame_for(kind, record, bytes)`: the record is for the next request of this kind, 26 for SQL. Questions about the time may come in between, because they change nothing. Any other request takes the record away, and the call is saved as memory.
- The kernel adds 8 bytes to every record: a number made of the kind of the request and, for SQL, the text of the statement. The program does not see them. The values are not in it, since a program that goes on from a frame may not have them any more. So it tells two statements apart, not two runs of the same statement: the position in the frame does that.
- `wall_again()`, when the program has accepted its frame: the next request is not sent, it gets the saved answer. The server checks this, not the program: the answer is given only for the number that stands in the frame. If the kind or the text differs, or if the program asks for the answer without naming its request, sends any request first or ends without the answer, the call ends as `wall.damaged`, `frame`, and nothing is sent. There is no other way to the answer; the older `wall_late_answer` is gone.

For the saving the server needed no change. Statement, frame and answer were already in one transaction. A statement that fails is rolled back alone; its error is the answer and is saved with the frame like any other. Transactions that the program opens itself are not offered (requests 2 to 4 are refused). If they ever are, a frame must be refused while one is open: its earlier statements are not committed, and no row could say so.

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

**Ran** (`tests/everypoint/sizes.py`), the same call saved in both kinds, five saves each:

| Saves of the test call | Memory | Frame |
|---|---:|---:|
| Two writes in split code, each with an answer of 49 bytes | 1,225 and 1,297 | 233 each |
| Two waits in split code | 1,260 each | 184 each |
| Together | 5,042 | 834 |
| One write in code that is not split, saved as memory in both | 1,285 | 1,141 |
| The whole call | 6,327 | 1,975 |

A frame row is the head (104), the record (32 + 24), the number of its request (8), the answer, its length and the sum (16). The test actor is small and has no Blood runtime; saved calls of the Blood test actor hold 5,652 to 6,601 bytes, which is another program and no comparison.

### A call that changes its kind

The kind is chosen anew at each stop and stands in the row. `order` of the Blood actor is saved as memory after its insert, as a frame while it waits, and as memory again at its next two statements; by then it runs in a computer that began from the frame, and its changes are counted against the image like any other. The server drops the old frame when it hands it to the fresh computer, so a frame can never be saved a second time at the next stop. `a blood call is a frame only while it waits` stops the server at every moment and looks at each row.

The number of the kind lies under the sum and under the seal. If somebody changes it and puts the sum right, the lengths in the row no longer agree: `one kind is never read as the other` tries it with all four rows of that call, in both directions, with a sum and with a seal. Nothing of such a row runs.

## What refuses what

| What is wrong | Who notices | What happens |
|---|---|---|
| A bit changed by accident | the sum of the row | the call ends as `wall.damaged`, like a damaged memory row |
| Another actor, namespace or build | the head | by name, the row stays; with a store of images it goes on in its own image |
| Another layout or function, though the row names this image | the root in the image, `hvc #6` with 1 | nothing ends: refused as `other_layout`, the row and its wake-up stay |
| An impossible position, length, unused byte, or a request that does not belong to the frame, put into the row with a right sum | the root in the image, `hvc #6` with 0 | `wall.damaged`, with `frame` as the message |
| Another **value**, put into the row with a right sum | nobody | the call goes on with that value. The same holds for memory rows today: an actor can forge its own calls, and hurts only itself. With a key, the seal ends this for both kinds, for everybody who does not have the key |

Image and layout must both fit. Two builds with the same layout can differ in what the code does, so the image number decides first. The layout number is a second check, never a replacement, and it is only as good as the description behind it. **Ran:** the second test build has its two variables in each other's places. Both are whole numbers. A description without names gave both builds the same number, and a frame forged to be the other build's gave a wrong total without an error. With the names in it the numbers differ, and the same forged frame is refused and stays.

## The seal

Both kinds of row are sealed in the same way when the server has a key: [seal.md](seal.md). The format word is then `6 | kind << 16`, and 40 bytes take the place of the sum. A seal shows that a server wrote the row. It does not show that the program offered a right frame.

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

The test actor holds a split function: a loop with a total, two rounds that each write and then wait. After it, code that is not split writes the total, so one call uses both kinds. The split function is not in this repository. `FRAME_PROGRAM` names the folder that holds it; without it the tests of this page say `skipped: no frame program` and do not count as passed.

- `run.py split frames`: the server is stopped at every moment and again after each restart, with split calls beside an unsplit one. Every story must get the same verdict in both kinds, so the stand-in gives calls the same numbers in both. `split-notx` and `frames-notx` are the controls that must fail, in the same stories.
- `faults.py`: `a split call is saved as a frame`, `a changed frame is refused`, `a frame of another build is refused by name`, `a request that is too large takes its frame along`, `a frame has a seal too`. The second build keeps the same variables in each other's places: read wrongly, a frame gives a wrong total and no error.

- `faults.py`, with a call split by hand that is in this repository (`hand` in `guest.c`), so these are never skipped: `a statement is a stop for a frame` stops the server at every moment of a call with two writes, a wrong statement and a wait. `a frame belongs to one request` goes on with another statement first, and puts another request between the offer and its own.
- The Blood actor is a second program that is not in this repository (`ORDER_PROGRAM`). `run.py order order-frames` runs the calls of `normal` with it, as memory and with frames, and compares every story.
- `split.py`, on Rivet's engine: the server of a waiting split call is killed or told to leave, another one finishes it.

## Setting

`FROZEN_FRAMES`, 0 or 1, default 0: whether offered frames are used when saving. Reading does not depend on it, so it can be switched back while calls are saved.
