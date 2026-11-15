"""Cooperative, bounded observation of the sampled MT5 Agent journal format.

Begin before spawn with trusted paths. Each sample reads at most ``read_budget``
new bytes plus 128 anchor bytes. No-trade calculation is not stall evidence;
only an exactly fenced finalization phase permits later inactivity supervision.
Rotation, observed rewriting, ambiguous starts and I/O loss fail closed. Anchors
cannot detect every concurrent or same-user rewrite, and formats may differ.
This observes neither report validity nor a deadlock and controls no processes.
"""
from __future__ import annotations

import os
import re
import stat
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal

Phase = Literal['unknown', 'calculation', 'finalization']
_ANCHOR = 64
_MAX_LINE = 16384
_TRADE = re.compile(
    r'^(\d{4}\.\d\d\.\d\d \d\d:\d\d:\d\d)\s+'
    r'(?:market (?:buy|sell)\b|deal #\d+\b|'
    r'(?:stop loss|take profit) triggered\b|order #\d+\b)'
)


@dataclass(frozen=True, slots=True)
class ProgressSample:
    phase: Phase
    token: int
    backlog: bool
    inactivity_authority: bool
    report_present: bool | None


class ProgressObserver:
    def __init__(
        self, journal: Path, report: Path, *, expert: str, symbol: str,
        timeframe: str, start: str, end: str, read_budget: int = 65536,
        current_date: Callable[[], date] = date.today,
        allow_initial_replacement: bool = False,
    ) -> None:
        if read_budget < 2 or not all((expert, symbol, timeframe, start, end)):
            raise ValueError('invalid observation configuration')
        self.journal, self.report = Path(journal), Path(report)
        self.expert, self.symbol, self.timeframe = expert, symbol, timeframe
        self.start, self.end, self.budget = start, end, read_budget
        self.current_date = current_date
        self.offset = 0
        self.identity: tuple[int, int] | None = None
        self.prefix = b''
        self.tail = b''
        self.started = False
        self.invalid = False
        self.seen = False
        self.finished = False
        self.token = 0
        self.last_time: datetime | None = None
        self.buffer = b''
        self.encoding: str | None = None
        self.report_size = 0
        self.report_identity: tuple[int, int] | None = None
        self.report_present = False
        self.day: date | None = None
        self.allow_initial_replacement = allow_initial_replacement

    def begin(self) -> None:
        if self.started:
            raise RuntimeError('observation already begun')
        self.started = True
        self.day = self.current_date()
        try:
            self._check_report(initial=True)
        except OSError:
            self.invalid = True
        try:
            with self.journal.open('rb') as stream:
                info = os.fstat(stream.fileno())
                self.identity = (info.st_dev, info.st_ino)
                self.offset = info.st_size
                self.prefix = stream.read(min(_ANCHOR, self.offset))
                stream.seek(max(0, self.offset - _ANCHOR))
                self.tail = stream.read(min(_ANCHOR, self.offset))
        except FileNotFoundError:
            pass
        except OSError:
            self.invalid = True

    def sample(self) -> ProgressSample:
        if not self.started:
            raise RuntimeError('begin must precede spawn')
        if self.current_date() != self.day:
            self.invalid = True
        if self.invalid:
            return ProgressSample('unknown', self.token, False, False, None)
        backlog = False
        try:
            with self.journal.open('rb') as stream:
                info = os.fstat(stream.fileno())
                identity = (info.st_dev, info.st_ino)
                if self.identity is None:
                    self.identity = identity
                changed = identity != self.identity or info.st_size < self.offset
                if not changed:
                    prefix = stream.read(len(self.prefix))
                    stream.seek(self.offset - len(self.tail))
                    changed = prefix != self.prefix or stream.read(len(self.tail)) != self.tail
                if changed and self.allow_initial_replacement and not self.seen:
                    self.allow_initial_replacement = False
                    self.identity = identity
                    self.offset = 0
                    self.prefix = self.tail = self.buffer = b''
                    self.encoding = None
                elif changed:
                    self.invalid = True
                if not self.invalid:
                    stream.seek(self.offset)
                    data = stream.read(self.budget)
                    self.offset += len(data)
                    if len(self.prefix) < _ANCHOR:
                        self.prefix += data[:_ANCHOR - len(self.prefix)]
                    self.tail = (self.tail + data)[-_ANCHOR:]
                    backlog = self.offset < info.st_size
                    self._consume(data)
        except FileNotFoundError:
            if self.identity is not None:
                self.invalid = True
        except OSError:
            self.invalid = True
        if not self.invalid:
            try:
                self._check_report()
            except OSError:
                self.invalid = True
        phase: Phase = ('unknown' if self.invalid or backlog or not self.seen else
                        ('finalization' if self.report_present else 'unknown') if self.finished else
                        'calculation' if self.last_time is not None else 'unknown')
        return ProgressSample(phase, self.token, backlog, phase == 'finalization',
                              self.report_present if phase == 'finalization' else None)

    def _consume(self, data: bytes) -> None:
        self.buffer += data
        if self.encoding is None and len(self.buffer) >= 4:
            self.encoding = (
                'utf-16-le' if self.buffer.startswith(b'\xff\xfe') or self.buffer[1:2] == b'\0'
                else 'utf-8'
            )
        if self.encoding is None:
            return
        delimiter = b'\n\0' if self.encoding == 'utf-16-le' else b'\n'
        while True:
            index = self.buffer.find(delimiter)
            if index < 0:
                break
            if self.encoding == 'utf-16-le' and index % 2:
                self.invalid = True
                break
            raw = self.buffer[:index]
            self.buffer = self.buffer[index + len(delimiter):]
            try:
                self._line(raw.decode(self.encoding).lstrip('\ufeff').rstrip('\r'))
            except UnicodeError:
                self.invalid = True
        if len(self.buffer) > _MAX_LINE:
            self.invalid = True
            self.buffer = b''

    def _line(self, line: str) -> None:
        parts = line.split('\t', 4)
        if len(parts) != 5:
            return
        source, text = parts[3], parts[4]
        expected_start = (f'{self.symbol},{self.timeframe}: testing of {self.expert} '
                          f'from {self.start} to {self.end} started with inputs:')
        expected_finish = f'test {self.expert} on {self.symbol},{self.timeframe} thread finished'
        if source == 'Tester' and ': testing of ' in text and ' started with inputs:' in text:
            if self.seen or text != expected_start:
                self.invalid = True
            else:
                self.seen = True
            return
        if source == 'Tester' and text == expected_finish:
            if self.seen and not self.finished:
                self.finished = True
            else:
                self.invalid = True
            return
        if not self.seen or self.finished or source not in {'Trade', 'Trades'}:
            return
        match = _TRADE.match(text)
        if not match:
            return
        try:
            stamp = datetime.strptime(match.group(1), '%Y.%m.%d %H:%M:%S')
            start = datetime.strptime(self.start, '%Y.%m.%d %H:%M')
            end = datetime.strptime(self.end, '%Y.%m.%d %H:%M')
        except ValueError:
            return
        if start <= stamp <= end and (self.last_time is None or stamp > self.last_time):
            self.last_time = stamp
            self.token += 1

    def _check_report(self, *, initial: bool = False) -> None:
        # lstat every component: following a junction or symlink is not evidence
        # that the expected engine-owned path was used.
        path = self.report.absolute()
        for component in reversed((path, *path.parents)):
            try:
                info = component.lstat()
            except FileNotFoundError:
                if component != path or self.report_identity is not None:
                    raise
                return
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise OSError('report path alias')
        if initial or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise OSError('report is not a fresh regular file')
        identity = (info.st_dev, info.st_ino)
        if self.report_identity is None:
            self.report_identity = identity
            self.report_size = info.st_size
        elif identity != self.report_identity or info.st_size < self.report_size:
            raise OSError('report replaced or shrunk')
        elif info.st_size > self.report_size:
            self.report_size = info.st_size
            if self.finished:
                self.token += 1
        self.report_present = True
