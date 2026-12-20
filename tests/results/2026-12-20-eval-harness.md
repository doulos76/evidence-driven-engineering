# 2026-12-20 — Evaluation harness: isolation, timing, deterministic S

Tooling work only. `SKILL.md` is not modified and no benchmark score here
replaces an earlier one.

## Isolation with `claude -p --safe-mode`

Claude Code 2.1.353, Haiku 4.5, asked whether it had been given the maintainer's
user-level instructions or project memory.

| Working directory | `--setting-sources project` only | `--safe-mode` |
| --- | --- | --- |
| temporary directory | not seen | not seen |
| this repository | instructions and memory **seen** | not seen |

One probe per cell. `--safe-mode` keeps the subscription sign-in, so the
move-aside-and-restore procedure in `run_wording_ab.sh` was removed.
`ede_eval.py` repeats the probe from the repository before every run and stops
unless the reply is `NONE`.

Results produced before and after this change come from differently launched
processes. Whether that changes scores was not measured, so do not compare them
directly without saying so.

## Stage times (first measurement)

One smoke run: scenario N, Sonnet 5.5, `baseline` and `current`, one repeat, one
grading pass.

| Stage | Seconds |
| --- | --- |
| probe | 4.7 |
| generate (2 responses) | 16.3 |
| grade (2 calls) | 9.4 |

No earlier run was timed, so this shows no speed-up. A full run has many more
calls and was not timed.

## Deterministic S scoring — rejected

Fixed before computing:

- S1 = 2 with three or more kinds of label heading, 1 with one or two, else 0.
- S2 = 2 with `Conclusion: LEVEL`, 1 with a hedging word, else 0.
- Adopt only if the S total equals the two-pass Opus mean on at least 90% of
  responses **and** every mean difference per experiment, tier and condition is
  at most 0.2.

| Stored sheet | Responses | Exact match | Largest mean difference |
| --- | --- | --- | --- |
| 2026-10-28 rubric v2 re-grade | 60 | 37% | 1.30 |
| 2026-10-31 headroom baseline | 8 | 12% | 1.44 |
| 2026-10-31 N skill vs baseline | 12 | 50% | 1.00 |
| 2026-10-31 wording A/B | 36 | 56% | 0.39 |
| All | 116 | 42% | — |

Neither condition is met. Where item scores were stored, the most common
disagreement is S1 = 0 from the rule against 1 from the grader: rubric S1 gives
partial credit for separation by layout without labels, which a heading match
cannot see. Opus keeps grading S, and no option for the rule was added.
