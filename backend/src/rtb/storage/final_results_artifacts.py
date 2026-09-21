"""Read-only, explicitly rooted report recovery; no guessed database links."""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from rtb.native_report import (
    BacktestReport,
    _decode_report_bytes,
    _parse_html_rows,
    parse_report_bytes,
)
from rtb.report_errors import ReportParseError

MAX_BYTES = 32 * 1024 * 1024


class ReportDataParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.blocks: list[str] = []
        self.active = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and dict(attrs).get("id") == "report-data":
            self.active = True
            self.blocks.append("")

    def handle_data(self, data: str) -> None:
        if self.active:
            self.blocks[-1] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self.active = False


def confined(root: Path, *parts: str) -> Path:
    base = root.resolve()
    target = base.joinpath(*parts).resolve()
    target.relative_to(base)
    return target


def read_bytes(path: Path) -> bytes:
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("report exceeds bounded reader size")
    raw = path.read_bytes()
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("report is empty or oversized")
    return raw


def finite(value: object) -> bool:
    try:
        return (
            isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
        )
    except OverflowError:
        return False


def finite_json_number(value: str) -> float | int:
    parsed = float(value) if any(marker in value for marker in ".eE") else int(value)
    if not finite(parsed):
        raise ValueError("non-finite or oversized JSON number")
    return parsed


def historical_report(root: Path | None, expected: dict[str, Any]) -> dict[str, Any]:
    absent = {
        "available": False,
        "unavailable_reason": "identity-bound historical report is unavailable",
    }
    if root is None or not all(isinstance(value, str) and value for value in expected.values()):
        return absent
    try:
        candidate = expected["candidate_id"]
        if not isinstance(candidate, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", candidate):
            return absent
        directory = confined(root, "reports", candidate)
        matches = []
        for path in directory.glob("in-sample-*.html"):
            path = confined(root, str(path.relative_to(root.resolve())))
            raw = read_bytes(path)
            parser = ReportDataParser()
            parser.feed(raw.decode("utf-8-sig"))
            if len(parser.blocks) != 1:
                return absent
            data = json.loads(
                parser.blocks[0],
                parse_float=finite_json_number,
                parse_int=finite_json_number,
                parse_constant=lambda value: (_ for _ in ()).throw(
                    ValueError(f"non-finite JSON constant: {value}")
                ),
            )
            identity = data.get("identity", {})
            if any(identity.get(key) != value for key, value in expected.items()):
                continue
            summary, curve = data["summary"], data["curve"]
            if not isinstance(curve, list) or not curve:
                return absent
            samples = []
            previous = None
            for point in curve:
                if len(point) != 3 or not finite(point[1]) or not finite(point[2]):
                    return absent
                instant = datetime.fromisoformat(point[0])
                if previous is not None and instant < previous:
                    return absent
                previous = instant
                samples.append({"time_utc": point[0], "balance": point[1], "drawdown": point[2]})
            initial = (
                identity.get("deposit")
                if finite(identity.get("deposit"))
                else samples[0]["balance"]
            )
            if samples[0]["balance"] != initial or samples[-1]["balance"] != summary.get(
                "final_balance"
            ):
                return absent
            metric_keys = {
                "total_net_profit": "net_profit",
                "total_trades": "trade_count",
                "gross_profit": "gross_profit",
                "gross_loss": "gross_loss",
                "profit_factor": "profit_factor",
                "expected_payoff": "expected_payoff",
                "max_drawdown": "max_drawdown",
                "max_drawdown_percent": "max_drawdown_percent",
                "return_to_max_drawdown": "return_to_max_drawdown",
                "final_balance": "final_balance",
            }
            metrics = {
                target: summary.get(source) if finite(summary.get(source)) else None
                for target, source in metric_keys.items()
            }
            if any(
                metrics[key] is None for key in ("total_net_profit", "total_trades", "max_drawdown")
            ):
                return absent
            matches.append(
                {
                    "available": True,
                    "label": "IS histÃ³rico documentado",
                    "kind": "historical_reported_is",
                    "backtest_id": None,
                    "model": None,
                    "authentication": {"status": "recorded_only", "available": False},
                    "curve_authentication": {"status": "artifact_identity_only", "available": True},
                    "receipt_context": {"available": False},
                    "metrics": metrics,
                    "balance": {"available": True, "kind": "realized_balance", "samples": samples},
                    "capital": {
                        "available": True,
                        "initial": initial,
                        "at_utc": samples[0]["time_utc"],
                        "source": "reported_deposit"
                        if finite(identity.get("deposit"))
                        else "first_recorded_curve_sample",
                    },
                    "window": {
                        "from_utc": identity.get("window_from"),
                        "to_utc": identity.get("window_to"),
                    },
                    "artifact_provenance": {
                        "kind": "candidate_identity_bound_historical_report",
                        "sha256": hashlib.sha256(raw).hexdigest(),
                        "identity": identity,
                        "limitation": (
                            "Recorded report identity, not an authenticated "
                            "execution receipt or database backtest link."
                        ),
                    },
                }
            )
        return matches[0] if len(matches) == 1 else absent
    except OSError, ValueError, TypeError, KeyError, IndexError, AttributeError:
        return absent


def archived_selected_report(
    root: Path | None,
    attempt: dict[str, Any],
    context: dict[str, Any],
    outcome: dict[str, Any],
    *,
    symbol: str,
) -> BacktestReport | None:
    """The caller first authenticates the selected candidate/stage/receipt context."""
    if (
        root is None
        or not context.get("available")
        or not re.fullmatch(r"[0-9a-f]{64}", str(attempt.get("attempt_id", "")))
    ):
        return None
    try:
        path = confined(root, "tester_jobs", "professional", attempt["attempt_id"], "report.htm")
        raw = read_bytes(path)
        digest = hashlib.sha256(raw).hexdigest()
        if (
            digest != context.get("report_sha256")
            or digest != outcome.get("report_sha256")
            or outcome.get("accepted") is not True
            or outcome.get("status") != "completed"
        ):
            return None
        rows = _parse_html_rows(_decode_report_bytes(raw, path=path), path=path)
        cells = [cell for row in rows for cell in row]
        settings = {row[0]: row[1] for row in rows if len(row) == 2 and row[0]}
        if (
            settings.get("Symbol:") != symbol
            or f"InpAttestationAttemptId={attempt['attempt_id']}" not in cells
        ):
            return None
        window = context["effective_window"]
        period = attempt["identity"]["requested_period"]
        start = window["from_utc"][:10].replace("-", ".")
        end = window["to_utc"][:10].replace("-", ".")
        expected_period = f"{period} ({start} - {end})"
        if settings.get("Period:") != expected_period:
            return None
        for key, value in context["effective_parameters"].items():
            values = [cell.split("=", 1)[1] for cell in cells if cell.startswith(key + "=")]
            if len(values) != 1:
                return None
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if float(values[0]) != value:
                    return None
            elif values[0].lower() != str(value).lower():
                return None
        report = parse_report_bytes(raw)
        if (
            report.metrics.total_net_profit != outcome.get("net_profit")
            or report.metrics.total_trades != outcome.get("total_trades")
            or report.metrics.max_drawdown != outcome.get("max_drawdown")
            or report.opening_balance != context.get("capital")
        ):
            return None
        return report
    except OSError, ValueError, TypeError, KeyError, IndexError, ReportParseError:
        return None
