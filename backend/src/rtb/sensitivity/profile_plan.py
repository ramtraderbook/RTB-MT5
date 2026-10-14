"""Frozen OAT geometry, not an authority receipt; native admission binds its source."""
from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass

from rtb.optimization.errors import OptimizationError
from rtb.optimization.profile_domains import percent_domain
from rtb.optimization.profile_plan import _baseline, _typed, canonical, digest
from rtb.sensitivity.errors import GridSpecError
from rtb.sensitivity.models import GridPoint
from rtb.sensitivity.profile_config import MODE, PercentageOatConfig


class OatBudgetInsufficiency(GridSpecError):
    """All requested coverage is retained; no point is admitted for execution."""

    def __init__(self, metadata: dict[str, object]):
        self.metadata_json = canonical(metadata)
        super().__init__(
            f"percentage OAT budget insufficient: {metadata['N']} required, "
            f"cap {metadata['budget']}; no axis dropped or point dispatched; "
            f"requested_axes={canonical(metadata['declared_axis_order'])}; "
            f"unexecuted_coverage={canonical(metadata['unexecuted_coverage'])}"
        )

    def metadata(self) -> dict[str, object]:
        return json.loads(self.metadata_json)


@dataclass(frozen=True, slots=True)
class PercentageOatPlan:
    envelope_json: str

    def envelope(self) -> dict[str, object]:
        return json.loads(self.envelope_json)

    def grid(self) -> tuple[GridPoint, ...]:
        return tuple(GridPoint(
            index=point["index"], param_name=point["param_name"],
            offset=point["offset"], params=point["params"],
        ) for point in self.envelope()["points"])


def build_percentage_oat_plan(
    stage_params: Mapping[str, object], config: PercentageOatConfig, *,
    anchor_provenance: Mapping[str, object] | None = None,
) -> PercentageOatPlan:
    """Caller context is metadata, never proof. Driver/gate own native authentication."""
    try:
        base = _baseline(stage_params)
        items = {item.name: item for item in config.eligible_parameters}
        for item in items.values():
            expected = int if item.numeric_type == "int" else float
            value = base.get(item.name)
            if type(value) is not expected or not item.min_value <= value <= item.max_value:
                raise GridSpecError("OAT stage anchor differs from eligibility type/legal bounds")
        domains = [percent_domain(base[axis.name], axis, items[axis.name])
                   for axis in sorted(config.perturbations, key=lambda axis: axis.name)]
    except OptimizationError as error:
        raise GridSpecError(str(error)) from error
    total = 1 + sum(len(domain["values"]) - 1 for domain in domains)
    declared = asdict(config)
    document = {
        "schema_version": 1, "mode": MODE, "declared_config": declared,
        "config_digest": digest(declared), "effective_anchor": _typed(base),
        "anchor_provenance": (dict(anchor_provenance) if anchor_provenance is not None
                              else {"source": "supplied-map;native-authentication-required"}),
        "domains": domains, "declared_axis_order": [axis.name for axis in config.perturbations],
        "N": str(total), "P": 0, "A": 0, "C": 0, "budget": config.max_grid_points,
        "execution": "not_started", "points": [],
        "unexecuted_coverage": {domain["name"]: domain["values"] for domain in domains},
        "planned_hits": {domain["name"]: [0] * len(domain["values"]) for domain in domains},
    }
    if total > config.max_grid_points:
        document["status"] = "budget_insufficient"
        raise OatBudgetInsufficiency(document)
    points = [GridPoint(0, None, 0, base)]
    for domain in domains:
        values, name = domain["values"], domain["name"]
        center = values.index(base[name])
        for position, value in enumerate(values):
            if position == center:
                continue
            points.append(GridPoint(len(points), name, position - center, {**base, name: value}))
    document.update(
        P=total, status="planned", selection="full",
        points=[{**point.to_dict(), "point_id": digest({
            "mode": MODE, "config_digest": document["config_digest"],
            "effective_anchor": document["effective_anchor"], "point": point.to_dict(),
        })} for point in points],
    )
    document["planned_hits"] = {
        domain["name"]: [sum(point.params[domain["name"]] == value for point in points)
                         for value in domain["values"]] for domain in domains
    }
    document["plan_digest"] = digest(document)
    return PercentageOatPlan(canonical(document))
