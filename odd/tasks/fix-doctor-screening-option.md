# Fix Doctor Screening Option Merge

## Objective

Correct the Doctor CLI so a valid professional-campaign JSON containing `screening_opt_in` does not collide with the optional `--screening` flag, while preserving the existing default and explicit opt-in behavior.

## Scope

- `backend/src/rtb/doctor/__main__.py`
- `backend/tests/test_doctor.py`

## Required behavior

- JSON `screening_opt_in: false` with no CLI flag remains false and does not raise.
- Omitted JSON field with no CLI flag keeps the existing false default.
- Omitted JSON field with `--screening` becomes true.
- JSON `screening_opt_in: false` with explicit `--screening` follows one documented, tested rule rather than producing duplicate-keyword failure.
- Malformed inputs fail before profile capture or database mutation.

## Tasks

- [x] Add regression tests that reproduce the duplicate-keyword failure and pin merge semantics.
- [x] Implement the smallest general CLI merge correction.
- [x] Run focused Doctor tests and independent verification.
- [x] Record review/delivery state; operator explicitly authorized commit and push.

## Delivery evidence

- Commit: `4687d479` (`fix(doctor): merge screening option safely`)
- Branch: `fix/doctor-screening-option`
- Remote: `origin/fix/doctor-screening-option`

## Verification evidence

- Strict RED: three production-shaped cases reproduced the duplicate-keyword `TypeError`.
- Final Doctor module: 25 passed.
- Related professional capture service: 9 passed.
- Scoped Ruff: passed.
- `git diff --check`: passed.
- Independent correction re-verification: CLEAN.
- Known non-blocking warning: existing Starlette/httpx deprecation warning.
