# What one call could leave in the processor for the next

All calls of a server process use the same virtual processor, one after the other. Memory and the registers that the wall knows are put back before each call. This page goes through the rest: what else a program could write, and whether the next call would find it.

**This is a review at the desk, not a measurement.** It says what ARM's architecture and Apple's headers allow. Where Apple's hypervisor may refuse an access, the table says so. The part `registers` of [tests/hostile](../tests/hostile/README.md) can answer that; it has not run on a Mac yet. Only the translations have been tried on a real processor.

A program here runs at the level of an operating system's kernel (EL1). It can try every instruction of that level. An honest program, compiled from Blood or C, uses almost none of them, so everything below needs a program that attacks on purpose.

## The 103 registers that can be read from outside

These are the ones that macOS 11 documents. The wall puts 25 back before every call that doesn't continue in place (`SR` in `runner/wall.c`). The other 78:

| Registers | Can a program write them? | Does it reach the next call? | What putting back would cost |
|---|---|---|---|
| Breakpoints and watchpoints: `DBGBVR0-15`, `DBGBCR0-15`, `DBGWVR0-15`, `DBGWCR0-15` (64) | Yes, unless the hypervisor traps it | The next call could read them, so they can carry data from one call to another. They don't fire: that needs debug exceptions to be allowed, and every call starts with them masked | Nothing for each call with `hv_vcpu_set_trap_debug_reg_accesses`: a program that touches them then leaves and counts as crashed. Writing 64 values each time: at most 0.4 µs |
| `MDSCR_EL1`, debug control | Yes, unless trapped | As above. It also holds the switch for single steps, which the same mask holds back | Covered by the same setting |
| `MDCCINT_EL1`, debug interrupts | Perhaps. Apple's list for that setting doesn't name it | It could be read. No interrupt is delivered, because they are masked | One register |
| Keys for signed pointers: `APIA`, `APIB`, `APDA`, `APDB`, `APGA`, each `KEYLO` and `KEYHI` (10) | Yes | The next call could read them. They don't change how it runs: signing is off in `SCTLR_EL1`, which is put back. Only `PACGA`, which our programs don't use, would give another result | Ten registers, less than 0.1 µs |
| `MIDR_EL1`, `MPIDR_EL1` (2) | No, they are read-only | No | Nothing |

"At most" comes from an earlier measurement: putting 35 general, 32 vector and 25 system registers into the processor, together with the memory, took 0.8 µs ([computer.md](computer.md)), so one register takes less than 9 ns.

## Registers that newer versions of macOS add

| Registers | Can a program write them? | Does it reach the next call? | What putting back would cost |
|---|---|---|---|
| `ACTLR_EL1`, Apple's own switches (macOS 15) | Unknown. One bit is known to choose a stricter order of memory accesses | It could make the next call slower. The stricter order doesn't make a right program wrong. The other bits are not described | One register |
| `TPIDR2_EL0`, `SCXTNUM_EL0`, `SCXTNUM_EL1` (macOS 15.2) | Yes, if the processor has them | They could be read, and carry three numbers | Three registers |
| `SMCR_EL1`, `SMPRI_EL1`, control of the matrix unit (macOS 15.2) | Yes, on a processor with the unit | They could be read, and they set the unit's vector length for a later program that uses it | Two registers |
| `ID_AA64*`, identity (11, and 2 more for the matrix unit) | No, they are read-only | No | Nothing |

## What is no register on those lists

| What | Can a program change it? | Does it reach the next call? | What putting back would cost |
|---|---|---|---|
| **Translations of memory** | Yes, with page tables of its own | **It did, on a real Mac.** Fixed: `forget` in `runner/wall.c` | About 0.85 µs each time a computer is started ([computer.md](computer.md)) |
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
| Memory written around the cache | A program can map its own memory as uncached and write there, while the server still has the old contents in its cache | Unknown. If the hypervisor doesn't force cached access, the server could take a changed page for an unchanged one and not clear it | Not known. This can be tried without any special register, in the part `tables` |
| Apple's own registers | Unknown | Unknown | Unknown |
| Caches, branch predictors, timing | Always | By their nature, yes: this is about guessing from time, not about reading state. Out of scope for this wall | Not examined |

## In which order to close them

1. **The matrix unit.** It is the only open row that could harm an honest call.
2. **Memory written around the cache.** Try it first. If it works, it breaks the promise about memory itself.
3. **The debug registers**, with Apple's setting. It costs nothing for each call and closes 65 of the 78.
4. **The ten keys, and the three or four numbers of newer systems.** They only carry data between two programs that both want it.

Then run the part `registers`, which finds what this page missed.
