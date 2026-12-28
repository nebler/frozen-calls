# What one call could leave in the processor for the next

All calls of a server process use the same virtual processor, one after the other. Memory and the registers that the wall knows are put back before each call. This page goes through the rest: what else a program could write, and whether the next call would find it.

**Most of this is a review at the desk, not a measurement.** It says what ARM's architecture and Apple's headers allow. Where Apple's hypervisor may refuse an access, the table says so. The part `registers` of [tests/hostile](../tests/hostile/README.md) can answer that; it has not run on a Mac yet. Four things have been tried on a real processor, an Apple M4 Pro: translations, one debug register, the keys with the three newer numbers, and memory written around the cache.

**Closed since the first version of this page:** translations, the debug registers, the keys, and the three numbers of newer systems. **Still open, and the most serious: the matrix unit.** What closes them is in `runner/forget.h`, for both walls that use Apple's hypervisor.

A program here runs at the level of an operating system's kernel (EL1). It can try every instruction of that level. An honest program, compiled from Blood or C, uses almost none of them, so everything below needs a program that attacks on purpose.

## The 103 registers that can be read from outside

These are the ones that macOS 11 documents. The wall puts 25 back before every call that doesn't continue in place (`SR` in `runner/wall.c`). The other 78:

| Registers | Can a program write them? | Does it reach the next call? | What putting back would cost |
|---|---|---|---|
| Breakpoints and watchpoints: `DBGBVR0-15`, `DBGBCR0-15`, `DBGWVR0-15`, `DBGWCR0-15` (64) | **Not any more.** Without Apple's setting it could: tried with one of them | No. Before, the next call could have read them | **Closed** with `hv_vcpu_set_trap_debug_reg_accesses`: a program that touches one leaves its computer and has crashed. Nothing for each call |
| `MDSCR_EL1`, debug control | Not any more, by Apple's description of the setting. Not tried | No | Closed by the same setting |
| `MDCCINT_EL1`, debug interrupts | Perhaps. Apple's list for that setting doesn't name it | It could be read. No interrupt is delivered, because they are masked | One register |
| Keys for signed pointers: `APIA`, `APIB`, `APDA`, `APDB`, `APGA`, each `KEYLO` and `KEYHI` (10) | Yes | **Not any more:** they are emptied before every computer. Before, the next call could read them | **Closed.** Ten instructions on the wall's own page, 0.03 µs. From outside the same took 0.37 µs, because the first access to one of them costs 0.26 |
| `MIDR_EL1`, `MPIDR_EL1` (2) | No, they are read-only | No | Nothing |

How long the keys and the three newer numbers take was measured by itself on 2026-12-28 (Apple M4 Pro, mains power, low power mode on, load 1.7): 20,000 turns of an empty program with and without them, the fastest of 15 rounds.

## Registers that newer versions of macOS add

| Registers | Can a program write them? | Does it reach the next call? | What putting back would cost |
|---|---|---|---|
| `ACTLR_EL1`, Apple's own switches (macOS 15) | Unknown. One bit is known to choose a stricter order of memory accesses | It could make the next call slower. The stricter order doesn't make a right program wrong. The other bits are not described | One register |
| `TPIDR2_EL0`, `SCXTNUM_EL0`, `SCXTNUM_EL1` (macOS 15.2) | Yes, if the processor has them | **Not any more**, on macOS 15.2 and later: they are put back. An older macOS has no name for them, and there they stay | **Closed** from outside, 0.03 µs for the three |
| `SMCR_EL1`, `SMPRI_EL1`, control of the matrix unit (macOS 15.2) | Yes, on a processor with the unit | They could be read, and they set the unit's vector length for a later program that uses it | Two registers |
| `ID_AA64*`, identity (11, and 2 more for the matrix unit) | No, they are read-only | No | Nothing |

## What is no register on those lists

| What | Can a program change it? | Does it reach the next call? | What putting back would cost |
|---|---|---|---|
| **Translations of memory** | Yes, with page tables of its own | **It did, on a real Mac.** Fixed: `runner/forget.h` | About 0.85 µs each time a computer is started ([computer.md](computer.md)) |
| **The matrix unit's mode and contents** (`SVCR`, `ZA`, `ZT0`, the wide vectors) | Yes. The wall switches the unit off again in `CPACR_EL1`, but that only blocks access: what it holds stays | Probably, and this is the most serious open row. A program that turns the unit on again would read what an earlier one left. And if the unit's vector mode stays on, many ordinary vector instructions are illegal, so **an honest next call could crash** | `hv_vcpu_set_sme_state` with both parts off (macOS 15.2). Its time is not measured. It could be limited to calls after which `hv_vcpu_get_sme_state` says that something is on |
| The virtual timer: `CNTV_CTL`, `CNTV_CVAL` | Yes | No, both are among the 25. Its mask in the hypervisor is taken off when it rang | Done |
| The physical timer: `CNTP_CTL`, `CNTP_CVAL` | Unknown. Apple offers them from outside only with an interrupt controller, which the wall doesn't make | If they can be written, they could be read | Unknown. Not possible from outside today |
| Traps for floating point | Yes: `FPCR` and `FPSR` | No, both are put back with the general registers | Done |
| The context id, `CONTEXTIDR_EL1` | Yes | No, it is among the 25 | Done |
| Performance counters: `PMCR`, `PMCCNTR`, `PMEVCNTR` and others | Unknown | If they are there, they could be read. They would also show how long the call before computed | Not possible from outside. The wall's own instructions could do it, if the registers exist |
| Debug claim bits and the debug lock: `DBGCLAIMSET`, `OSLAR`, `OSDLR` | Perhaps | They could carry a few bits | Not on Apple's list. From inside, one instruction each |
| The state bits of the program: masks, `PAN`, `SSBS` and others | Yes | No, the wall sets all of them | Done |
| Records for hardware errors: `DISR_EL1`, `ERRSELR_EL1` | Perhaps | They could carry a few bits | From inside, one instruction each |
| Newer control of translation: `TCR2_EL1`, `PIR_EL1`, `SCTLR2_EL1` | Only on processors that have them. Not known for these | If they are there, they could change what the next call may do with its memory | Not on Apple's list. If they exist, this comes right after the matrix unit |
| Memory written around the cache | It can ask for it: map its own memory as uncached or as a device, or throw lines out of the cache. The hypervisor seems to force the cache all the same: such a page is read as fast as any other | **Tried, and nothing found:** the server saw and cleared every word, and nothing lay under its zeros (part `tables`) | Nothing |
| Apple's own registers | Unknown | Unknown | Unknown |
| Caches, branch predictors, timing | Always | By their nature, yes: this is about guessing from time, not about reading state. Out of scope for this wall | Not examined |

## In which order to close the rest

1. **The matrix unit.** It is the only open row that could harm an honest call.
2. **`ACTLR_EL1` and `MDCCINT_EL1`**, one register each, once it is known whether a program can write them.
3. What can only be reached from inside: performance counters, claim bits, error records.

The part `registers` would find what this page missed, and answer most of the rows that say "unknown". It has not run on a Mac.
