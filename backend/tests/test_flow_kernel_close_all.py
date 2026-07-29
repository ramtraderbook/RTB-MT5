"""Tests for the TRAVERSAL MODEL of `backend/mql5/kernel/TradeManagement.mqh`'s
`Trade_CloseAllOwn()` (SDD change `flow-kernel-ticket-accessor`).

IMPORTANT -- what this file actually proves: `TradeManagement.mqh` is MQL5
and is never compiled or executed anywhere in this repository (there is no
MetaEditor/MT5 terminal in this CI environment), so this suite cannot call
the real kernel function. `_mirror_close_all_own()` below is a
hand-transcribed pure-Python mirror of ONLY `Trade_CloseAllOwn()`'s
collect-then-close TRAVERSAL and its RETURN-VALUE DERIVATION -- the
snapshot-by-ticket phase, the single-pass close phase, the
continue-on-failure behaviour, and the post-pass ownership-recount that the
return value is computed from -- never of the real MT5 position book, the
real `CTrade` object, or the real server round-trip. It is a model of the
traversal and derivation shape, not a test of the compiled kernel. If a
future change edits `Trade_CloseAllOwn()`'s traversal or return-value
derivation without updating this mirror to match, this suite silently stops
proving anything real about the kernel -- `TestMirrorMatchesAuditedSource`
below exists to catch that drift as cheaply as possible by pinning the exact
source substrings the mirror models; keep both in sync.

Real behaviour of the compiled kernel is verified only via the gated
real-terminal E2E path (see `docs/ROADMAP.md`), never by this file.

Out of scope, explicitly: `_mirror_close_all_own()` models no log channel
at all. It returns only `(closed_count, trade_calls)` -- the traversal's
attempt list and the derived closed count. Nothing in this file asserts
anything about `Signal_Log` calls; that a failed close attempt produces a
`Signal_Log` write is true by construction of `Trade_CloseOwn()` (not
modeled here), but it is an inference the reader must make from the source,
not a property this suite proves.

Covers spec `flow-kernel-trade-surface` requirements 1-3 (change
`flow-kernel-ticket-accessor`): bulk close targets only own positions,
continue-on-failure with the return value derived from a post-pass
ownership recount (never a per-attempt success tally), and a clean no-op
when there is nothing to close.

## Return-value derivation (revised)

`Trade_CloseAllOwn()`'s return value is `own_count - Ownership_CountOwn(ctx)`
(clamped to `>= 0`), evaluated AFTER the close loop -- it counts own
POSITIONS that disappeared across the call, never close ORDERS the server
accepted. This was changed from an earlier derivation (`closed++` on each
`Trade_CloseOwn()` success) because `Trade_ResultIsSuccess()` treats
`TRADE_RETCODE_DONE_PARTIAL` as success, so a partially-filled close used to
increment the old counter while the reduced position kept existing --
letting the caller's documented reversal gate
(`if(Trade_CloseAllOwn(ctx) == had) open opposite;`) fire while exposure
remained open. The recount-based derivation cannot make that mistake: a
surviving position is still counted by `Ownership_CountOwn()`, so the
post-pass count does not drop for it and `closed` comes out lower, which
correctly refuses the reversal gate. See `TestPartialFillIsNotCountedAsClosed`
below for the worked proof, and the kernel doc comment on
`Trade_CloseAllOwn()` for the full three-outcome race analysis.
"""

from __future__ import annotations

from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TRADE_MANAGEMENT_MQH = _REPO_ROOT / "backend" / "mql5" / "kernel" / "TradeManagement.mqh"


def _mirror_close_all_own(
    position_book: list[tuple[int, int, str]],
    *,
    ctx_magic: int,
    ctx_symbol: str,
    book_at_close_time: frozenset[int],
    close_outcomes: dict[int, bool],
    post_pass_book: list[tuple[int, int, str]],
) -> tuple[int, list[int]]:
    """Pure-Python mirror of `Trade_CloseAllOwn()`'s collect-then-close
    traversal AND its post-pass return-value derivation -- see this
    module's docstring for what this is and is not a test of.

    `position_book` stands in for the `PositionsTotal()`/
    `PositionGetTicket(i)` walk order at the moment the SNAPSHOT phase
    runs: a list of `(ticket, magic, symbol)` in walk order. The snapshot
    phase mirrors `Ownership_IsOwn()`'s magic+symbol filter exactly --
    only entries matching both `ctx_magic` and `ctx_symbol` are kept, in
    the SAME order they appear in `position_book` (mirrors the kernel's
    fixed `tickets[]` array, filled by a single forward pass). The
    snapshot's SIZE is `own_count`, the minuend of the return-value
    derivation.

    `book_at_close_time` models `Trade_CloseOwn()`'s OWN
    `Ownership_IsOwn()` re-check at close time: a snapshot ticket absent
    from this set has "vanished" (already closed by something else)
    between snapshot and close, so the real kernel's `Trade_CloseOwn()`
    returns `false` WITHOUT ever calling `CTrade.PositionClose()` --
    fail-closed, no order sent. Such a ticket is therefore never appended
    to `trade_calls` below.

    `close_outcomes` gives the simulated server-confirmed retcode result
    (`Trade_ResultIsSuccess()`) for every ticket that DOES survive the
    re-check and gets a real `CTrade.PositionClose()` attempt; a ticket
    missing from this dict defaults to `False`. This value drives only
    `trade_calls` bookkeeping in this mirror -- it is NOT summed into the
    returned count, exactly as the real kernel no longer sums it.

    `post_pass_book` is the position book AFTER the entire close loop has
    run -- the ground truth the kernel's own `Ownership_CountOwn(ctx)`
    recount would observe. It is supplied explicitly (never derived from
    `close_outcomes`) because a retcode "success" does not imply the
    position is gone (`TRADE_RETCODE_DONE_PARTIAL`), and a position can
    disappear for a reason unrelated to a successful close in this call
    (an external actor, or a vanished-before-close ticket that was
    already closed by something else).

    Returns `(closed_count, trade_calls)`:
    - `closed_count` mirrors `Trade_CloseAllOwn()`'s own `int` return --
      `own_count` (the pre-call snapshot size) minus the count of own
      positions present in `post_pass_book`, clamped to `>= 0`.
    - `trade_calls` is the ORDERED list of tickets for which a real
      `CTrade.PositionClose()` was attempted -- this is what "zero
      CTrade calls" is measured against for the clean no-op scenario,
      and what the continue-on-failure scenario checks for completeness
      (every own ticket gets an attempt, even after an earlier one
      failed).
    """
    snapshot = [
        ticket
        for (ticket, magic, symbol) in position_book
        if magic == ctx_magic and symbol == ctx_symbol
    ]
    own_count = len(snapshot)

    trade_calls: list[int] = []
    for ticket in snapshot:
        if ticket not in book_at_close_time:
            # Ownership_IsOwn()'s PositionSelectByTicket fails for a
            # vanished ticket -> Trade_CloseOwn() fail-closed-skips
            # before any CTrade call.
            continue
        trade_calls.append(ticket)
        # The retcode outcome is read here in the real kernel (and would
        # drive Signal_Log on failure) but is deliberately NOT summed
        # into the returned count -- see module docstring.
        close_outcomes.get(ticket, False)

    remaining_own = sum(
        1
        for (ticket, magic, symbol) in post_pass_book
        if magic == ctx_magic and symbol == ctx_symbol
    )
    closed = own_count - remaining_own
    if closed < 0:
        closed = 0
    return closed, trade_calls


class TestBulkCloseTargetsOnlyOwnPositions:
    """Spec req 1: MUST close only positions where Ownership_IsOwn(ctx,
    ticket) is true; MUST NOT touch a foreign position."""

    def test_two_own_one_foreign_returns_two(self) -> None:
        position_book = [
            (1, 100, "EURUSD"),  # own
            (2, 999, "EURUSD"),  # foreign magic
            (3, 100, "EURUSD"),  # own
        ]
        closed, trade_calls = _mirror_close_all_own(
            position_book,
            ctx_magic=100,
            ctx_symbol="EURUSD",
            book_at_close_time=frozenset({1, 2, 3}),
            close_outcomes={1: True, 3: True},
            post_pass_book=[(2, 999, "EURUSD")],  # both own fully closed; foreign untouched
        )

        assert closed == 2
        assert trade_calls == [1, 3]
        assert 2 not in trade_calls  # foreign position never attempted

    def test_foreign_symbol_is_excluded_even_with_matching_magic(self) -> None:
        position_book = [
            (1, 100, "EURUSD"),  # own
            (2, 100, "GBPUSD"),  # same magic, different symbol -- foreign
        ]
        closed, trade_calls = _mirror_close_all_own(
            position_book,
            ctx_magic=100,
            ctx_symbol="EURUSD",
            book_at_close_time=frozenset({1, 2}),
            close_outcomes={1: True, 2: True},
            post_pass_book=[(2, 100, "GBPUSD")],  # own closed fully; foreign untouched
        )

        assert closed == 1
        assert trade_calls == [1]


class TestContinueOnFailureWithExactClosedCount:
    """Spec req 2: MUST attempt every own position even after an earlier
    failure; MUST return the count of own positions that actually
    disappeared, derived from a post-pass ownership recount -- never a
    per-attempt success tally, and never the attempted count."""

    def test_all_succeed_returns_full_count(self) -> None:
        position_book = [(1, 100, "EURUSD"), (2, 100, "EURUSD"), (3, 100, "EURUSD")]
        own_count_before_call = sum(
            1 for (_, magic, symbol) in position_book if magic == 100 and symbol == "EURUSD"
        )

        closed, trade_calls = _mirror_close_all_own(
            position_book,
            ctx_magic=100,
            ctx_symbol="EURUSD",
            book_at_close_time=frozenset({1, 2, 3}),
            close_outcomes={1: True, 2: True, 3: True},
            post_pass_book=[],  # all three fully closed -- none remain
        )

        assert closed == 3
        assert closed == own_count_before_call
        assert trade_calls == [1, 2, 3]

    def test_one_of_three_fails_mid_loop_still_attempts_the_rest(self) -> None:
        position_book = [(1, 100, "EURUSD"), (2, 100, "EURUSD"), (3, 100, "EURUSD")]

        closed, trade_calls = _mirror_close_all_own(
            position_book,
            ctx_magic=100,
            ctx_symbol="EURUSD",
            book_at_close_time=frozenset({1, 2, 3}),
            close_outcomes={1: True, 2: False, 3: True},
            # Ticket 2's close failed outright (non-success retcode) and
            # the position is untouched -- it survives in the book.
            post_pass_book=[(2, 100, "EURUSD")],
        )

        # Neither the attempted count (3) nor zero -- the count of
        # positions that actually disappeared, with the failure in the
        # middle of the pass leaving exactly one behind.
        assert closed == 2
        assert closed != 3
        assert closed != 0
        # Every own ticket was still attempted, including the two after
        # (and despite) the failure at ticket 2.
        assert trade_calls == [1, 2, 3]

    def test_snapshot_ordering_matches_the_walk_order(self) -> None:
        # PositionGetTicket(i) walk order, not ticket numeric order or
        # any other reordering -- the fixed snapshot array is filled by
        # one forward pass over PositionsTotal().
        position_book = [(30, 100, "EURUSD"), (10, 100, "EURUSD"), (20, 100, "EURUSD")]

        _, trade_calls = _mirror_close_all_own(
            position_book,
            ctx_magic=100,
            ctx_symbol="EURUSD",
            book_at_close_time=frozenset({10, 20, 30}),
            close_outcomes={10: True, 20: True, 30: True},
            post_pass_book=[],
        )

        assert trade_calls == [30, 10, 20]


class TestPartialFillIsNotCountedAsClosed:
    """The defect this revision fixes, proven directly: a close that
    reports a SUCCESS retcode (Trade_ResultIsSuccess() treats
    TRADE_RETCODE_DONE_PARTIAL as success) but leaves a REDUCED position
    surviving in the book MUST NOT be counted. The old derivation
    (`closed++` on `Trade_CloseOwn()` returning true) would have counted
    it; the post-pass recount derivation does not, because the surviving
    position is still present when `Ownership_CountOwn(ctx)` re-walks the
    book."""

    def test_reported_success_with_surviving_position_is_not_counted(self) -> None:
        position_book = [(1, 100, "EURUSD")]

        closed, trade_calls = _mirror_close_all_own(
            position_book,
            ctx_magic=100,
            ctx_symbol="EURUSD",
            book_at_close_time=frozenset({1}),
            close_outcomes={1: True},  # retcode reports success (e.g. DONE_PARTIAL)
            post_pass_book=[(1, 100, "EURUSD")],  # but the position survives, reduced
        )

        # The old derivation summed close_outcomes and would have
        # returned 1 here -- exactly the trap this revision closes. The
        # recount-based derivation sees the position still present and
        # correctly reports 0: the caller's `== had` reversal gate stays
        # refused.
        assert closed == 0
        assert trade_calls == [1]  # the close WAS attempted; it just did not finish the job

    def test_one_partial_one_full_close_counts_only_the_full_close(self) -> None:
        position_book = [(1, 100, "EURUSD"), (2, 100, "EURUSD")]

        closed, trade_calls = _mirror_close_all_own(
            position_book,
            ctx_magic=100,
            ctx_symbol="EURUSD",
            book_at_close_time=frozenset({1, 2}),
            close_outcomes={1: True, 2: True},  # both report success
            post_pass_book=[(1, 100, "EURUSD")],  # ticket 1 partially filled and survives
        )

        assert closed == 1
        assert trade_calls == [1, 2]


class TestNoOwnPositionsIsACleanNoOp:
    """Spec req 3: returns 0 and zero CTrade calls when
    Ownership_CountOwn(ctx) == 0. (This mirror models no log channel,
    so it makes no claim about Signal_Log; see the module docstring.)"""

    def test_empty_position_book_returns_zero_with_no_calls(self) -> None:
        closed, trade_calls = _mirror_close_all_own(
            [],
            ctx_magic=100,
            ctx_symbol="EURUSD",
            book_at_close_time=frozenset(),
            close_outcomes={},
            post_pass_book=[],
        )

        assert closed == 0
        assert trade_calls == []

    def test_only_foreign_positions_returns_zero_with_no_calls(self) -> None:
        position_book = [(1, 999, "EURUSD"), (2, 100, "GBPUSD")]

        closed, trade_calls = _mirror_close_all_own(
            position_book,
            ctx_magic=100,
            ctx_symbol="EURUSD",
            book_at_close_time=frozenset({1, 2}),
            close_outcomes={1: True, 2: True},
            post_pass_book=position_book,  # nothing own to close -- book is untouched
        )

        assert closed == 0
        assert trade_calls == []  # zero CTrade calls -- no own ticket was ever snapshotted


class TestVanishedTicketBetweenSnapshotAndClose:
    """A ticket that vanishes between the snapshot and close phases
    (already closed by something else in the meantime) is skipped by
    `Trade_CloseOwn()`'s own `Ownership_IsOwn()` re-check -- no order is
    ever sent for it. Under the recount-based derivation this is the
    SAME race as "an external actor closes an own position during the
    pass" (see the kernel doc comment): the position is genuinely gone,
    so it IS reflected in the returned count even though this call never
    itself attempted to close it -- reversing afterward is correct
    because the account genuinely is flatter than before."""

    def test_vanished_ticket_is_not_attempted_but_is_still_counted(self) -> None:
        position_book = [(1, 100, "EURUSD")]

        closed, trade_calls = _mirror_close_all_own(
            position_book,
            ctx_magic=100,
            ctx_symbol="EURUSD",
            book_at_close_time=frozenset(),  # ticket 1 vanished before close
            close_outcomes={1: True},  # would have succeeded, had it survived to be attempted
            post_pass_book=[],  # already gone -- something else closed it
        )

        assert closed == 1
        assert trade_calls == []  # never attempted -- no CTrade call for a vanished ticket

    def test_one_vanishes_others_are_attempted_and_all_are_counted(self) -> None:
        position_book = [(1, 100, "EURUSD"), (2, 100, "EURUSD"), (3, 100, "EURUSD")]

        closed, trade_calls = _mirror_close_all_own(
            position_book,
            ctx_magic=100,
            ctx_symbol="EURUSD",
            book_at_close_time=frozenset({1, 3}),  # ticket 2 vanished before close
            close_outcomes={1: True, 3: True},
            post_pass_book=[],  # tickets 1 and 3 closed by this call; ticket 2 already gone
        )

        assert closed == 3  # all three own positions are gone, however each got there
        assert trade_calls == [1, 3]  # ticket 2 never became a real CTrade call


class TestMirrorMatchesAuditedSource:
    """Cheap structural drift guard: pins the specific
    `TradeManagement.mqh` source lines this mirror models. If these
    substrings disappear (i.e. the traversal or derivation changed
    shape), this fails loudly instead of the mirror silently going stale
    relative to the real kernel."""

    def test_mqh_file_exists(self) -> None:
        assert _TRADE_MANAGEMENT_MQH.is_file()

    def test_pinned_traversal_lines_present(self) -> None:
        text = _TRADE_MANAGEMENT_MQH.read_text(encoding="utf-8")
        expected_substrings = (
            # Function signature.
            "int Trade_CloseAllOwn(const SStrategyContext &ctx)",
            # Snapshot phase: fixed array sized once (return-value
            # checked), filled by one forward walk mirroring
            # Ownership_CountOwn()'s own walk.
            "if(ArrayResize(tickets, total) < 0)\n      return 0;",
            # The ownership filter alone ("if(!Ownership_IsOwn(ctx,
            # ticket))") also occurs verbatim inside Trade_CloseOwn()'s
            # own re-check (TradeManagement.mqh:110), so a bare
            # single-line pin here would stay green even if the
            # ownership filter were deleted from the SNAPSHOT loop --
            # the one security-relevant line in this list. This pin
            # instead spans the whole snapshot-loop body, from ticket
            # retrieval through the own_count increment, which is long
            # enough to be unique to the snapshot phase and cannot
            # match the Trade_CloseOwn() occurrence.
            "      const ulong ticket = PositionGetTicket(i);\n"
            "      if(ticket == 0)\n"
            "         continue;\n"
            "      if(!Ownership_IsOwn(ctx, ticket))\n"
            "         continue;\n"
            "      tickets[own_count] = ticket;\n"
            "      own_count++;\n",
            # Close phase: one pass over the fixed snapshot, reusing
            # Trade_CloseOwn() per entry, continuing past a failure --
            # the loop no longer sums each call's own return value.
            "for(int j = 0; j < own_count; j++)",
            "Trade_CloseOwn(ctx, tickets[j]);",
            # Return-value derivation: post-pass ownership recount,
            # clamped to >= 0 -- never a per-attempt success tally.
            "int closed = own_count - Ownership_CountOwn(ctx);\n"
            "   if(closed < 0)\n"
            "      closed = 0;\n"
            "   return closed;",
        )
        missing = [s for s in expected_substrings if s not in text]
        assert not missing, (
            "TradeManagement.mqh's Trade_CloseAllOwn() traversal no longer matches what "
            "test_flow_kernel_close_all.py's _mirror_close_all_own() models -- missing "
            f"substring(s): {missing!r}. Update the mirror to match the new traversal, "
            "then update this pinned list."
        )

        # A pin that can match two places is not a pin: assert every
        # substring above occurs EXACTLY ONCE in the file, so a future
        # edit that makes one ambiguous (e.g. duplicating a line
        # elsewhere) fails this test loudly instead of silently
        # degrading into a guard that no longer pins anything.
        ambiguous = {s: text.count(s) for s in expected_substrings if text.count(s) != 1}
        assert not ambiguous, (
            "One or more pinned substrings no longer occur exactly once in "
            "TradeManagement.mqh, so they no longer uniquely identify the line(s) they "
            f"are meant to pin -- occurrence counts: {ambiguous!r}."
        )

    def test_trade_close_all_own_reuses_trade_close_own_never_ctrade_directly(self) -> None:
        # The design's central decision: reuse the existing, already-
        # audited Trade_CloseOwn() per entry -- never a fresh
        # CTrade.PositionClose() call inside Trade_CloseAllOwn() itself.
        text = _TRADE_MANAGEMENT_MQH.read_text(encoding="utf-8")
        start = text.index("int Trade_CloseAllOwn(const SStrategyContext &ctx)")
        body = text[start:]
        assert "Trade_CloseOwn(ctx, tickets[j]);" in body
        assert "PositionClose(" not in body
