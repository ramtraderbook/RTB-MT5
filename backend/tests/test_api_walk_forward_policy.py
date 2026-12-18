from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings


def test_recommendation_is_read_only_and_returns_config(tmp_path):
    db = tmp_path / "missing.db"
    client = TestClient(
        create_app(ApiSettings(db_path=db, registry_path=tmp_path / "missing.yaml")),
        base_url="http://localhost",
    )
    response = client.get("/walk-forward-policy", params={
        "timeframe": "M15", "train_start": "2022-01-01", "train_end": "2025-10-31",
    })
    assert response.status_code == 200
    assert response.json() == {
        "policy_version": "classic-wf-policy-v1",
        "walk_forward": {
            "n_folds": 6, "min_fold_days": 230, "min_trades_per_fold": 10,
            "min_profitable_fold_fraction": 0.60, "max_fold_profit_share": 0.50,
        },
        "true_walk_forward": {
            "config": {
                "mode": "ANCHORED", "n_windows": 4, "train_days": 545,
                "validation_days": 182, "step_days": 182,
                "min_trades_per_forward_window": 10,
                "min_profitable_fold_fraction": 0.75, "max_fold_profit_share": 0.50,
                "funnel_stage": True,
            },
            "reason": None,
        },
    }
    assert not db.exists()
    disabled = client.get("/walk-forward-policy", params={
        "timeframe": "H4", "train_start": "2022-01-01", "train_end": "2025-10-31",
    })
    assert disabled.status_code == 200
    assert disabled.json()["walk_forward"]["n_folds"] == 3
    assert disabled.json()["walk_forward"]["min_profitable_fold_fraction"] == 0.60
    assert disabled.json()["walk_forward"]["max_fold_profit_share"] == 0.60
    assert disabled.json()["true_walk_forward"]["config"] is None
    assert disabled.json()["true_walk_forward"]["reason"]


def test_recommendation_refuses_invalid_input(tmp_path):
    client = TestClient(
        create_app(ApiSettings(
            db_path=tmp_path / "missing.db", registry_path=tmp_path / "missing.yaml"
        )),
        base_url="http://localhost",
    )
    for params, message in [
        ({"timeframe": "H5", "train_start": "2022-01-01", "train_end": "2025-10-31"}, "timeframe"),
        ({"timeframe": "M15", "train_start": "2022-01-01", "train_end": "2022-02-01"}, "too short"),
        ({"timeframe": "M15", "train_start": "bad", "train_end": "2025-10-31"}, "date"),
    ]:
        response = client.get("/walk-forward-policy", params=params)
        assert response.status_code == 422
        assert message in response.json()["detail"]
