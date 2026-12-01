# Decisions backlog

Findings from the soak and wiring tests (and related work) that need the user's decision before anything is done. Newest
first. Each item says what was found, the options, and what is recommended. Nothing here has been changed without a
decision; work that needed none is in `docs/SOAK_RESULTS.md`.

## Open

### 1. Leftover Rhea test switches in your Windows user environment (2026-12-01)
`XPU2_SESSION_RHEA_PROGRESSIVE=0` and `XPU2_SESSION_RHEA_SPARSE=1` are set for your Windows account. The first makes Rhea
use its older region-by-region fade after a release (slower to show XPU2's whole picture than today's default); the
second turns on the sparse radiance cache. Every Modo you start, and every test harness started from this machine,
inherits them.
- **Recommended:** remove `XPU2_SESSION_RHEA_PROGRESSIVE` (PowerShell, then restart Modo):
  `[Environment]::SetEnvironmentVariable('XPU2_SESSION_RHEA_PROGRESSIVE', $null, 'User')`
- Keep or remove `XPU2_SESSION_RHEA_SPARSE` as you intended it.
- Until then my Rhea measurements force the default path themselves.

### 2. When the 0.6 work goes to main (2026-12-01)
Everything is on MoonLightIPR (pushed). `codex/native-avx-modo` (main) holds released work only, and you said 0.6 is to be
tested before publishing. Options: merge into main at the 0.6 release (as before), or earlier.
- **Recommended:** at the 0.6 release, after your testing of the 0.6 test kit.
