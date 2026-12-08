"""Read-only retrospective calibration; prototypes are not production promotion rules."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import statistics
import sys
from collections import Counter
from contextlib import closing
from dataclasses import replace
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path

# Prefer this checkout's implementation over an installed package from another checkout.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "src"))

from rtb.optimization.config import PromotionPolicyV1  # noqa: E402
from rtb.optimization.models import ScreeningPointV1  # noqa: E402
from rtb.optimization.promotion import promote_stable_diverse  # noqa: E402

WORKTREE = Path(__file__).resolve().parents[1]


def _main_checkout(worktree):
    marker = worktree / ".git"
    if not marker.is_file():
        return worktree
    content = marker.read_text(encoding="utf-8").strip()
    if not content.startswith("gitdir: "):
        return worktree
    gitdir = (worktree / content[8:]).resolve()
    common = gitdir / "commondir"
    if not common.is_file():
        return worktree
    return (gitdir / common.read_text(encoding="utf-8").strip()).resolve().parent


REPOSITORY = _main_checkout(WORKTREE)
MAIN_VAR = REPOSITORY / "backend" / "var"
STAGE = "SCREENING_MODEL1_M1_OHLC"


def open_read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def replay_frozen(points, policy):
    return promote_stable_diverse(points, policy)


def _coordinates(point, policy):
    params = json.loads(point.parameters_json)
    return tuple((Decimal(str(params[name])) - Decimal(bounds[0])) /
                 (Decimal(bounds[1]) - Decimal(bounds[0]))
                 for name, bounds in sorted(policy.normalization_bounds.items()))


def _distance(left, right):
    return sum(((a - b) ** 2 for a, b in zip(left, right, strict=True)), Decimal(0))


def v2_policy(policy):
    return replace(policy, plateau_radius="0.5", plateau_epsilon="0", minimum_neighbours=0,
                   plateau_version="zone-median-v2",
                   diversity_version="normalized-farthest-floor-v2",
                   second_floor_fraction="0.5", tie_order=None)


def replay_variant(points, policy, variant):
    if variant == "V2":
        return tuple(p.ordinal for p in promote_stable_diverse(points, v2_policy(policy)).shortlist)
    radius = Decimal("0.75" if variant == "V2-S1@0.75" else "0.5")
    if variant not in ("V2-S1@0.75", "V2-shrink"):
        raise ValueError("unsupported prototype")
    quantum = Decimal(policy.quantum)
    values = [(p, Decimal(p.objective).quantize(quantum, rounding=ROUND_HALF_EVEN),
               _coordinates(p, policy)) for p in points if p.selectable]
    if not values:
        return ()
    overall = statistics.median(v[1] for v in values)
    entries = []
    for point, objective, coords in values:
        zone = [other[1] for other in values if _distance(coords, other[2]) <= radius ** 2]
        score = statistics.median(zone).quantize(quantum, rounding=ROUND_HALF_EVEN)
        isolated = len(zone) == 1
        if variant == "V2-shrink" and isolated:
            score = min(objective, overall).quantize(quantum, rounding=ROUND_HALF_EVEN)
        entries.append((point, objective, coords, score, isolated))
    supported = variant != "V2-shrink" and any(not e[4] for e in entries)
    def key(item):
        return (supported and item[4], -item[3], -item[1], item[0].parameters_json)
    first = min(entries, key=key)
    remaining = [e for e in entries if e[0].ordinal != first[0].ordinal and
                 (first[1] <= 0 or e[1] >= first[1] * Decimal("0.5"))]
    if not remaining or policy.shortlist_k == 1:
        return (first[0].ordinal,)
    second = min(remaining, key=lambda e: (-_distance(e[2], first[2]), *key(e)[1:]))
    return first[0].ordinal, second[0].ordinal


def load_database(path):
    """Fetch a consistent snapshot, then close the connection before analysis."""
    snapshots, skipped = [], []
    try:
        with closing(open_read_only(path)) as conn:
            conn.execute("BEGIN")
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
            required = {"candidates", "staged_optimization_plans", "staged_attempt_dispatches",
                        "staged_attempt_outcomes", "staged_promotions"}
            missing = sorted(required - tables)
            if missing:
                return [], [f"{path}: missing tables: {', '.join(missing)}"]
            plans = conn.execute(
                "SELECT p.candidate_id,c.candidate_id,p.plan_json,p.plan_sha256 "
                "FROM staged_optimization_plans p LEFT JOIN candidates c ON c.id=p.candidate_id "
                "ORDER BY p.candidate_id"
            ).fetchall()
            if not plans:
                return [], [f"{path}: no staged optimization plans"]
            for candidate_id, name, plan_json, plan_id in plans:
                rows = conn.execute(
                    "SELECT d.point_ordinal,d.attempt_ordinal,d.dispatch_id,"
                    "o.status,o.outcome_json "
                    "FROM staged_attempt_dispatches d LEFT JOIN staged_attempt_outcomes o "
                    "ON o.dispatch_id=d.dispatch_id WHERE d.candidate_id=? AND d.stage=? "
                    "ORDER BY d.point_ordinal,d.attempt_ordinal", (candidate_id, STAGE),
                ).fetchall()
                recoveries = (conn.execute(
                    "SELECT dispatch_id,replacement_dispatch_id FROM staged_attempt_recoveries "
                    "WHERE kind='ABANDONED'"
                ).fetchall() if "staged_attempt_recoveries" in tables else [])
                promotion = conn.execute(
                    "SELECT plan_sha256,shortlist_json,promotion_sha256 FROM staged_promotions "
                    "WHERE candidate_id=?", (candidate_id,)
                ).fetchone()
                revalidation = (conn.execute(
                    "SELECT shortlist_position,model1_ordinal,model1_objective,model4_objective,"
                    "verdict FROM decisive_revalidation_attempts WHERE candidate_id=? "
                    "ORDER BY shortlist_position", (candidate_id,)
                ).fetchall() if "decisive_revalidation_attempts" in tables else [])
                snapshots.append(dict(database=str(path), name=name or str(candidate_id),
                                      plan_json=plan_json, plan_id=plan_id, rows=rows,
                                      recoveries=recoveries, promotion=promotion,
                                      revalidation=revalidation))
    except (sqlite3.Error, OSError) as exc:
        skipped.append(f"{path}: {exc}")
    return snapshots, skipped


def _load_candidate(snapshot):
    item = dict(snapshot)
    plan = json.loads(item["plan_json"])
    raw = plan["points"]
    p = plan["promotion_policy"]
    policy = PromotionPolicyV1(**{**p, "normalization_bounds": {
        k: tuple(v) for k, v in p["normalization_bounds"].items()},
        "tie_order": tuple(p["tie_order"])})
    by_ordinal = {}
    for row in item["rows"]:
        by_ordinal.setdefault(row[0], []).append(row)
    item.update(plan=plan, policy=policy,
                measured=sum(rows[-1][3] == "PASS" and rows[-1][4] is not None
                             for rows in by_ordinal.values()), points=(), reason=None,
                persisted=None, replay=None, mismatch=False)
    if not raw or set(by_ordinal) != set(range(len(raw))):
        item.update(category="incomplete", reason="missing planned points")
        return item
    points = []
    for ordinal, params in enumerate(raw):
        attempts = by_ordinal[ordinal]
        for old, new in zip(attempts, attempts[1:], strict=False):
            if old[3] is None and (old[2], new[2]) not in item["recoveries"]:
                item.update(category="rejected", reason=f"point {ordinal} retry lineage")
                return item
        row = attempts[-1]
        if row[3] != "PASS" or row[4] is None:
            item.update(category="incomplete", reason=f"point {ordinal} status {row[3]}")
            return item
        outcome = json.loads(row[4])
        objective = Decimal(str(outcome["objective"]))
        if not objective.is_finite() or type(outcome.get("selectable")) is not bool:
            item.update(category="incomplete", reason=f"point {ordinal} invalid outcome")
            return item
        points.append(ScreeningPointV1(ordinal, params, str(objective), outcome["selectable"]))
    item["points"] = tuple(points)
    item["measured"] = len(points)
    promo = item["promotion"]
    if promo:
        plan_id, encoded, digest = promo
        if plan_id != item["plan_id"] or hashlib.sha256(encoded.encode()).hexdigest() != digest:
            item.update(category="rejected", reason="promotion plan or digest mismatch")
            return item
        item["persisted"] = json.loads(encoded)
        item["replay"] = json.loads(replay_frozen(item["points"], policy).canonical_json())
        item["mismatch"] = any(item["persisted"].get(key) != item["replay"].get(key)
                               for key in ("shortlist", "screening_root_sha256", "policy_sha256"))
        item["category"] = "promoted"
    else:
        item["category"] = "no_promotion" if any(p.selectable for p in points) else "no_selectable"
    item["revalidation"] = [
        dict(position=r[0], ordinal=r[1], model1_objective=r[2],
             model4_objective=r[3], verdict=r[4]) for r in item["revalidation"]]
    return item


def _rank(points, ordinal):
    value = Decimal(points[ordinal].objective)
    return 1 + sum(Decimal(p.objective) > value for p in points if p.selectable)


def grid_size_band(count):
    if count < 0:
        raise ValueError("measured count must be non-negative")
    if count == 0:
        return "0"
    if count == 1:
        return "1"
    if count < 10:
        return "2-9"
    if count < 25:
        return "10-24"
    return "25+"


def _identity(item):
    return tuple(sorted((json.dumps(json.loads(p.parameters_json), sort_keys=True,
                                   separators=(",", ":")),
                         Decimal(p.objective), p.selectable) for p in item["points"]))


def _reference(item):
    return {"database": item["database"], "name": item["name"]}


def _stats(values):
    return [float(statistics.median(values)), float(max(values))] if values else None


def _analyse(item):
    points, policy = item["points"], item["policy"]
    selectable = [p for p in points if p.selectable]
    frozen = [p["ordinal"] for p in item["persisted"]["shortlist"]]
    if not frozen:
        return None
    coords = {p.ordinal: _coordinates(p, policy) for p in selectable}
    variants = {}
    for name in ("V2", "V2-S1@0.75", "V2-shrink"):
        selected = replay_variant(points, policy, name)
        radius = Decimal("0.75" if name == "V2-S1@0.75" else "0.5")
        isolated = not any(p.ordinal != selected[0] and
                           _distance(coords[p.ordinal], coords[selected[0]]) <= radius ** 2
                           for p in selectable)
        variants[name] = dict(shortlist=selected, changed=selected[0] != frozen[0],
                              isolated=isolated,
                              rank1=_rank(points, selected[0]) / len(selectable),
                              rank2=_rank(points, selected[1]) / len(selectable)
                              if len(selected) > 1 else None)
    evidence = next((r["verdict"] for r in item["revalidation"]
                     if r["position"] == 1 and r["ordinal"] == frozen[0]
                     and r["verdict"] in ("PASS", "FAIL")), None)
    return dict(variants=variants, model4=evidence)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, action="append", default=[],
                        help="Additional read-only database")
    parser.add_argument("--root", type=Path, action="append", default=[],
                        help="Additional root containing missions and pilots (repeatable)")
    parser.add_argument("--no-default-roots", action="store_true",
                        help="Search only explicitly supplied roots and databases")
    parser.add_argument("--json", type=Path, help="New output file outside the repository")
    args = parser.parse_args(argv)
    if args.json:
        output = args.json.resolve()
        if output.is_relative_to(REPOSITORY.resolve()) or output.is_relative_to(WORKTREE):
            parser.error("--json must be outside the repository")
        if output.exists():
            parser.error("--json must name a new file")
    paths = {p.resolve() for p in args.db if "db-backups" not in p.parts}
    for root in (*(() if args.no_default_roots else (MAIN_VAR,)), *args.root):
        for folder in (root / "missions", root / "pilots"):
            if folder.is_dir():
                paths.update(p.resolve() for p in folder.rglob("research.db")
                             if "db-backups" not in p.parts)
    snapshots, skipped = [], []
    for path in sorted(paths):
        found, missing = load_database(path)
        snapshots.extend(found)
        skipped.extend(missing)
    items = []
    for snapshot in snapshots:
        try:
            items.append(_load_candidate(snapshot))
        except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
            skipped.append(f"{snapshot['database']} candidate {snapshot['name']}: {exc}")
    groups_by_key = {}
    incomplete = []
    for item in items:
        if not item["points"]:
            incomplete.append(item)
            continue
        groups_by_key.setdefault(_identity(item), []).append(item)
    groups, conflicts, mismatches = [], [], []
    for members in groups_by_key.values():
        members.sort(key=lambda c: (c["category"] != "promoted", not bool(c["revalidation"]),
                                    c["database"], c["name"]))
        item = members[0]
        shortlists = {json.dumps(m["persisted"]["shortlist"], sort_keys=True)
                      for m in members if m["persisted"] is not None}
        if len(shortlists) > 1:
            conflicts.append([_reference(m) for m in members])
        for member in members:
            if member["mismatch"]:
                mismatches.append(_reference(member))
        analysis = _analyse(item) if item["category"] == "promoted" else None
        groups.append(dict(**_reference(item), category=item["category"],
                           reason=item["reason"], measured=item["measured"],
                           band=grid_size_band(item["measured"]),
                           members=[dict(**_reference(m), category=m["category"],
                                         reason=m["reason"], persisted=m["persisted"])
                                    for m in members],
                           persisted=item["persisted"], replay=item["replay"],
                           revalidation=item["revalidation"], analysis=analysis,
                           points=[dict(ordinal=p.ordinal, parameters=p.parameters_json,
                                        objective=p.objective, selectable=p.selectable)
                                   for p in item["points"]]))
    bands = ("0", "1", "2-9", "10-24", "25+")
    categories = ("promoted", "no_selectable", "no_promotion", "rejected", "incomplete")
    print("READ-ONLY zone calibration; groups by measured grid; "
          "objective ranks are competition ranks.")
    for band in bands:
        counts = Counter(g["category"] for g in groups if g["band"] == band)
        counts.update(x["category"] for x in incomplete
                      if grid_size_band(x["measured"]) == band)
        print(band + ": " + " ".join(f"{c}={counts[c]}" for c in categories))
    for band in bands[2:]:
        selected = [g for g in groups if g["band"] == band and g["analysis"]]
        if not selected:
            continue
        print(f"Band {band}: promoted={len(selected)}")
        print("variant | changed | isolated | rank1 median/worst | finalist2 | rank2 median/worst")
        print("Model4 evidence for the FROZEN pick only: kept PASS/FAIL; changed PASS/FAIL")
        for name in ("V2", "V2-S1@0.75", "V2-shrink"):
            rows = [(g["analysis"]["variants"][name], g["analysis"]["model4"])
                    for g in selected]
            counts = Counter((r["changed"], verdict) for r, verdict in rows if verdict)
            seconds = [r["rank2"] for r, _ in rows if r["rank2"] is not None]
            label = name + (" (production)" if name == "V2" else " (prototype)")
            print(f"{label} | {sum(r['changed'] for r, _ in rows)}/{len(rows)} | "
                  f"{sum(r['isolated'] for r, _ in rows)}/{len(rows)} | "
                  f"{_stats([r['rank1'] for r, _ in rows])} | {len(seconds)}/{len(rows)} | "
                  f"{_stats(seconds)} | {counts[False, 'PASS']}/{counts[False, 'FAIL']}; "
                  f"{counts[True, 'PASS']}/{counts[True, 'FAIL']}")
    print(f"Conflicting groups: {len(conflicts)}")
    for group in conflicts[:10]:
        print("CONFLICT " + json.dumps(group, sort_keys=True))
    print(f"R0 mismatches: {len(mismatches)}")
    for mismatch in mismatches[:10]:
        print("MISMATCH " + json.dumps(mismatch, sort_keys=True))
    print(f"Skipped databases/candidates: {len(skipped)}")
    reasons = Counter(entry.split(": ", 1)[-1] for entry in skipped)
    for reason, count in sorted(reasons.items()):
        print(f"SKIPPED {count}: {reason}")
    if args.json:
        with args.json.open("x", encoding="utf-8") as file:
            json.dump(dict(groups=groups, incomplete=[dict(**_reference(x), category=x["category"],
                      measured=x["measured"], reason=x["reason"]) for x in incomplete],
                      skipped=skipped, conflicts=conflicts, mismatches=mismatches),
                      file, indent=2, allow_nan=False)
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
