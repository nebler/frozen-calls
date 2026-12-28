# Every point

A picture of 1,000,000 points. Every point is one call of an actor written in Blood, and every call runs in a tiny computer of its own. The words in the picture are made of calls that go wrong on purpose:

| Word | What those calls do | Points | What the server answers |
|---|---|---|---|
| DIVIDED BY ZERO | divide by zero | 21,200 | `the actor crashed in its own computer` |
| OUT OF MEMORY | ask for memory until there is none | 8,330 | `the actor needed more memory than its computer has` |
| LOOP | compute for ever | 1,450 | `the call used up its computing time`, after 5 ms of it |

![A recorded run: the points appear as the calls are answered, and three words form from the calls that fail](film.gif)

This film is drawn from the recording of one real run and shows it at its own speed ([how it is made](#the-film)). Each of the failing calls costs its own point and nothing else. The colour of a point is what the server answered, not what the page expected.

![The page at the end of a run: the picture, the three words, and the counters of that run](page.png)

The page at the end of one run, in low power mode at a load of 10.2: 9.45 s, slower than the runs measured below.

## Run it

On an Apple Silicon Mac, after `./setup.sh` and `./build.sh`:

```sh
demo/every-point/build.sh
python3 demo/every-point/run.py
```

It opens a page on this machine and draws the points as the answers come, with the counters of this run beside them. Point at the picture to read the answer for one point. `--no-page` does the same without a page. `--side 200` makes a small picture, `--processes` and `--limit` change the number of server processes (4) and the computing time (5 ms).

Every run with a page leaves a recording. `run.py --replay FILE` shows it again at its own speed, with a line on top that says which run it was.

## The film

```sh
python3 demo/every-point/film.py build/every-point/runs/NAME.run.gz
```

[film.py](film.py) makes `film.gif` from a recording in a few seconds, on a Mac and with nothing but Python. Points, times and counters are those of the recording; the script only draws them. Four points make one dot, in their mean colour, and a point without an answer counts as the dark ground. The stripes on the way come from the order in which the points are asked for. The end stays for 4 seconds. A run longer than 8 seconds is shown faster, and the line at the bottom says so.

It is a GIF because GitHub plays one in a README and gives the reader a button to stop it.

The film here was made from `20261228-070505.run.gz` (3.9 MB, so not in this repository; SHA-256 `b90bec01f7fed68773796513fe36d35c9f3358278407b28148f224509775b504`): 1,000,000 points in 6.45 s, 155,124 calls a second, on an M4 Pro on mains power with low power mode on, load 2.8. Every point was right. It is one run, not a measurement; those are [below](#measured).

## What is checked at the end

[picture.py](picture.py) compares all points and says **every point is right** only if all of this holds:

- Every point was answered once. Every point outside the words equals a control that [an ordinary program](control.c) computed.
- The points that failed are exactly the marked ones, each with the reason of its word.
- The actors' databases hold exactly the points that ended well, with the same values.
- There was one virtual machine for each server process, and a fresh computer for each point.
- After every failed point, and after every 64th other, the computer's memory was compared with that of a computer that has just started. It was the same.

`python3 demo/every-point/test_proof.py` changes the records of a good run in 16 ways; each has to be noticed. Three mistakes in the server itself were tried by hand and noticed too: one page that is not put back, a mailbox that is not cleared, and a second virtual machine.

## Measured

On 2026-12-28 on one Mac (Apple M4 Pro, 24 GB, macOS 26.6.1, on battery, low power mode off), five runs one after the other with `--no-page`. Other programs ran beside them, with a load of 7.2 to 8.3.

| | Median | Range |
|---|---|---|
| All 1,000,000 points | 5.0 s | 5.0 to 8.1 s |
| Calls a second, all four server processes together | 199,000 | 123,000 to 200,000 |

The same in every run: 969,020 points equal to the control and none wrong; 21,200 divided by zero, 8,330 out of memory, 1,450 stopped; 1,000,000 fresh computers from 4 virtual machines; memory compared 46,098 times and never different. All five are in [results-2026-12-28.json](results-2026-12-28.json).

The time runs from the first call to the last answer, with the failing points and the memory checks in it. It is more than the 138,000 calls a second in [docs/computer.md](../../docs/computer.md), but the two should not be compared: that was another program, on a Mac in low power mode.

## How it works

The actor is [point.blood](point.blood), written for Rivet's kit. It gets a column and a row, computes how long the Mandelbrot formula takes to leave the circle, writes the result into the actor's database and returns it. The three bugs are in the same function.

The server is this repository's own, with the stand-in for Rivet that the tests use ([rivet.c](../../tests/everypoint/rivet.c)). [feed.c](feed.c) is the caller: each of the four processes has an actor of its own and gets every fourth point, the next when the last is answered. [watch.h](watch.h) counts what the server asks of Apple's hypervisor and changes nothing.

## What it leaves out

- **Rivet's engine and the network.** Through the engine a call takes milliseconds, not microseconds.
- **A real database.** Each process has a stand-in in memory. Saving is off, so these calls would not survive the server.
- **Other machines.** This is one Mac.
- **Attackers.** It shows that mistakes in your own code stay in their call. It is not a proof against somebody who tries to get out ([Known problems](../../README.md#known-problems)).

On Linux for ARM64 the demo runs too, behind the test wall and much more slowly; use `--limit 20` there, because that wall counts some of the system's own work as the call's.
