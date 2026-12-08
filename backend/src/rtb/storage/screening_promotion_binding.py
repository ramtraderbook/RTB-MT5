"""Bind persisted promotion evidence without importing the selection engine."""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal, InvalidOperation


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def screening_root(document, outcomes):
    points = document["points"]
    if not isinstance(points, list) or set(outcomes) != set(range(len(points))):
        raise ValueError("screening outcomes are incomplete")
    rows = []
    for ordinal, parameters_json in enumerate(points):
        raw = outcomes[ordinal].get("objective")
        try:
            objective = Decimal(str(raw))
        except (InvalidOperation, TypeError) as exc:
            raise ValueError("invalid objective") from exc
        if not objective.is_finite():
            raise ValueError("invalid objective")
        rows.append({"objective": str(objective), "ordinal": ordinal,
                     "parameters_json": parameters_json,
                     "selectable": outcomes[ordinal].get("selectable") is True})
    return hashlib.sha256(canonical(rows).encode()).hexdigest()


def bind_promotion(document, promotion, points, outcomes):
    policy = json.loads(promotion[2])
    if canonical(policy) != canonical(document["promotion_policy"]):
        raise ValueError("promotion policy differs")
    root = screening_root(document, outcomes)
    for ordinal, parameters_json in enumerate(document["points"]):
        if points[ordinal]["parameters"] != json.loads(parameters_json):
            raise ValueError("displayed point identity differs")
    payload = json.loads(promotion[3])
    if (promotion[1] != root or payload["screening_root_sha256"] != root
            or payload["policy_sha256"] != hashlib.sha256(canonical(policy).encode()).hexdigest()):
        raise ValueError("promotion root or policy differs")
    shortlist = payload["shortlist"]
    if not isinstance(shortlist, list) or not shortlist:
        raise ValueError("promotion shortlist is malformed")
    finalists = []
    seen = set()
    for position, finalist in enumerate(shortlist, 1):
        ordinal = finalist["ordinal"]
        if type(ordinal) is not int or ordinal in seen:
            raise ValueError("invalid finalist ordinal")
        seen.add(ordinal)
        point = points[ordinal]
        parameters = json.loads(finalist["parameters_json"])
        if (point["status"] != "PASS" or point["selectable"] is not True
                or point["parameters"] != parameters):
            raise ValueError("finalist identity differs")
        finalists.append({"shortlist_position": position, "ordinal": ordinal,
                          "parameters": parameters})
    return finalists
