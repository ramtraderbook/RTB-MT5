"""Host-local MT5 Agent journal rotation reader shared by owned-run consumers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Protocol, runtime_checkable


@runtime_checkable
class JournalAppendReader(Protocol):
    """A started journal's same-spawn logical append stream."""

    @property
    def initial_path(self) -> Path: ...

    def begin(self) -> None: ...

    def read_bytes(self) -> bytes: ...


@dataclass(slots=True)
class RotatingJournal:
    """Read one same-spawn append across MT5's host-local daily log files.

    In ``append`` mode the first file retains its append baseline. In
    ``replace`` mode the first file is read from byte zero, permitting MT5 to
    replace it at startup. Every later host-local date is a new MT5 rotation
    and therefore contributes from byte zero.
    """

    path_for_date: Callable[[date], Path]
    local_date: Callable[[], date] = lambda: datetime.now().astimezone().date()
    journal_mode: str = "append"
    _started_on: date | None = field(default=None, init=False)
    _last_read_on: date | None = field(default=None, init=False)
    _before: bytes = field(default=b"", init=False)

    @property
    def initial_path(self) -> Path:
        if self._started_on is None:
            raise RuntimeError("rotating journal has not begun")
        return self.path_for_date(self._started_on)

    def begin(self) -> None:
        if self._started_on is not None:
            return
        if self.journal_mode not in {"append", "replace"}:
            raise ValueError("rotating journal mode must be append or replace")
        self._started_on = self.local_date()
        self._last_read_on = self._started_on
        path = self.initial_path
        self._before = path.read_bytes() if path.exists() and self.journal_mode == "append" else b""

    def read_bytes(self) -> bytes:
        """Return only bytes attributable after ``begin`` across rotations."""
        self.begin()
        assert self._started_on is not None
        assert self._last_read_on is not None
        current = self.local_date()
        if current < self._last_read_on:
            raise ValueError("host-local journal date moved backwards")
        self._last_read_on = current
        chunks: list[bytes] = []
        day = self._started_on
        while day <= current:
            path = self.path_for_date(day)
            raw = path.read_bytes() if path.exists() else b""
            if day == self._started_on:
                if self.journal_mode == "append" and not raw.startswith(self._before):
                    raise ValueError("same-spawn journal prefix was rewritten")
                chunks.append(raw[len(self._before) :])
            else:
                chunks.append(raw)
            day += timedelta(days=1)
        return b"".join(chunks)
