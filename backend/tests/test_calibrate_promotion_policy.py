"""Read-only calibration prototype contract."""

import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

from rtb.optimization.config import PromotionPolicyV1
from rtb.optimization.models import ScreeningPointV1
from rtb.optimization.promotion import promote_stable_diverse

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "calibrate_promotion_policy.py"


@pytest.fixture
def calibration(tmp_path):
    spec = importlib.util.spec_from_file_location("calibrate_promotion_policy", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.MAIN_VAR = tmp_path / "default-empty"
    return module


@pytest.fixture
def policy():
    return PromotionPolicyV1(
        quantum="0.000001", normalization_bounds={"x": ("0", "2")},
        plateau_radius="1", plateau_epsilon="0", minimum_neighbours=0,
        shortlist_k=2, minimum_k=1, objective_name="test",
    )


def test_read_only_connection_preserves_database_and_rejects_writes(calibration, tmp_path):
    path = tmp_path / "research.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE sample (value INTEGER)")
    before = path.read_bytes(), path.stat().st_mtime_ns
    with calibration.open_read_only(path) as conn:
        assert conn.execute("SELECT count(*) FROM sample").fetchone()[0] == 0
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("INSERT INTO sample VALUES (1)")
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_production_v2_parity(calibration):
    policy = PromotionPolicyV1(
        quantum="0.000001", normalization_bounds={"x": ("0", "10")},
        plateau_radius="1", plateau_epsilon="0", minimum_neighbours=0,
        shortlist_k=2, minimum_k=1, objective_name="test",
    )
    points = tuple(ScreeningPointV1(i, f'{{"x":{x}}}', score, True)
                   for i, (x, score) in enumerate(((0, "100"), (8, "20"), (9, "20"))))
    assert calibration.replay_variant(points, policy, "V2")[0] == 1
    production = promote_stable_diverse(points, calibration.v2_policy(policy))
    assert calibration.replay_variant(points, policy, "V2") == tuple(
        point.ordinal for point in production.shortlist)


def test_incomplete_grid_measures_passes(calibration, policy, tmp_path):
    path = tmp_path / "research.db"
    seed_database(path, policy, incomplete=True)
    snapshots, _ = calibration.load_database(path)
    assert calibration._load_candidate(snapshots[0])["measured"] == 2


def test_representative_prefers_promotion_and_model4(calibration, policy, tmp_path):
    paths = [tmp_path / f"{letter}.db" for letter in "abc"]
    for path in paths:
        seed_database(path, policy)
    with sqlite3.connect(paths[0]) as conn:
        conn.execute("DELETE FROM staged_promotions")
    with sqlite3.connect(paths[1]) as conn:
        conn.execute("DELETE FROM decisive_revalidation_attempts")
    output = tmp_path / "groups.json"
    assert calibration.main(["--no-default-roots", *sum((["--db", str(p)] for p in paths), []),
                             "--json", str(output)]) == 0
    group = json.loads(output.read_text())["groups"][0]
    assert group["database"] == str(paths[2])
    assert len(group["members"]) == 3


@pytest.mark.parametrize("field", ["screening_root_sha256", "policy_sha256"])
def test_r0_detects_root_and_policy_mismatch(calibration, policy, tmp_path, field):
    path = tmp_path / "research.db"
    seed_database(path, policy)
    import hashlib
    with sqlite3.connect(path) as conn:
        row = conn.execute("SELECT shortlist_json FROM staged_promotions").fetchone()
        payload = json.loads(row[0])
        payload[field] = "wrong"
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        conn.execute("UPDATE staged_promotions SET shortlist_json=?, promotion_sha256=?",
                     (encoded, hashlib.sha256(encoded.encode()).hexdigest()))
    assert calibration.main(["--no-default-roots", "--db", str(path)]) == 1


def test_frozen_replay_uses_existing_rule(calibration, policy):
    points = tuple(
        ScreeningPointV1(i, f'{{"x":{i}}}', score, True)
        for i, score in enumerate(("10", "9", "4"))
    )
    assert calibration.replay_frozen(points, policy) == promote_stable_diverse(points, policy)


def test_skips_database_without_screening_tables(calibration, tmp_path, capsys):
    path = tmp_path / "research.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE unrelated (value INTEGER)")
    assert calibration.main(["--root", str(tmp_path), "--db", str(path)]) == 0
    output = capsys.readouterr().out
    assert "SKIPPED 1:" in output
    assert "skipped" in output.lower()
    assert "staged_optimization_plans" in output


def seed_database(path, policy, *, incomplete=False, mismatch=False):
    points = tuple(
        ScreeningPointV1(i, f'{{"x":{i}}}', score, True)
        for i, score in enumerate(("10", "8", "4"))
    )
    plan = {"points": [p.parameters_json for p in points],
            "promotion_policy": json.loads(policy.canonical_json()),
            "profile_plan": {"N": "3", "domains": [{"name": "x", "values": [0, 1, 2]}]}}
    promotion = json.loads(promote_stable_diverse(points, policy).canonical_json())
    if mismatch:
        promotion["shortlist"][0]["ordinal"] = 2
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE candidates (id INTEGER, candidate_id TEXT);
            CREATE TABLE staged_optimization_plans (candidate_id INTEGER, plan_json TEXT,
                plan_sha256 TEXT);
            CREATE TABLE staged_attempt_dispatches (dispatch_id TEXT, candidate_id INTEGER,
                stage TEXT, point_ordinal INTEGER, attempt_ordinal INTEGER);
            CREATE TABLE staged_attempt_outcomes (dispatch_id TEXT, status TEXT, outcome_json TEXT);
            CREATE TABLE staged_promotions (candidate_id INTEGER, shortlist_json TEXT,
                plan_sha256 TEXT, promotion_sha256 TEXT);
            CREATE TABLE decisive_revalidation_attempts (candidate_id INTEGER,
                shortlist_position INTEGER, model1_ordinal INTEGER, model1_objective REAL,
                model4_objective REAL, verdict TEXT);
        """)
        conn.execute("INSERT INTO candidates VALUES (1, 'candidate-a')")
        import hashlib

        encoded = json.dumps(promotion, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(encoded.encode()).hexdigest()
        conn.execute("INSERT INTO staged_optimization_plans VALUES (1, ?, 'plan')",
                     (json.dumps(plan),))
        conn.execute("INSERT INTO staged_promotions VALUES (1, ?, 'plan', ?)", (encoded, digest))
        conn.execute("INSERT INTO decisive_revalidation_attempts VALUES (1, 1, 0, 10, 9, 'PASS')")
        for p in points:
            conn.execute("INSERT INTO staged_attempt_dispatches VALUES (?, 1, ?, ?, 1)",
                         (str(p.ordinal), "SCREENING_MODEL1_M1_OHLC", p.ordinal))
            if not incomplete or p.ordinal != 2:
                conn.execute("INSERT INTO staged_attempt_outcomes VALUES (?, 'PASS', ?)",
                             (str(p.ordinal), json.dumps({"objective": p.objective,
                                                          "selectable": p.selectable})))


def test_cli_complete_and_incomplete_and_json(calibration, policy, tmp_path, capsys):
    complete, incomplete = tmp_path / "complete.db", tmp_path / "incomplete.db"
    seed_database(complete, policy)
    seed_database(incomplete, policy, incomplete=True)
    before = complete.read_bytes(), complete.stat().st_mtime_ns
    output_path = tmp_path / "out.json"
    assert calibration.main(["--root", str(tmp_path), "--db", str(complete),
                             "--db", str(incomplete), "--json", str(output_path)]) == 0
    output = capsys.readouterr().out
    data = json.loads(output_path.read_text())
    assert "incomplete" in output.lower()
    assert len(data["groups"]) == 1
    assert data["groups"][0]["revalidation"][0]["model4_objective"] == 9
    assert not data["mismatches"]
    assert (complete.read_bytes(), complete.stat().st_mtime_ns) == before


def test_root_discovers_missions_and_excludes_backups(calibration, policy, tmp_path, capsys):
    mission = tmp_path / "missions" / "one" / "research.db"
    backup = tmp_path / "missions" / "db-backups" / "research.db"
    mission.parent.mkdir(parents=True)
    backup.parent.mkdir(parents=True)
    seed_database(mission, policy)
    seed_database(backup, policy)
    assert calibration.main(["--root", str(tmp_path)]) == 0
    output = capsys.readouterr().out
    assert "promoted=1" in output
    assert str(backup) not in output


def test_frozen_mismatch_is_loud_and_nonzero(calibration, policy, tmp_path, capsys):
    path = tmp_path / "research.db"
    seed_database(path, policy, mismatch=True)
    assert calibration.main(["--root", str(tmp_path), "--db", str(path)]) != 0
    assert "MISMATCH" in capsys.readouterr().out


@pytest.mark.parametrize(("count", "expected"), [
    (1, "1"), (2, "2-9"), (9, "2-9"), (10, "10-24"), (24, "10-24"),
    (25, "25+"),
])
def test_grid_size_band_boundaries(calibration, count, expected):
    assert calibration.grid_size_band(count) == expected


def test_no_default_roots_ignores_default_database(calibration, policy, tmp_path, capsys):
    default_db = calibration.MAIN_VAR / "missions" / "default" / "research.db"
    default_db.parent.mkdir(parents=True)
    seed_database(default_db, policy)
    assert calibration.main(["--no-default-roots", "--root", str(tmp_path / "empty")]) == 0
    assert "promoted=0" in capsys.readouterr().out


def test_categories_and_duplicate_conflict(calibration, policy, tmp_path, capsys):
    paths = [tmp_path / f"{i}.db" for i in range(6)]
    for path in paths:
        seed_database(path, policy)
    with sqlite3.connect(paths[1]) as conn:
        conn.execute("DELETE FROM staged_promotions")
        conn.execute("UPDATE staged_attempt_outcomes SET outcome_json=? WHERE dispatch_id='0'",
                     (json.dumps({"objective": "11", "selectable": True}),))
    with sqlite3.connect(paths[2]) as conn:
        conn.execute("DELETE FROM staged_promotions")
        conn.execute("UPDATE staged_attempt_outcomes SET outcome_json=?",
                     (json.dumps({"objective": "1", "selectable": False}),))
    with sqlite3.connect(paths[3]) as conn:
        conn.execute("UPDATE staged_promotions SET plan_sha256='wrong'")
        conn.execute("UPDATE staged_attempt_outcomes SET outcome_json=? WHERE dispatch_id='0'",
                     (json.dumps({"objective": "12", "selectable": True}),))
    with sqlite3.connect(paths[4]) as conn:
        conn.execute("DELETE FROM staged_attempt_outcomes WHERE dispatch_id='2'")
    seed = paths[5]
    with sqlite3.connect(seed) as conn:
        row = conn.execute("SELECT shortlist_json FROM staged_promotions").fetchone()[0]
        payload = json.loads(row)
        payload["shortlist"].reverse()
        import hashlib
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        conn.execute("UPDATE staged_promotions SET shortlist_json=?, promotion_sha256=?",
                     (encoded, hashlib.sha256(encoded.encode()).hexdigest()))
    output = tmp_path / "detail.json"
    calibration.main(["--no-default-roots", *sum((["--db", str(p)] for p in paths), []),
                      "--json", str(output)])
    data = json.loads(output.read_text())
    assert len(data["conflicts"]) == 1
    assert {g["category"] for g in data["groups"]} >= {
        "promoted", "no_selectable", "no_promotion", "rejected"}
    assert "incomplete" in capsys.readouterr().out


def test_broken_retry_is_rejected(calibration, policy, tmp_path):
    path = tmp_path / "research.db"
    seed_database(path, policy)
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM staged_attempt_outcomes WHERE dispatch_id='0'")
        conn.execute("INSERT INTO staged_attempt_dispatches VALUES ('retry', 1, ?, 0, 2)",
                     ("SCREENING_MODEL1_M1_OHLC",))
        conn.execute("INSERT INTO staged_attempt_outcomes VALUES ('retry', 'PASS', ?)",
                     (json.dumps({"objective": "10", "selectable": True}),))
    snapshots, skipped = calibration.load_database(path)
    assert not skipped
    item = calibration._load_candidate(snapshots[0])
    assert item["category"] == "rejected"
    assert "retry lineage" in item["reason"]


def test_bad_promotion_digest_is_rejected(calibration, policy, tmp_path):
    path = tmp_path / "research.db"
    seed_database(path, policy)
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE staged_promotions SET promotion_sha256='wrong'")
    snapshots, skipped = calibration.load_database(path)
    assert not skipped
    item = calibration._load_candidate(snapshots[0])
    assert item["category"] == "rejected"
    assert "digest" in item["reason"]


def test_duplicate_grids_count_once(calibration, policy, tmp_path, capsys):
    paths = [tmp_path / "a.db", tmp_path / "b.db"]
    for path in paths:
        seed_database(path, policy)
    output = tmp_path / "groups.json"
    assert calibration.main(["--no-default-roots", "--db", str(paths[0]),
                             "--db", str(paths[1]), "--json", str(output)]) == 0
    data = json.loads(output.read_text())
    assert len(data["groups"]) == 1
    assert len(data["groups"][0]["members"]) == 2
    assert data["groups"][0]["database"] == str(paths[0])
    assert "promoted=1" in capsys.readouterr().out


def test_summary_is_compact(calibration, policy, tmp_path, capsys):
    args = ["--no-default-roots"]
    for i in range(30):
        path = tmp_path / f"{i}.db"
        seed_database(path, policy)
        args += ["--db", str(path)]
    calibration.main(args)
    assert len(capsys.readouterr().out.splitlines()) <= 120


def test_json_rejects_repository_paths(calibration, tmp_path):
    path = tmp_path / "research.db"
    sqlite3.connect(path).close()
    with pytest.raises(SystemExit):
        calibration.main(["--db", str(path), "--json", str(SCRIPT.parent / "out.json")])
