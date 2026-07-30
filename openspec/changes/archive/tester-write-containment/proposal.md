# Proposal: Refuse a Junctioned Terminal Before Writing Into Its Tree

## Intent

`guard.approve()` validates the terminal path **lexically** only. That
is deliberate and documented: a registered terminal may legitimately be
uninstalled, so there is no path to `stat`. The consequence is that a
Windows directory junction under the research prefix, pointing at a demo
or live terminal, satisfies `approve()` — and junctions need no
elevation.

The one filesystem-resolving boundary check lived in
`process.launch()`, at **spawn** time. But two paths write into the
terminal's tree BEFORE `launch()` is ever called:

- `run_backtest()` writes the per-run `.set` file into
  `<terminal>/MQL5/Profiles/Tester/`.
- `rtb.flow.adapters._stage_ex5_for_backtest()` stages a temporary
  `.ex5` under `<terminal>/MQL5/Experts/rtb-generation/`.

So the spawn was correctly refused while the **writes had already
landed** in a tree that is not the research one.

## How the gap survived review

The comment above the write path read: "Same computation
`process.launch()` performs internally at spawn time — both this module
and `process.py` independently agree on where the terminal actually
lives."

That was true. It copied the **computation** and not the **refusal**
that follows it three lines later in `launch()`. A reader checking
whether the module agreed with `process.py` would confirm that it did.

`rtb.flow.adapters.make_real_compile_fn` already performed a realpath
containment check for its own staging root, which made the omission an
asymmetry inside one module rather than a uniform absence.

## Change

Both write paths re-check the realpath against the research prefix
before their first write, refusing with `GuardRefusal` /
`GenerationConfigError`. Placed before the first `mkdir()`, so a
rejected target leaves nothing behind rather than a half-created
directory tree.

The staging path needed it for a second reason. Its existing containment
check proves the staged directory sits inside `experts_staging_root` —
which is **derived from** the terminal directory. If a junction
redirects that directory, the whole staging root moves with it and the
check still passes, relative to the redirected root. Necessary, but not
sufficient on its own.

## The `ApprovedTarget` decision

The token now REMEMBERS the `research_prefix` it was validated against,
instead of validating with it and discarding it.

Without that, the downstream checks had two bad options: assume
`DEFAULT_RESEARCH_PREFIX` — wrong for any caller approved against
another, which is every test and any non-default deployment, and which
broke nine adapter tests when tried — or thread the prefix through call
chains with no interest in it.

It also makes the check **uncontradictable by a caller's argument**:
`run_backtest` takes a `research_prefix` parameter for `launch()`, and
the containment check deliberately ignores it in favour of the boundary
the token was actually approved against.

None of the token's existing guarantees change. `_validate()` still runs
on construction, `__setattr__`/`__delattr__` still refuse
post-construction mutation, and the stored prefix is the same value
`_validate()` was called with — so it cannot disagree with the
validation that actually ran.

## Verification

- 3950 backend tests pass, `ruff check .` clean.
- Tested with a **real directory junction** (`mklink /J`), because
  nothing else reproduces the actual condition: a path that passes the
  lexical check and resolves elsewhere. Passing a mismatched
  `research_prefix` argument does NOT reproduce it, precisely because
  the check reads the token's own boundary.
- The junction test asserts **no file reached the junction's target** —
  not merely that the spawn was refused — and skips cleanly where
  junctions are unavailable rather than passing silently.
- A companion test pins that an in-prefix terminal still writes and
  runs, so the guard cannot pass by refusing everything.

## Note on `__slots__`

`ApprovedTarget` declares `__slots__`, so the new attribute had to be
added there too. Missing it does not fail quietly: every construction
raises `AttributeError` (225 test failures when first attempted). Worth
recording, because the class's own docstring notes that `__slots__`
alone does not make the token immutable — which invites reading the
tuple as documentation rather than as a functional requirement.
