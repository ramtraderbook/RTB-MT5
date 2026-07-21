"""The only `mlflow`-calling module in `rtb.tracking` (Phase 8c, change
`phase-8c-mlflow-tracking`).

`log_candidate_run()` logs one already-computed candidate evidence chain
as exactly one MLflow run, grouped under one MLflow experiment per
campaign (design decision "Naming" -- experiment name =
`campaign.campaign_id`, run name = `candidate.candidate_id`). It never
mutates any of its inputs and never recomputes anything the caller
already computed -- `translate.py` supplies every param/metric/tag/
artifact value verbatim."""

from __future__ import annotations

from pathlib import Path

import mlflow
from mlflow.tracking import MlflowClient

from rtb.campaign.manifest import build_manifest, canonical_manifest_json
from rtb.storage.campaigns import (
    Campaign,
    Candidate,
    MonteCarloResultRecord,
    OOSResult,
    SensitivityResultRecord,
    WalkForwardResultRecord,
)
from rtb.storage.repositories import Strategy
from rtb.tracking import translate
from rtb.tracking.store import DEFAULT_TRACKING_ROOT, configure_tracking

__all__ = ["log_candidate_run"]


def _resolve_experiment_id(client: MlflowClient, experiment_name: str) -> str:
    """Get-or-create the MLflow experiment named `experiment_name`
    (`campaign.campaign_id`) -- so every candidate belonging to the same
    campaign lands under the same experiment, never a new one per
    call."""
    experiment = client.get_experiment_by_name(experiment_name)
    if experiment is not None:
        return experiment.experiment_id
    return client.create_experiment(experiment_name)


def log_candidate_run(
    *,
    strategy: Strategy,
    campaign: Campaign,
    candidate: Candidate,
    oos: OOSResult,
    walk_forward: WalkForwardResultRecord,
    sensitivity: SensitivityResultRecord,
    monte_carlo: MonteCarloResultRecord,
    code_sha256: str | None = None,
    backtest_run_hash: str | None = None,
    tracking_root: str | Path = DEFAULT_TRACKING_ROOT,
) -> str:
    """Log one candidate's full evidence chain (OOS + walk-forward +
    sensitivity + Monte-Carlo) as exactly one MLflow run, and return its
    `run_id`.

    When `code_sha256` is supplied, also logs `manifest.json` -- the
    SAME canonical bytes `rtb.campaign.manifest.build_manifest()` /
    `canonical_manifest_json()` would produce for an approved-package
    freeze, so the artifact re-hashes to `package_sha256` exactly as it
    would in `rtb.storage.campaigns.ApprovedPackageRecord` (design
    decision "Manifest artifact"). Both `build_manifest()` and
    `canonical_manifest_json()` are PURE -- no DB/clock access, no
    mutation -- so calling them here introduces no new side effect.

    `tracking_root` defaults to `store.DEFAULT_TRACKING_ROOT`; tests
    MUST pass an explicit `tmp_path`-derived root (cwd guard, spec
    `experiment-tracking` requirement "Local, gitignored tracking
    store")."""
    configure_tracking(tracking_root)
    client = MlflowClient()
    experiment_id = _resolve_experiment_id(client, campaign.campaign_id)

    params = translate.run_params(strategy, campaign, candidate)
    metrics = translate.run_metrics(
        oos=oos, walk_forward=walk_forward, sensitivity=sensitivity, monte_carlo=monte_carlo
    )
    tags = translate.run_tags(
        strategy=strategy, code_sha256=code_sha256, backtest_run_hash=backtest_run_hash
    )
    artifacts = translate.verbatim_artifacts(
        oos=oos, walk_forward=walk_forward, sensitivity=sensitivity, monte_carlo=monte_carlo
    )

    with mlflow.start_run(experiment_id=experiment_id, run_name=candidate.candidate_id) as run:
        mlflow.log_params(params)
        mlflow.log_metrics(metrics)
        mlflow.set_tags(tags)
        for artifact_path, content in artifacts.items():
            mlflow.log_text(content, artifact_path)
        if code_sha256 is not None:
            manifest = build_manifest(
                strategy=strategy,
                campaign=campaign,
                candidate=candidate,
                code_sha256=code_sha256,
                oos=oos,
                walk_forward=walk_forward,
                sensitivity=sensitivity,
                monte_carlo=monte_carlo,
            )
            mlflow.log_text(canonical_manifest_json(manifest), "manifest.json")
        return run.info.run_id
