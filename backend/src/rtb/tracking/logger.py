"""The only `mlflow`-calling module in `rtb.tracking` (Phase 8c, change
`phase-8c-mlflow-tracking`).

`log_candidate_run()` logs one already-computed candidate evidence chain
as exactly one MLflow run, grouped under one MLflow experiment per
campaign (design decision "Naming" -- experiment name =
`campaign.campaign_id`, run name = `candidate.candidate_id`). It never
mutates any of its inputs and never recomputes anything the caller
already computed -- `translate.py` supplies every param/metric/tag/
artifact value verbatim.

FIX-5: every MLflow operation (experiment resolution, run creation,
params/metrics/tags, artifacts, run termination) is issued through one
`MlflowClient` bound to THIS call's own explicitly resolved
`tracking_uri` -- never through the ambient-global fluent `mlflow.*`
API (`start_run`/`log_params`/`log_metrics`/`set_tags`/`log_text`,
which all read/write MLflow's process-global active tracking URI /
active run). The only remaining process-global touch is a `setdefault`
on the `MLFLOW_ALLOW_FILE_STORE` env var -- mlflow>=3's own file-store
opt-in gate, which `MlflowClient(tracking_uri=...)` itself still
consults on construction; `setdefault` never clobbers a value a caller
already set explicitly, so no cross-test/concurrency leak remains.

FIX-6: `*_json` artifacts are logged via `MlflowClient.log_artifact()`
against a local temp file written with `newline=""` (no OS newline
translation), never `mlflow.log_text()` -- which opens its temp file
with DEFAULT newline translation and would silently turn embedded
`\\n` into `\\r\\n` on Windows, corrupting the byte-verbatim guarantee
for any multi-line `*_json` value."""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

from mlflow.entities import Metric, Param, RunTag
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
from rtb.tracking.store import tracking_uri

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


def _log_text_artifact_verbatim(
    client: MlflowClient, run_id: str, content: str, artifact_path: str
) -> None:
    """FIX-6: log `content` as an artifact of `run_id` whose STORED
    BYTES are guaranteed to equal `content.encode("utf-8")` exactly,
    regardless of any embedded newlines -- writes a local temp file with
    `newline=""` (no translation) and uploads it via
    `MlflowClient.log_artifact()`, bound to the explicit `client`
    (FIX-5) rather than the ambient global fluent API."""
    parent, filename = os.path.split(artifact_path.replace("\\", "/"))
    with tempfile.TemporaryDirectory() as tmp_dir:
        local_path = Path(tmp_dir) / filename
        with open(local_path, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
        client.log_artifact(run_id, str(local_path), artifact_path=parent or None)


def log_candidate_run(
    *,
    strategy: Strategy,
    campaign: Campaign,
    candidate: Candidate,
    oos: OOSResult,
    walk_forward: WalkForwardResultRecord,
    sensitivity: SensitivityResultRecord,
    monte_carlo: MonteCarloResultRecord,
    backtest_run_hash: str,
    code_sha256: str | None = None,
    tracking_root: str | Path | None = None,
    trials: tuple[translate.TrialObservation, ...] = (),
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

    FIX-E1: `backtest_run_hash` is REQUIRED (it was previously
    `str | None = None`), so no run can be logged without the
    deterministic `rtb.run_hash` identity tag -- see `translate.run_tags()`
    for the full rationale and for why every legitimate caller can always
    supply it (`oos_results.backtest_id` -> `backtests.run_hash`, one
    repository read). This module still never hashes anything itself.

    `tracking_root` defaults to `store.default_tracking_root()`; tests
    MUST pass an explicit `tmp_path`-derived root (cwd guard, spec
    `experiment-tracking` requirement "Local, gitignored tracking
    store").

    `phase-8-consolidated-audit R2`: the default is the `None` sentinel
    resolved by `store.tracking_uri()` at CALL time, not the former
    `DEFAULT_TRACKING_ROOT` constant baked in when this `def` executed --
    so a caller that always passes its own root never pays for (nor is
    blocked by) the repo-marker walk backing the default.

    FIX-5: every MLflow operation below is issued through `client`, an
    `MlflowClient` bound to THIS call's own resolved `tracking_uri` --
    never through the ambient-global fluent `mlflow.*` API (`start_run`/
    `log_params`/`log_metrics`/`set_tags`/`log_text`), so concurrent or
    sequential calls with different `tracking_root`s can never clobber
    each other's process-global tracking-URI state. `setdefault` on
    `MLFLOW_ALLOW_FILE_STORE` is the one remaining, unavoidably
    process-global piece of state -- it is mlflow>=3's own file-store
    opt-in gate (see `store.configure_tracking()`'s docstring) and
    `setdefault` never clobbers a value a caller already set
    explicitly.

    `phase-8-round2` (R2-E4): EVERY value this call can compute or
    validate locally -- params, metrics, tags (including
    `translate.run_tags()`'s required-run-hash guard) and the optional
    canonical manifest -- is produced BEFORE any MLflow store state is
    touched, and before `MLFLOW_ALLOW_FILE_STORE` is even set. A call
    rejected by one of those guards therefore leaves NOTHING behind at
    all. Previously `_resolve_experiment_id()` (a get-OR-CREATE) ran
    first, so a call the run-hash guard was about to refuse still
    created the campaign's experiment: the "no half-logged state"
    guarantee held for runs but not for experiments. This is a pure
    reordering -- every operation, and the order of the MLflow
    operations among themselves, is unchanged."""
    params = translate.run_params(strategy, campaign, candidate)
    metrics = translate.run_metrics(
        oos=oos, walk_forward=walk_forward, sensitivity=sensitivity, monte_carlo=monte_carlo
    )
    tags = translate.run_tags(
        strategy=strategy,
        candidate=candidate,
        code_sha256=code_sha256,
        backtest_run_hash=backtest_run_hash,
    )
    artifacts = translate.verbatim_artifacts(
        candidate=candidate,
        oos=oos,
        walk_forward=walk_forward,
        sensitivity=sensitivity,
        monte_carlo=monte_carlo,
    )
    trial_metrics, trial_artifacts = translate.trial_observation(trials)
    metrics.update(trial_metrics)
    artifacts.update(trial_artifacts)
    # `build_manifest()`/`canonical_manifest_json()` are PURE (see this
    # function's docstring), so computing the manifest here rather than
    # mid-run costs nothing and keeps a manifest failure on the
    # "nothing was created" side of the boundary too.
    manifest_json: str | None = None
    if code_sha256 is not None:
        manifest_json = canonical_manifest_json(
            build_manifest(
                strategy=strategy,
                campaign=campaign,
                candidate=candidate,
                code_sha256=code_sha256,
                oos=oos,
                walk_forward=walk_forward,
                sensitivity=sensitivity,
                monte_carlo=monte_carlo,
            )
        )

    # Everything below this line creates or mutates store state.
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    resolved_uri = tracking_uri(tracking_root)
    client = MlflowClient(tracking_uri=resolved_uri)
    experiment_id = _resolve_experiment_id(client, campaign.campaign_id)

    run = client.create_run(experiment_id, run_name=candidate.candidate_id)
    run_id = run.info.run_id
    try:
        timestamp_ms = int(time.time() * 1000)
        client.log_batch(
            run_id,
            metrics=[Metric(key, value, timestamp_ms, 0) for key, value in metrics.items()],
            params=[Param(key, str(value)) for key, value in params.items()],
            tags=[RunTag(key, str(value)) for key, value in tags.items()],
        )
        for artifact_path, content in artifacts.items():
            _log_text_artifact_verbatim(client, run_id, content, artifact_path)
        if manifest_json is not None:
            _log_text_artifact_verbatim(client, run_id, manifest_json, "manifest.json")
    except BaseException:
        client.set_terminated(run_id, status="FAILED")
        raise
    else:
        client.set_terminated(run_id, status="FINISHED")
    return run_id
