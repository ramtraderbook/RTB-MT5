"""Tests for the TRAVERSAL MODEL of `backend/mql5/kernel/TradeManagement.mqh`'s
`Trade_CloseAllOwn()` (SDD change `flow-kernel-ticket-accessor`).

IMPORTANT -- what this file actually proves: `TradeManagement.mqh` is MQL5
and is never compiled or executed anywhere in this repository (there is no
MetaEditor/MT5 terminal in this CI environment), so this suite cannot call
the real kernel function. `_mirror_close_all_own()` below is a
hand-transcribed pure-Python mirror of ONLY `Trade_CloseAllOwn()`'s
collect-then-close TRAVERSAL -- the snapshot-by-ticket phase, the
single-pass close phase, the continue-on-failure behaviour, and the
exact-confirmed-count return -- never of the real MT5 position book, the
real `CTrade` object, or the real server round-trip. It is a model of the
traversal shape, not a test of the compiled kernel. If a future change
edits `Trade_CloseAllOwn()`'s traversal (the snapshot walk, the ticket
array, the close loop, or the count) without updating this mirror to
match, this suite silently stops proving anything real about the kernel
-- `TestMirrorMatchesAuditedSource` below exists to catch that drift as
cheaply as possible by pinning the exact source substrings the mirror
models; keep both in sync.

Real behaviour of the compiled kernel is verified only via the gated
real-terminal E2E path (see `docs/ROADMAP.md`), never by this file.

Out of scope, explicitly: `_mirror_close_all_own()` models no log
channel at all. It returns only `(closed_count, trade_calls)` -- the
traversal's attempt list and confirmed-close count. Nothing in this
file asserts anything about `Signal_Log` calls; that a vanished or
never-attempted ticket produces no `Signal_Log` write is true by
construction (no `Trade_CloseOwn()` call means no log call), but it is
an inference the reader must make from the source, not a property this
suite proves.

Covers spec `flow-kernel-trade-surface` requirements 1-3 (change
`flow-kernel-ticket-accessor`): bulk close targets only own positions,
continue-on-failure with the exact confirmed-closed count (never the
attempted count), and a clean no-op when there is nothing to close.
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
) -> tuple[int, list[int]]:
    """Pure-Python mirror of `Trade_CloseAllOwn()`'s collect-then-close
    traversal -- see this module's docstring for what this is and is not
    a test of.

    `position_book` stands in for the `PositionsTotal()`/
    `PositionGetTicket(i)` walk order at the moment the SNAPSHOT phase
    runs: a list of `(ticket, magic, symbol)` in walk order. The snapshot
    phase mirrors `Ownership_IsOwn()`'s magic+symbol filter exactly --
    only entries matching both `ctx_magic` and `ctx_symbol` are kept, in
    the SAME order they appear in `position_book` (mirrors the kernel's
    fixed `tickets[]` array, filled by a single forward pass).

    `book_at_close_time` models `Trade_CloseOwn()`'s OWN
    `Ownership_IsOwn()` re-check at close time: a snapshot ticket absent
    from this set has "vanished" (already closed by something else)
    between snapshot and close, so the real kernel's `Trade_CloseOwn()`
    returns `false` WITHOUT ever calling `CTrade.PositionClose()` --
    fail-closed, no order sent, not counted. Such a ticket is therefore
    never appended to `trade_calls` below. (This mirror models no log
    channel; see the module docstring.)

    `close_outcomes` gives the simulated server-confirmed result
    (`Trade_ResultIsSuccess()`) for every ticket that DOES survive the
    re-check and gets a real `CTrade.PositionClose()` attempt; a ticket
    missing from this dict defaults to `False` (attempted, not
    confirmed).

    Returns `(closed_count, trade_calls)`:
    - `closed_count` mirrors `Trade_CloseAllOwn()`'s own `int` return --
      the exact count of SERVER-CONFIRMED closes only.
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

    closed = 0
    trade_calls: list[int] = []
    for ticket in snapshot:
        if ticket not in book_at_close_time:
            # Ownership_IsOwn()'s PositionSelectByTicket fails for a
            # vanished ticket -> Trade_CloseOwn() fail-closed-skips
            # before any CTrade call.
            continue
        trade_calls.append(ticket)
        if close_outcomes.get(ticket, False):
            closed += 1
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
        )

        assert closed == 1
        assert trade_calls == [1]


class TestContinueOnFailureWithExactClosedCount:
    """Spec req 2: MUST attempt every own position even after an earlier
    failure; MUST return the exact count confirmed closed, never the
    attempted count."""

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
        )

        # Neither the attempted count (3) nor zero -- the exact
        # confirmed count, with the failure in the middle of the pass.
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
        )

        assert trade_calls == [30, 10, 20]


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
        )

        assert closed == 0
        assert trade_calls == []  # zero CTrade calls -- no own ticket was ever snapshotted


class TestVanishedTicketBetweenSnapshotAndClose:
    """Design's stated fail-closed residual: a ticket that vanishes
    between the snapshot and close phases (already closed by something
    else in the meantime) is skipped by `Trade_CloseOwn()`'s own
    `Ownership_IsOwn()` re-check -- fail-closed, no order, not counted.
    (This mirror models no log channel; see the module docstring.)"""

    def test_vanished_ticket_is_skipped_not_counted_no_call(self) -> None:
        position_book = [(1, 100, "EURUSD")]

        closed, trade_calls = _mirror_close_all_own(
            position_book,
            ctx_magic=100,
            ctx_symbol="EURUSD",
            book_at_close_time=frozenset(),  # ticket 1 vanished before close
            close_outcomes={1: True},  # would have succeeded, had it survived
        )

        assert closed == 0
        assert trade_calls == []

    def test_one_vanishes_others_still_attempted_and_counted(self) -> None:
        position_book = [(1, 100, "EURUSD"), (2, 100, "EURUSD"), (3, 100, "EURUSD")]

        closed, trade_calls = _mirror_close_all_own(
            position_book,
            ctx_magic=100,
            ctx_symbol="EURUSD",
            book_at_close_time=frozenset({1, 3}),  # ticket 2 vanished before close
            close_outcomes={1: True, 3: True},
        )

        assert closed == 2
        assert trade_calls == [1, 3]  # ticket 2 never became a real CTrade call


class TestMirrorMatchesAuditedSource:
    """Cheap structural drift guard: pins the specific
    `TradeManagement.mqh` source lines this mirror models. If these
    substrings disappear (i.e. the traversal changed shape), this fails
    loudly instead of the mirror silently going stale relative to the
    real kernel."""

    def test_mqh_file_exists(self) -> None:
        assert _TRADE_MANAGEMENT_MQH.is_file()

    def test_pinned_traversal_lines_present(self) -> None:
        text = _TRADE_MANAGEMENT_MQH.read_text(encoding="utf-8")
        expected_substrings = (
            # Function signature.
            "int Trade_CloseAllOwn(const SStrategyContext &ctx)",
            # Snapshot phase: fixed array sized once, filled by one
            # forward walk mirroring Ownership_CountOwn()'s own walk.
            "ArrayResize(tickets, total);",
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
            # Trade_CloseOwn() per entry, continuing past a failure.
            "for(int j = 0; j < own_count; j++)",
            "if(Trade_CloseOwn(ctx, tickets[j]))",
            "closed++;",
            "return closed;",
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
        assert "Trade_CloseOwn(ctx, tickets[j])" in body
        assert "PositionClose(" not in body
