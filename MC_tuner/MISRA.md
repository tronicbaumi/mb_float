# MISRA C screening

**This is not a compliance statement.** Screening tool: Cppcheck 2.22 with its `misra` addon, which checks part of
**MISRA C:2012** (no MISRA C:2025, not all rules). Screened: hand-written firmware only (`fw_template`, `mb_float.X/mcf`,
`mb_float.X/secure/secure_gate.c`, `bootloader.X/secure/secure_boot.c`) in the default, secured, Hall, encoder,
single-shunt and music configurations. Not changed and not covered here: Monocypher (third party) and the Microchip code
(`mcc_generated_files`, `mdfu`).

## Findings that remain, with the reason

| Rule | What | Reason |
|---|---|---|
| 2.5 | unused macro | configuration headers carry values for every motor, board and option; a build uses a part of them |
| 5.5, 5.8 | `sin`, `cos`, `div` as structure members | members, not external identifiers; X2Cscope and the tuner read them by these names |
| 7.3 | lower case suffix `l` | checker error: the reported lines have no literal suffix |
| 8.6 | `TRAPS_halt_on_error` defined twice | intended: replaces the generated (weak) trap handler |
| 8.7 | could have internal linkage | called from another file or interrupt vector, or read by name with X2Cscope |
| 9.3 | array partly initialised | checker run uses dummy key headers; the generated key headers fill the arrays |
| 10.8, 12.1 | `MCF_MOTOR_CFG_INIT` | constant expressions in a static initialiser (no temporaries possible) |
| 11.4, 11.5 | integer / `void *` to pointer | fixed flash and device ID addresses, raw bytes for the hash |
| 17.2 | recursion | `mcf_test.c`: deliberate stack overflow test |
| 17.3 | implicit declaration | checker error: compiler built-ins (`__builtin_fabsf`, `__builtin_sqrtf`), inline `nop` |
| 20.1 | `#include` in the middle of a file | the song table needs the types declared before it |

A compliant project would additionally need a checker for MISRA C:2025, a full rule set, approved deviations and a
compliance record (MISRA Compliance:2020).

## Keeping it clean

Braces on every `if` / loop body, a final `else` after `else if`, one return per function, one declarator per declaration,
no `++` inside a larger expression, parentheses around mixed operators.
