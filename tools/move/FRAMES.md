# Payload kind 2: a paused Blood function

`provider-frame.c` is a skeleton: `info` works, `freeze` and `resume` say "not written" and fail. It waits for the answers below.

## Known (read in the scouts' report, not run by us)
- A frame starts with a two-byte position number and two bytes that count padding. Then come the values needed after the wait.
- Two frames of 16 bytes with only integers were saved and continued in a new process of the same program.
- A direct call selects its code by position number, within one build. An indirect call can store a code address and a pointer to captured data.
- The runtime's header around a frame holds addresses (code, environment, queue). They do not survive a restart.
- A released Blood program cannot ask for this split yet.

## Payload format 1, proposed
Number of frames (4 bytes), then from the innermost to the outermost: function number (8), length (4), the frame's bytes. Never the runtime's header. A frame that may hold an address is refused when it is saved.

## Questions
1. How does a program learn, for each frame, which function it belongs to, by a number that is the same in every process of one build?
2. How does it learn which fields are addresses? Without that, "integers only" cannot be checked.
3. What identifies a build? At least: compiler version, position numbers and field layout of every function that can pause. Are these the same for macOS and Linux?
4. Who sets the thread's resume markers in the new process, and to what?
5. How is the answer to the open wait handed in?
6. Does a frame's length follow from its function and position, so that a wrong length can be refused?
