"""Canonical same-spawn tick bytes and correlated START/END verification."""

from __future__ import annotations

import hashlib
import json
import math
import operator
import re
import struct
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_HEADER = b"RTBTICK\0" + struct.pack(">I", 1)
_DOMAIN = "rtb.tester.attestation"
_PREFIX = "RTB_ATTEST|"
_DIGEST = frozenset("0123456789abcdef")
_MQL_TIMEFRAMES = frozenset(
    f"PERIOD_{value}"
    for value in "M1 M2 M3 M4 M5 M6 M10 M12 M15 M20 M30 H1 H2 H3 H4 H6 H8 H12 D1 W1 MN1".split()
)

_MQL_SOURCE = r"""input string InpAttestationAttemptId = "";
input string InpAttestationReservationSha256 = "";
union RTBDoubleBits { double value; ulong bits; };
uchar g_rtb_bytes[];
ulong g_rtb_count=0;
bool g_rtb_invalid=false;

void RTBPushByte(const uchar value)
  {
   const int size=ArraySize(g_rtb_bytes);
   ArrayResize(g_rtb_bytes,size+1);
   g_rtb_bytes[size]=value;
  }
void RTBPushU64(const ulong value)
  { for(int shift=56;shift>=0;shift-=8) RTBPushByte((uchar)(value>>shift)); }
void RTBPushI64(const long value) { RTBPushU64((ulong)value); }
void RTBPushU32(const uint value)
  { for(int shift=24;shift>=0;shift-=8) RTBPushByte((uchar)(value>>shift)); }
void RTBPushDouble(const double value)
  { RTBDoubleBits raw; raw.value=value; RTBPushU64(raw.bits); }

string RTBJson(string value)
  {
   StringReplace(value,"\\","\\\\");
   StringReplace(value,"\"","\\\"");
   StringReplace(value,"\r","\\r");
   StringReplace(value,"\n","\\n");
   StringReplace(value,"\t","\\t");
   return value;
  }
string RTBIso(datetime value)
  { MqlDateTime parts; if(!TimeToStruct(value,parts)) { g_rtb_invalid=true; return ""; }
   return StringFormat("%04d-%02d-%02dT%02d:%02d:%02d",parts.year,parts.mon,
                       parts.day,parts.hour,parts.min,parts.sec); }
string RTBSessionJson()
  {
   string value="["; datetime from,to; bool first=true;
   for(int day=0;day<7;day++) for(uint index=0;
       SymbolInfoSessionTrade(_Symbol,(ENUM_DAY_OF_WEEK)day,index,from,to);index++)
     { if(!first)value+=","; first=false;
       value+=StringFormat("[%d,%I64d,%I64d]",day,(long)from,(long)to); }
   return value+"]";
  }
/*RTB_INPUT_SERIALIZER*/
/*RTB_OBSERVATION_SERIALIZER*/
bool RTBAttestationInit()
  {
   if(StringLen(InpAttestationAttemptId)==0 ||
      StringLen(InpAttestationReservationSha256)!=64) return false;
   ArrayResize(g_rtb_bytes,0); g_rtb_count=0; g_rtb_invalid=false;
   const uchar header[12]={0x52,0x54,0x42,0x54,0x49,0x43,0x4b,0,0,0,0,1};
   for(int i=0;i<12;i++) RTBPushByte(header[i]);
   PrintFormat("RTB_ATTEST|{\"actual\":{\"account_margin_mode\":%d,"
               "\"inputs\":%s,\"period\":%d,\"sessions\":%s,\"symbol\":\"%s\","
               "\"terminal_build\":%d},\"attempt_id\":\"%s\","
               "\"domain\":\"rtb.tester.attestation\",\"event\":\"START\","
               "\"reservation_sha256\":\"%s\",\"schema_version\":1}",
               AccountInfoInteger(ACCOUNT_MARGIN_MODE),RTBInputJson(),(int)_Period,
               RTBSessionJson(),RTBJson(_Symbol),TerminalInfoInteger(TERMINAL_BUILD),
               RTBJson(InpAttestationAttemptId),InpAttestationReservationSha256);
   return true;
  }
bool RTBAttestationTick(const MqlTick &tick)
  {
   if(g_rtb_invalid || (tick.flags&~0x7E)!=0 || tick.time_msc<0 || tick.time!=tick.time_msc/1000 ||
      !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) ||
      !MathIsValidNumber(tick.last) || !MathIsValidNumber(tick.volume_real))
     { g_rtb_invalid=true; return false; }
   RTBPushByte(1); RTBPushI64((long)tick.time); RTBPushI64(tick.time_msc);
   RTBPushDouble(tick.bid); RTBPushDouble(tick.ask); RTBPushDouble(tick.last);
   RTBPushU64(tick.volume); RTBPushDouble(tick.volume_real); RTBPushU32(tick.flags);
   if(g_rtb_count==ULONG_MAX) { g_rtb_invalid=true; return false; }
   g_rtb_count++; return true;
  }
bool RTBAttestationEnd()
  {
   uchar key[],digest[];
   if(g_rtb_invalid || !RTBObservationsReady() ||
      CryptEncode(CRYPT_HASH_SHA256,g_rtb_bytes,key,digest)!=32)
      return false;
   string hex="";
   for(int i=0;i<32;i++) hex+=StringFormat("%02x",digest[i]);
   PrintFormat("RTB_ATTEST|{\"attempt_id\":\"%s\",\"count\":%I64u,"
               "\"digest\":\"%s\",\"domain\":\"rtb.tester.attestation\","
               "\"event\":\"END\",\"observations\":%s,"
               "\"reservation_sha256\":\"%s\","
               "\"schema_version\":1}",RTBJson(InpAttestationAttemptId),
               g_rtb_count,hex,RTBObservationJson(),InpAttestationReservationSha256);
   return true;
  }
"""


class TickAttestationError(ValueError):
    """The observed stream or its in-band identity is not decisive."""


def instrument_mql_lifecycle(
    source: str,
    *,
    generation_input_sha256: str,
    inputs: Mapping[str, str] | None = None,
    dependencies: Iterable[MqlDependencyProbe] = (),
) -> str:
    """Add the audited observer before source hashing and compilation.

    The user lifecycle is renamed, not textually patched inside its body.  The fixed
    wrappers are therefore the only lifecycle entry points and cannot be skipped by
    an early return in generated code.
    """
    if len(generation_input_sha256) != 64 or set(generation_input_sha256) - _DIGEST:
        raise TickAttestationError("generation input digest is malformed")
    if "RTBAttestation" in source or "InpAttestation" in source:
        raise TickAttestationError("generated source attempted to inject attestation")
    patterns = {
        "init": re.compile(r"\bint\s+OnInit\s*\(\s*\)"),
        "tick": re.compile(r"\bvoid\s+OnTick\s*\(\s*\)"),
        "deinit": re.compile(r"\bvoid\s+OnDeinit\s*\(\s*const\s+int\s+\w+\s*\)"),
    }
    if any(len(pattern.findall(source)) != 1 for pattern in patterns.values()):
        raise TickAttestationError("generated source requires one complete lifecycle")
    renamed = patterns["init"].sub("int RTBUserOnInit()", source)
    renamed = patterns["tick"].sub("void RTBUserOnTick()", renamed)
    renamed = patterns["deinit"].sub("void RTBUserOnDeinit(const int reason)", renamed)
    observer = mql_tick_attestation_source(inputs, dependencies=dependencies)
    wrappers = """
int OnInit(){if(!RTBAttestationInit()) return INIT_FAILED; return RTBUserOnInit();}
void OnTick(){MqlTick tick;
 if(!SymbolInfoTick(_Symbol,tick)||!RTBAttestationTick(tick)) return;
 RTBUserOnTick();}
void OnDeinit(const int reason){RTBAttestationEnd();RTBUserOnDeinit(reason);}
"""
    return (
        f"// RTB_GENERATION_INPUT_SHA256={generation_input_sha256}\n"
        + observer
        + "\n"
        + renamed
        + "\n"
        + wrappers
    )


@dataclass(frozen=True, slots=True)
class TickRecord:
    time: int
    time_msc: int
    bid: float
    ask: float
    last: float
    volume: int
    volume_real: float
    flags: int


@dataclass(frozen=True, slots=True)
class TickStreamEvidence:
    payload: bytes
    count: int
    digest: str


@dataclass(frozen=True, slots=True)
class DependencyObservation:
    indicator: str
    timeframe: str
    source_open: str
    source_close: str
    available: bool
    decision_server_time: str
    available_warmup_bars: int

    def canonical_payload(self) -> dict[str, object]:
        text = (
            self.indicator,
            self.timeframe,
            self.source_open,
            self.source_close,
            self.decision_server_time,
        )
        if any(not value.strip() for value in text) or type(self.available) is not bool:
            raise TickAttestationError("dependency observation is incomplete")
        try:
            opened, closed, decision = map(
                datetime.fromisoformat,
                (self.source_open, self.source_close, self.decision_server_time),
            )
        except ValueError as exc:
            raise TickAttestationError("dependency boundary is malformed") from exc
        if not opened < closed <= decision:
            raise TickAttestationError("dependency boundary is out of order or future")
        warmup = _integer(
            self.available_warmup_bars, low=0, high=(1 << 63) - 1, field="available_warmup_bars"
        )
        return {
            "available": self.available,
            "available_warmup_bars": warmup,
            "decision_server_time": self.decision_server_time,
            "indicator": self.indicator,
            "source_close": self.source_close,
            "source_open": self.source_open,
            "timeframe": self.timeframe,
        }


@dataclass(frozen=True, slots=True)
class MqlDependencyProbe:
    indicator: str
    timeframe: str
    handle: str
    buffer: int
    shift: int


@dataclass(slots=True)
class IndependentRunObserver:
    """Read same-spawn journal frames and independently reproduce delivered ticks."""

    journal_path: Any
    copy_ticks_range: Any
    symbol: str
    selection_flags: int
    reservation_sha256: str
    attempt_id: str
    requested_model: int
    manifest: tuple[tuple[str, str, int], ...]
    before: bytes = b""

    def begin(self) -> None:
        path = self.journal_path
        self.before = path.read_bytes() if path.exists() else b""

    def append_bytes(self) -> bytes:
        after = self.journal_path.read_bytes()
        if not after.startswith(self.before):
            raise TickAttestationError("same-spawn journal prefix was rewritten")
        return after[len(self.before) :]

    def frames(self) -> tuple[str, ...]:
        try:
            lines = self.append_bytes().decode("utf-8").splitlines()
        except UnicodeError as exc:
            raise TickAttestationError("same-spawn journal append is not UTF-8") from exc
        return tuple(line for line in lines if line.startswith(_PREFIX))

    def observed_payloads(self) -> tuple[Mapping[str, object], Mapping[str, object]]:
        frames = self.frames()
        if len(frames) != 2:
            raise TickAttestationError("same-spawn journal requires one START and END")
        start, end = map(_canonical_payload, frames)
        common = (self.attempt_id, self.reservation_sha256)
        if (
            (start.get("attempt_id"), start.get("reservation_sha256")) != common
            or (end.get("attempt_id"), end.get("reservation_sha256")) != common
            or start.get("event") != "START"
            or end.get("event") != "END"
        ):
            raise TickAttestationError("same-spawn frame identity differs")
        return start, end

    def effective_configuration(self) -> object:
        from rtb.tester.receipt import EffectiveTesterConfiguration

        start, _end = self.observed_payloads()
        payload = start.get("effective")
        if not isinstance(payload, dict):
            raise TickAttestationError("START lacks independent effective configuration")
        try:
            if isinstance(payload.get("sessions"), list):
                payload = {**payload, "sessions": tuple(payload["sessions"])}
            return EffectiveTesterConfiguration(**payload)
        except TypeError as exc:
            raise TickAttestationError("START effective configuration is incomplete") from exc

    def effective_inputs(self) -> object:
        from rtb.tester.receipt import EffectiveRunInputs

        start, _end = self.observed_payloads()
        payload = start.get("run_inputs")
        if not isinstance(payload, dict):
            raise TickAttestationError("START lacks independent effective run inputs")
        try:
            value = EffectiveRunInputs(**payload)
            value.require_canonical()
            return value
        except TypeError as exc:
            raise TickAttestationError("START effective run inputs are incomplete") from exc

    def verify(self) -> tuple[TickStreamEvidence, tuple[DependencyObservation, ...]]:
        start, end = self.observed_payloads()
        run_inputs = start.get("run_inputs")
        if not isinstance(run_inputs, dict):
            raise TickAttestationError("START lacks independently observed run inputs")
        try:
            start_utc = datetime.fromisoformat(str(run_inputs["window_from_utc"]))
            end_utc = datetime.fromisoformat(str(run_inputs["window_to_utc"]))
        except (KeyError, ValueError) as exc:
            raise TickAttestationError("START run window is malformed") from exc
        stream = copy_ticks_range_evidence(
            self.copy_ticks_range,
            symbol=self.symbol,
            start_utc=start_utc,
            end_utc=end_utc,
            selection_flags=self.selection_flags,
        )
        if (end.get("count"), end.get("digest")) != (stream.count, stream.digest):
            raise TickAttestationError("owned MQL stream differs from CopyTicksRange")
        raw = end.get("observations")
        if not isinstance(raw, list):
            raise TickAttestationError("END dependency observations are absent")
        try:
            observations = tuple(DependencyObservation(**item) for item in raw)
            payloads = tuple(item.canonical_payload() for item in observations)
        except (TypeError, ValueError) as exc:
            raise TickAttestationError("END dependency observations are malformed") from exc
        expected = tuple((name, timeframe, warmup) for name, timeframe, warmup in self.manifest)
        actual = tuple(
            (item.indicator, item.timeframe, item.available_warmup_bars) for item in observations
        )
        if len(actual) != len(expected) or any(
            (name, timeframe) != actual[index][:2] or actual[index][2] < warmup
            for index, (name, timeframe, warmup) in enumerate(expected)
        ):
            raise TickAttestationError("observed dependency plan differs or lacks warm-up")
        assert len(payloads) == len(observations)
        return stream, observations


_DEPENDENCY_DECLARATION = re.compile(
    r"^// RTB_DEPENDENCY ([A-Za-z_][A-Za-z0-9_]*) "
    r"(PERIOD_[A-Z0-9]+) ([A-Za-z_][A-Za-z0-9_]*) "
    r"([0-9]+) ([1-9][0-9]*) ([1-9][0-9]*)$",
    re.MULTILINE,
)


def parse_mql_dependency_plan(
    source: str,
) -> tuple[tuple[MqlDependencyProbe, ...], tuple[tuple[str, str, int], ...]]:
    """Extract the generator-authored dependency contract from exact source bytes."""
    declaration_lines = tuple(
        line for line in source.splitlines() if line.startswith("// RTB_DEPENDENCY")
    )
    matches = tuple(_DEPENDENCY_DECLARATION.finditer(source))
    if not matches or len(matches) != len(declaration_lines):
        raise TickAttestationError(
            "professional source requires only canonical RTB_DEPENDENCY declarations"
        )
    parsed = sorted(
        (
            match.group(1),
            match.group(2),
            match.group(3),
            int(match.group(4)),
            int(match.group(5)),
            int(match.group(6)),
        )
        for match in matches
    )
    keys = [(item[0], item[1]) for item in parsed]
    if len(keys) != len(set(keys)):
        raise TickAttestationError("professional dependency plan contains duplicates")
    probes = tuple(
        MqlDependencyProbe(indicator, timeframe, handle, buffer, shift)
        for indicator, timeframe, handle, buffer, shift, _warmup in parsed
    )
    manifest = tuple(
        (indicator, timeframe.removeprefix("PERIOD_"), warmup)
        for indicator, timeframe, _handle, _buffer, _shift, warmup in parsed
    )
    return probes, manifest


def mql_tick_attestation_source(
    inputs: Mapping[str, str] | None = None,
    *,
    dependencies: Iterable[MqlDependencyProbe] = (),
) -> str:
    """Return the deterministic MQL implementation paired with this verifier."""
    fields = inputs or {}
    pieces: list[str] = []
    for name in sorted(fields):
        kind = fields[name]
        if not name.isidentifier() or kind not in {"bool", "double", "int", "string"}:
            raise TickAttestationError("unsupported MQL input declaration")
        expression = {
            "bool": f'({name}?"true":"false")',
            "double": f"DoubleToString({name},17)",
            "int": f"IntegerToString({name})",
            "string": f'"\\""+RTBJson({name})+"\\""',
        }[kind]
        pieces.append(f'"\\"{name}\\":"+{expression}')
    body = '+","+'.join(pieces) if pieces else '""'
    serializer = f'string RTBInputJson() {{ return "{{"+{body}+"}}"; }}'
    observations: list[str] = []
    for index, dependency in enumerate(dependencies):
        if (
            not dependency.indicator.isidentifier()
            or dependency.timeframe not in _MQL_TIMEFRAMES
            or not dependency.handle.isidentifier()
            or type(dependency.buffer) is not int
            or dependency.buffer < 0
            or type(dependency.shift) is not int
            or dependency.shift < 1
        ):
            raise TickAttestationError("unsupported MQL dependency declaration")
        observations.append(
            f'bool g_rtb_seen{index}=false; string g_rtb_obs{index}=""; '
            f"bool RTBReadDependency{index}(double &value){{ datetime decision=TimeCurrent(); "
            f"datetime opened=iTime(_Symbol,{dependency.timeframe},{dependency.shift}); "
            f"datetime closed=iTime(_Symbol,{dependency.timeframe},{dependency.shift}-1); "
            f"int warmup=BarsCalculated({dependency.handle}); "
            f"double observed[1]; if({dependency.handle}==INVALID_HANDLE||opened<=0||"
            f"closed<=opened||closed>decision||"
            f"warmup<0||CopyBuffer({dependency.handle},{dependency.buffer},{dependency.shift},1,observed)!=1||"
            f"observed[0]==EMPTY_VALUE||!MathIsValidNumber(observed[0]))"
            f"{{g_rtb_invalid=true;return false;}} "
            f'g_rtb_obs{index}="{{\\"available\\":true,\\"available_warmup_bars\\":"+IntegerToString(warmup)+'
            f'",\\"decision_server_time\\":\\""+RTBIso(decision)+'
            f'"\\",\\"indicator\\":\\"{dependency.indicator}\\",\\"source_close\\":\\""+'
            f'RTBIso(closed)+"\\",\\"source_open\\":\\""+'
            f"RTBIso(opened)+"
            f'"\\",\\"timeframe\\":\\"{dependency.timeframe.removeprefix("PERIOD_")}\\"}}"; '
            f"value=observed[0]; g_rtb_seen{index}=true; return true;}}"
        )
    ready = "&&".join(f"g_rtb_seen{i}" for i, _ in enumerate(observations)) or "true"
    joined = '+","+'.join(f"g_rtb_obs{i}" for i, _ in enumerate(observations)) or '""'
    observation_serializer = " ".join(observations) + (
        f" bool RTBObservationsReady(){{return {ready};}} "
        f'string RTBObservationJson(){{return "["+{joined}+"]";}}'
    )
    return _MQL_SOURCE.replace("/*RTB_INPUT_SERIALIZER*/", serializer).replace(
        "/*RTB_OBSERVATION_SERIALIZER*/", observation_serializer
    )


def copy_ticks_range_evidence(
    copy_ticks_range: object,
    *,
    symbol: str,
    start_utc: datetime,
    end_utc: datetime,
    selection_flags: int,
) -> TickStreamEvidence:
    """Build independent evidence from one pinned CopyTicksRange result."""
    if start_utc.tzinfo is None or end_utc.tzinfo is None or start_utc >= end_utc:
        raise TickAttestationError("CopyTicksRange bounds must be ordered aware instants")
    if type(selection_flags) is not int or selection_flags not in {-1, 1, 2}:
        raise TickAttestationError("selection_flags is not an official COPY_TICKS value")
    flags = selection_flags
    rows = copy_ticks_range(symbol, start_utc, end_utc, flags)  # type: ignore[operator]
    if rows is None:
        raise TickAttestationError("CopyTicksRange failed")
    names = tuple(TickRecord.__dataclass_fields__)

    def read(row: object, name: str) -> Any:
        return row[name]  # type: ignore[index]

    try:
        ticks = (TickRecord(**{name: read(row, name) for name in names}) for row in rows)
        return canonical_tick_stream(ticks)
    except (KeyError, AttributeError, TypeError) as exc:
        raise TickAttestationError("CopyTicksRange row is incomplete") from exc


def copy_ticks_server_window_evidence(
    copy_ticks_range: object,
    *,
    symbol: str,
    start_local: str,
    end_local: str,
    server_timezone: str,
    selection_flags: int,
) -> TickStreamEvidence:
    """Convert a pinned server-local window without guessing DST folds or gaps."""

    def convert(value: str) -> datetime:
        try:
            local, zone = datetime.fromisoformat(value), ZoneInfo(server_timezone)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise TickAttestationError("invalid IANA server window") from exc
        if local.tzinfo is not None:
            raise TickAttestationError("invalid IANA server window")
        first, second = local.replace(tzinfo=zone, fold=0), local.replace(tzinfo=zone, fold=1)
        if first.utcoffset() != second.utcoffset():
            raise TickAttestationError("ambiguous IANA server window")
        utc = first.astimezone(UTC)
        if utc.astimezone(zone).replace(tzinfo=None) != local:
            raise TickAttestationError("nonexistent IANA server window")
        return utc

    return copy_ticks_range_evidence(
        copy_ticks_range,
        symbol=symbol,
        start_utc=convert(start_local),
        end_utc=convert(end_local),
        selection_flags=selection_flags,
    )


def _integer(value: object, *, low: int, high: int, field: str) -> int:
    if isinstance(value, bool):
        raise TickAttestationError(f"{field} is not an integer in range")
    try:
        result = operator.index(value)  # type: ignore[arg-type]
    except TypeError as exc:
        raise TickAttestationError(f"{field} is not an integer in range") from exc
    if not low <= result <= high:
        raise TickAttestationError(f"{field} is not an integer in range")
    return result


def _binary64(value: Any, *, field: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise TickAttestationError(f"{field} is not finite binary64") from exc
    if not math.isfinite(result):
        raise TickAttestationError(f"{field} is not finite binary64")
    return result


def canonical_tick_stream(ticks: Iterable[TickRecord]) -> TickStreamEvidence:
    """Encode the normative header and every delivered tick without deduplication."""
    payload = bytearray(_HEADER)
    count = 0
    for tick in ticks:
        time = _integer(tick.time, low=-(1 << 63), high=(1 << 63) - 1, field="time")
        time_msc = _integer(tick.time_msc, low=0, high=(1 << 63) - 1, field="time_msc")
        if time != time_msc // 1000:
            raise TickAttestationError("time and time_msc are incoherent")
        volume = _integer(tick.volume, low=0, high=(1 << 64) - 1, field="volume")
        flags = _integer(tick.flags, low=0, high=(1 << 32) - 1, field="flags")
        if flags & ~0x7E:
            raise TickAttestationError("flags contain undefined ENUM_TICK_FLAGS bits")
        payload.extend(
            struct.pack(
                ">BqqdddQdI",
                1,
                time,
                time_msc,
                _binary64(tick.bid, field="bid"),
                _binary64(tick.ask, field="ask"),
                _binary64(tick.last, field="last"),
                volume,
                _binary64(tick.volume_real, field="volume_real"),
                flags,
            )
        )
        count += 1
        if count > (1 << 64) - 1:
            raise TickAttestationError("tick count exceeds uint64")
    exact = bytes(payload)
    return TickStreamEvidence(exact, count, hashlib.sha256(exact).hexdigest())


def _canonical_payload(line: str) -> Mapping[str, object]:
    if not line.startswith(_PREFIX):
        raise TickAttestationError("attestation frame prefix is missing")
    encoded = line[len(_PREFIX) :]
    try:
        payload = json.loads(encoded)
        canonical = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise TickAttestationError("attestation frame is malformed") from exc
    if not isinstance(payload, dict) or encoded != canonical:
        raise TickAttestationError("attestation frame is not canonical")
    return payload


def verify_attestation_frames(
    frames: Iterable[str],
    *,
    attempt_id: str,
    reservation_sha256: str,
    expected_ticks: Iterable[TickRecord],
    expected_actual: Mapping[str, object],
    requested_model: int,
    expected_observations: Iterable[DependencyObservation],
) -> TickStreamEvidence:
    """Require one ordered canonical START/END pair and exact Python stream proof."""
    values = tuple(frames)
    if len(values) != 2:
        raise TickAttestationError("exactly one START and one END frame are required")
    start, end = map(_canonical_payload, values)
    common = {
        "attempt_id": attempt_id,
        "domain": _DOMAIN,
        "reservation_sha256": reservation_sha256,
        "schema_version": 1,
    }
    if set(start) != {*common, "event", "actual"} or start.get("event") != "START":
        raise TickAttestationError("START frame shape is invalid")
    if not isinstance(start.get("actual"), dict) or not start["actual"]:
        raise TickAttestationError("START actual runtime facts are missing")
    if requested_model != 4:
        raise TickAttestationError("decisive attestation requires requested Model 4")
    if start["actual"] != dict(expected_actual):
        raise TickAttestationError("START observed runtime facts differ")
    if (
        set(end) != {*common, "event", "count", "digest", "observations"}
        or end.get("event") != "END"
    ):
        raise TickAttestationError("END frame shape is invalid")
    if end["observations"] != [item.canonical_payload() for item in expected_observations]:
        raise TickAttestationError("END dependency observations differ")
    if any(start.get(key) != value or end.get(key) != value for key, value in common.items()):
        raise TickAttestationError("attestation identity was substituted")
    count = _integer(end["count"], low=0, high=(1 << 64) - 1, field="count")
    digest = end["digest"]
    if not isinstance(digest, str) or len(digest) != 64 or set(digest) - _DIGEST:
        raise TickAttestationError("END digest is malformed")
    expected = canonical_tick_stream(expected_ticks)
    if (count, digest) != (expected.count, expected.digest):
        raise TickAttestationError("delivered tick count or digest differs")
    return expected
