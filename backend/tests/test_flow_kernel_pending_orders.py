"""K2b1 deterministic journal mirror and source contracts, not native proof."""
import math
import re
from pathlib import Path

import pytest

KERNEL = Path(__file__).resolve().parents[1] / "mql5/kernel/TradeManagement.mqh"
LIMITS = {key: int(value) for key, value in re.findall(
    r"const int RtbPending_(MAX_\w+) = (\d+);", KERNEL.read_text()
)}
MAX_INTENTS = LIMITS["MAX_INTENTS"]
MAX_BYTES = LIMITS["MAX_BYTES"]
MAX_RECORD = LIMITS["MAX_RECORD"]
NS = "a" * 64
SHA = "b" * 64
HEADER = f"RTB_PENDING_V1|{NS}|{SHA}\r\n"


def checksum(text):
    value = 2166136261
    for char in text:
        value = ((value ^ ord(char)) * 16777619) & 0xFFFFFFFF
    return str(value)


def record(seq, kind, identity, spec, ticket):
    body = f"{seq}|{kind}|{identity}|{spec}|{ticket}"
    return f"{body}|{checksum(body)}\r\n"


class Journal:
    """Same closed wire grammar and transition table as the kernel reader.

    Synthetic I/O failure remains latched; reopening an unsettled durable record
    never means that a request was not sent. No broker state is inferred here.
    """
    def __init__(self, wire=HEADER, context="313233", scope=True):
        self.rows = {}
        self.bindings = {}
        self.seq = 0
        self.context = ""
        self.bad = False
        self.wire = wire
        try:
            if not scope or not wire.startswith(HEADER) or len(wire) > MAX_BYTES:
                raise ValueError
            tail = wire[len(HEADER):]
            for line in tail.splitlines(keepends=True):
                if not line.endswith("\r\n") or len(line) > MAX_RECORD:
                    raise ValueError
                fields = line[:-2].split("|")
                if len(fields) != 6:
                    raise ValueError
                seq, kind, identity, spec, ticket, digest = fields
                if seq != str(self.seq + 1) or digest != checksum("|".join(fields[:5])):
                    raise ValueError
                self.apply(kind, identity, spec, ticket)
                self.seq += 1
            if self.context and self.context != context:
                raise ValueError
            if not self.context:
                self.append("CTX", context, "-", "0")
        except ValueError:
            self.bad = True

    def apply(self, kind, identity, spec, ticket):
        if (not ticket.isascii() or not ticket.isdecimal()
                or str(int(ticket)) != ticket or int(ticket) > 2**64 - 1):
            raise ValueError
        if kind == "CTX":
            if self.context or self.rows or spec != "-" or ticket != "0":
                raise ValueError
            if (not identity or len(identity) > 1024 or len(identity) % 2
                    or any(c not in "0123456789abcdef" for c in identity)):
                raise ValueError
            self.context = identity
            return
        if not self.context or not identity or len(identity) > 128:
            raise ValueError
        if len(identity) % 2 or any(c not in "0123456789abcdef" for c in identity):
            raise ValueError
        if any(byte < 33 or byte > 126 for byte in bytes.fromhex(identity)):
            raise ValueError
        previous = self.rows.get(identity)
        if kind == "BIND":
            ordinary, setup = spec.rsplit(",", 1)
            if (not previous or previous[0] != "RESERVE" or previous[1] != ordinary
                    or identity in self.bindings or int(ticket) <= 0
                    or not setup.isascii() or not setup.isdecimal()
                    or str(int(setup)) != setup or not 0 < int(setup) < 2**64):
                raise ValueError
            self.bindings[identity] = (ticket, int(setup))
            return
        if kind == "RESERVE":
            if previous or not self.gate() or ticket != "0" or len(self.rows) >= MAX_INTENTS:
                raise ValueError
            parts = spec.split(",")
            if len(parts) != 7 or parts[0] not in ("BUY", "SELL"):
                raise ValueError
            for index in (1, 2, 3, 4, 6):
                value = float(parts[index])
                if (not math.isfinite(value) or value < 0 or (value == 0 and index != 3)
                        or (value == 0 and parts[index] != "0")
                        or format(value, ".17g") != parts[index]):
                    raise ValueError
            if (not parts[5].isascii() or not parts[5].isdecimal()
                    or str(int(parts[5])) != parts[5] or int(parts[5]) > 2**64 - 1):
                raise ValueError
            self.rows[identity] = (kind, spec, ticket)
            return
        if not previous or previous[1] != spec:
            raise ValueError
        state, _, old_ticket = previous
        allowed = {
            "RESERVE": {"LIVE", "REJECTED", "UNCERTAIN"},
            "LIVE": {"CANCEL_RESERVE", "FILLED", "CANCELED", "EXPIRED", "UNCERTAIN"},
            "CANCEL_RESERVE": {"CANCELED", "FILLED", "EXPIRED", "UNCERTAIN"},
        }
        if kind not in allowed.get(state, set()):
            raise ValueError
        if state == "RESERVE":
            if (kind == "LIVE" and identity in self.bindings
                    and ticket != self.bindings[identity][0]):
                raise ValueError
            if (kind == "LIVE") != (int(ticket) > 0):
                raise ValueError
        elif ticket != old_ticket:
            raise ValueError
        self.rows[identity] = (kind, spec, ticket)

    def gate(self):
        return not self.bad and not any(
            state in {"RESERVE", "CANCEL_RESERVE", "UNCERTAIN"}
            for state, _, _ in self.rows.values()
        )

    def append(self, kind, identity, spec, ticket, fail=False):
        if self.bad:
            return False
        line = record(self.seq + 1, kind, identity, spec, ticket)
        try:
            self.apply(kind, identity, spec, ticket)
            if fail or len(line) > MAX_RECORD or len(self.wire) + len(line) > MAX_BYTES:
                raise ValueError
            self.wire += line
            self.seq += 1
            return True
        except ValueError:
            self.bad = True
            return False


SPEC = "BUY,1.25,1,2,0.10000000000000001,123,50"


@pytest.mark.parametrize("tp", ["0", "2"])
def test_optional_tp_reservation_and_restart(tp):
    spec = f"BUY,1.25,1,{tp},0.10000000000000001,123,50"
    journal = Journal()
    assert journal.append("RESERVE", "61", spec, "0")
    assert journal.append("LIVE", "61", spec, "42")
    restarted = Journal(journal.wire)
    assert restarted.gate()
    assert restarted.rows["61"] == ("LIVE", spec, "42")


@pytest.mark.parametrize("tp", ["-1", "nan", "inf", "-0", "0.0"])
def test_optional_tp_rejects_invalid_or_noncanonical_values(tp):
    spec = f"BUY,1.25,1,{tp},0.10000000000000001,123,50"
    assert not Journal().append("RESERVE", "61", spec, "0")


def test_native_optional_tp_validator_matches_wire_contract():
    source = KERNEL.read_text()
    assert "(value == 0.0 && i != 3)" in source


def test_reservation_recovery_and_exact_ticket():
    journal = Journal()
    assert journal.append("RESERVE", "6162", SPEC, "0")
    assert not journal.gate()
    restarted = Journal(journal.wire)
    assert not restarted.gate()
    assert restarted.append("LIVE", "6162", SPEC, str(2**64 - 1))
    assert restarted.gate()
    assert not restarted.append("RESERVE", "6162", SPEC, "0")


@pytest.mark.parametrize("end", ["FILLED", "CANCELED", "EXPIRED"])
def test_terminal_states_never_resurrect(end):
    journal = Journal()
    assert journal.append("RESERVE", "61", SPEC, "0")
    assert journal.append("LIVE", "61", SPEC, "42")
    assert journal.append(end, "61", SPEC, "42")
    assert not journal.append("LIVE", "61", SPEC, "42")


def test_cancel_and_failed_append_fail_closed():
    journal = Journal()
    assert journal.append("RESERVE", "61", SPEC, "0")
    assert journal.append("LIVE", "61", SPEC, "42")
    assert journal.append("CANCEL_RESERVE", "61", SPEC, "42")
    assert not Journal(journal.wire).gate()
    assert not journal.append("CANCELED", "61", SPEC, "42", fail=True)
    assert not journal.gate()


@pytest.mark.parametrize("tail", ["x", "\n", "1|WHAT|a|-|0|0\r\n", "x" * 262145],
                         ids=["torn", "newline", "unknown", "oversize"])
def test_corrupt_torn_unknown_oversize(tail):
    assert not Journal(HEADER + tail).gate()


@pytest.mark.parametrize("wire,scope,context", [
    ("", True, "313233"), (HEADER.replace(SHA, NS), True, "313233"),
    (HEADER, False, "313233"),
    (HEADER + record(1, "CTX", "313233", "-", "0"), True, "3435"),
])
def test_refused_authority(wire, scope, context):
    assert not Journal(wire, scope=scope, context=context).gate()


@pytest.mark.parametrize("kind,spec,ticket", [
    ("LIVE", SPEC, str(2**64)), ("LIVE", SPEC, "01"),
    ("LIVE", SPEC + "x", "42"), ("FILLED", SPEC, "42"),
    ("LIVE", SPEC, "0"), ("REJECTED", SPEC, "42"),
])
def test_invalid_settlement(kind, spec, ticket):
    journal = Journal()
    assert journal.append("RESERVE", "61", SPEC, "0")
    assert not journal.append(kind, "61", spec, ticket)


@pytest.mark.parametrize("state", ["RESERVE", "CANCEL_RESERVE"])
def test_explicit_uncertainty_survives_restart(state):
    journal = Journal()
    assert journal.append("RESERVE", "61", SPEC, "0")
    ticket = "0"
    if state == "CANCEL_RESERVE":
        ticket = "42"
        assert journal.append("LIVE", "61", SPEC, ticket)
        assert journal.append(state, "61", SPEC, ticket)
    assert journal.append("UNCERTAIN", "61", SPEC, ticket)
    replay = Journal(journal.wire)
    assert not replay.gate()
    assert not replay.append("LIVE", "61", SPEC, ticket)


@pytest.mark.parametrize("root,actual,expected", [
    ("C:/MT5/Common/", "c:\\mt5\\common", True),
    ("C:\\MT5\\Common\\", "C:/MT5/Common", True),
    (" ", " ", False), ("C:/A", "C:/B", False),
])
def test_common_scope_normalization(root, actual, expected):
    def normalize(value):
        return value.replace("/", "\\").lower().rstrip("\\")
    assert bool(root.strip() and normalize(root) == normalize(actual)) == expected


class CachedAuthority:
    """Temporary-file I/O mirror; does not prove native exclusive locking.

    The kernel's no-sharing FileOpen source contract supplies that separate
    guarantee. Here offset, size, append, flush/readback and latching are exercised.
    """
    def __init__(self, path):
        self.path = path
        self.journal = Journal(path.read_bytes().decode("ascii"))
        self.offset = path.stat().st_size
        if not self.journal.bad:
            with path.open("ab") as stream:
                stream.write(self.journal.wire.encode("ascii")[self.offset:])
                stream.flush()
            self.offset = path.stat().st_size

    def append(self, kind, identity, spec, ticket, fail_readback=False):
        if self.journal.bad or self.path.stat().st_size != self.offset:
            self.journal.bad = True
            return False
        if not self.journal.append(kind, identity, spec, ticket):
            return False
        suffix = self.journal.wire.encode("ascii")[self.offset:]
        with self.path.open("r+b") as stream:
            stream.seek(self.offset)
            stream.write(suffix)
            stream.flush()
            stream.seek(self.offset)
            if fail_readback or stream.read(len(suffix)) != suffix:
                self.journal.bad = True
                return False
            self.offset += len(suffix)
            assert stream.tell() == self.offset == self.path.stat().st_size
        return True


def test_cached_offset_and_foreign_growth_are_never_ignored(tmp_path):
    path = tmp_path / "journal"
    path.write_bytes(HEADER.encode("ascii"))
    cached = CachedAuthority(path)
    assert cached.append("RESERVE", "61", SPEC, "0")
    with path.open("ab") as stream:
        stream.write(b"foreign")
    assert not cached.append("LIVE", "61", SPEC, "42")
    assert not cached.journal.gate()
    assert not Journal(path.read_bytes().decode("ascii")).gate()


def test_failed_reservation_readback_grants_no_authority(tmp_path):
    path = tmp_path / "journal"
    path.write_bytes(HEADER.encode("ascii"))
    cached = CachedAuthority(path)
    assert not cached.append("RESERVE", "61", SPEC, "0", fail_readback=True)
    assert not cached.journal.gate()
    assert not Journal(path.read_bytes().decode("ascii")).gate()


@pytest.mark.parametrize("settlement", ["REJECTED", "FILLED", "CANCELED", "EXPIRED"])
def test_complete_verified_settlement_survives_lost_acknowledgment(tmp_path, settlement):
    # Broker verification is a future-wrapper precondition, not supplied by this
    # journal model. These synthetic settlements stand for already verified facts.
    path = tmp_path / "journal"
    path.write_bytes(HEADER.encode("ascii"))
    cached = CachedAuthority(path)
    assert cached.append("RESERVE", "61", SPEC, "0")
    ticket = "0"
    if settlement != "REJECTED":
        ticket = "42"
        assert cached.append("LIVE", "61", SPEC, ticket)
    assert not cached.append(settlement, "61", SPEC, ticket, fail_readback=True)
    assert not cached.journal.gate()  # sticky refusal in this instance
    assert not cached.append("RESERVE", "62", SPEC, "0")

    replay = Journal(path.read_bytes().decode("ascii"))
    assert replay.rows["61"] == (settlement, SPEC, ticket)
    assert replay.gate()  # complete terminal record, despite the lost ACK
    assert replay.append("RESERVE", "62", SPEC, "0")
    old_intent_replay = Journal(path.read_bytes().decode("ascii"))
    assert not old_intent_replay.append("RESERVE", "61", SPEC, "0")


def test_torn_failed_reservation_never_grants_restart_authority(tmp_path):
    path = tmp_path / "journal"
    path.write_bytes(HEADER.encode("ascii"))
    cached = CachedAuthority(path)
    # Simulate an incomplete first reservation write, without repairing the file.
    with path.open("ab") as stream:
        stream.write(record(2, "RESERVE", "61", SPEC, "0")[:-4].encode("ascii"))
    assert not cached.append("RESERVE", "61", SPEC, "0")
    assert not cached.journal.gate()
    assert not Journal(path.read_bytes().decode("ascii")).gate()


def test_missing_settlement_leaves_reservation_unresolved(tmp_path):
    path = tmp_path / "journal"
    path.write_bytes(HEADER.encode("ascii"))
    cached = CachedAuthority(path)
    assert cached.append("RESERVE", "61", SPEC, "0")
    replay = Journal(path.read_bytes().decode("ascii"))
    assert replay.rows["61"][0] == "RESERVE"
    assert not replay.gate()  # no settlement is not evidence of no dispatch
    assert not replay.append("RESERVE", "61", SPEC, "0")


def test_temp_replay_retains_uncertainty_and_exact_native_genesis(tmp_path):
    path = tmp_path / "journal"
    path.write_bytes(HEADER.encode("ascii"))
    journal = Journal(path.read_bytes().decode("ascii"))
    assert journal.append("RESERVE", "61", SPEC, "0")
    path.write_bytes(journal.wire.encode("ascii"))
    assert path.read_bytes().startswith(HEADER.encode("ascii"))
    assert not Journal(path.read_bytes().decode("ascii")).gate()
    with path.open("ab") as stream:
        stream.write(b"3|LIVE|61")  # torn settlement; never repair/truncate
    assert not Journal(path.read_bytes().decode("ascii")).gate()


@pytest.mark.parametrize("number", [math.nextafter(1.0, 2.0), 1e-200, 1e200, 0.1])
def test_float_wire_roundtrips_losslessly(number):
    text = format(number, ".17g")
    assert float(text).hex() == number.hex()
    journal = Journal()
    spec = f"SELL,{text},1,2,0.10000000000000001,0,50"
    assert journal.append("RESERVE", "61", spec, "0")
    assert Journal(journal.wire).rows["61"][1] == spec


def test_bound_duplicates_and_new_intents_during_uncertainty():
    journal = Journal()
    assert journal.append("RESERVE", "61", SPEC, "0")
    assert not journal.append("RESERVE", "62", SPEC, "0")
    for count in (MAX_INTENTS - 1, MAX_INTENTS):
        journal = Journal()
        # Seed synthetic terminal rows directly: exercise the boundary without
        # quadratic wire concatenation or manufacturing a 128-MiB test file.
        journal.rows = {f"id-{index}".encode().hex(): ("REJECTED", SPEC, "0")
                        for index in range(count)}
        assert journal.append("RESERVE", "7a", SPEC, "0") == (count < MAX_INTENTS)


@pytest.mark.parametrize("tail", [
    record(1, "CTX", "313233", "-", "0") * 2,
    record(2, "CTX", "313233", "-", "0"),
    record(1, "CTX", "313233", "-", "0") + record(2, "RESERVE", "00", SPEC, "0"),
    record(1, "CTX", "313233", "-", "0").replace("CTX", "CXX"),
])
def test_checked_wire_rejects_duplicate_sequence_non_ascii_id_and_checksum(tail):
    assert not Journal(HEADER + tail).gate()


def test_byte_capacity_refuses_and_latches_without_allocating_huge_wire():
    class FullWire(str):
        def __len__(self):
            return MAX_BYTES

    journal = Journal()
    journal.wire = FullWire(journal.wire)
    assert not journal.append("RESERVE", "61", SPEC, "0")
    assert journal.bad and not journal.gate()
    assert not journal.append("RESERVE", "62", SPEC, "0")
    source = KERNEL.read_text()
    assert "RtbPending_offset + (ulong)length > RtbPending_MAX_BYTES" in source
    assert "length > RtbPending_MAX_RECORD" in source


def test_identity_binding_is_additive_immutable_and_required_for_native_observation():
    journal = Journal()
    assert journal.append("RESERVE", "61", SPEC, "0")
    assert journal.append("BIND", "61", SPEC + ",1700000000123", "42")
    assert not journal.gate()  # binding alone is not confirmed LIVE
    replay = Journal(journal.wire)
    assert replay.bindings["61"] == ("42", 1700000000123)
    assert replay.append("LIVE", "61", SPEC, "42")
    assert replay.rows["61"][1] == SPEC
    assert not replay.append("BIND", "61", SPEC + ",1700000000124", "42")


@pytest.mark.parametrize("setup,ticket", [("0", "42"), ("01", "42"), ("1", "0"),
                                         (str(2**64), "42")])
def test_invalid_identity_binding_never_grants_authority(setup, ticket):
    journal = Journal()
    assert journal.append("RESERVE", "61", SPEC, "0")
    assert not journal.append("BIND", "61", SPEC + "," + setup, ticket)
    assert not journal.gate()


def test_bound_ticket_cannot_change_between_binding_and_live():
    journal = Journal()
    assert journal.append("RESERVE", "61", SPEC, "0")
    assert journal.append("BIND", "61", SPEC + ",1", "42")
    assert not journal.append("LIVE", "61", SPEC, "43")


def test_kernel_journal_is_executable_internal_authority():
    source = KERNEL.read_text()
    for name in ("Open", "ReadCandidate", "Reserve", "Settle", "Gate", "Append", "Apply"):
        assert f"RtbPending_{name}(" in source
    for contract in ("RTB_PENDING_V1|", "TERMINAL_COMMONDATA_PATH", "FILE_COMMON",
                     "FILE_BIN", "FileFlush(", "FileReadArray(", "FileWriteArray(",
                     "FileSize(", "FileTell(", "GetLastError()", 'StringFormat("%.17g"',
                     "1844674407370955161", "CANCEL_RESERVE", "RtbPending_MAX_BYTES"):
        assert contract in source
    pending = source[source.index("// K2b1") :]
    assert "FILE_SHARE" not in pending
    assert "FileDelete(" not in pending
    assert "StringToInteger(" not in pending
    assert "DoubleToString(" not in pending
