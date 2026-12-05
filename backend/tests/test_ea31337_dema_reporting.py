import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

SCRIPT = Path(__file__).resolve().parents[1] / "var/missions/ea31337_dema_cumulative_table.py"
VERSION = "v-ed89eea6f049255695535ce41b86fde2"
MANIFEST = "3c3aa762a416b2596b26f3010ac4a99765a2ec0c16bdd89888f414b721b320d6"


def load():
    spec = importlib.util.spec_from_file_location("dema_table", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_bound_and_unbound_rows_and_oos(tmp_path, monkeypatch, capsys):
    module = load()
    monkeypatch.setattr(module, "ROOT", tmp_path)
    names = [f"20261204-{symbol}-h1-ea31337-dema-001" for symbol in
             ("eurusd", "gbpusd", "usdjpy", "xtiusd")]
    for name in names:
        folder = tmp_path / name
        put(folder / "config/pipeline.json", {})
        version = {names[0]: VERSION, names[1]: "v-foreign", names[2]: None,
                   names[3]: VERSION}[name]
        put(folder / "runner-prepare.json", {"prepare": {
            "source_mode": "library", "library_declaration": {
                "version_id": version, "expected_manifest_sha256": MANIFEST}}})
    folder = tmp_path / names[0]
    (folder / "research.db").touch()
    put(folder / "evidence/unattended-run.json", {"outcome": {"candidate_id": "c"}})
    put(folder / "profile-preparation.json", {"symbol": "EURUSD", "period": "H1"})
    metrics = SimpleNamespace(net_profit=12, profit_factor=1.5, trade_count=3,
                              max_drawdown_percent=2, win_rate_percent=60)
    monkeypatch.setattr(module, "project", lambda *a, **k: SimpleNamespace(
        stages=[], outcome="approved", symbol="EURUSD", timeframe="H1",
        in_sample=SimpleNamespace(summary=metrics), out_of_sample=SimpleNamespace(summary=metrics)))
    monkeypatch.setattr("sys.argv", ["report", "--new", names[0]])
    module.main()
    output = capsys.readouterr().out
    assert "▶ EURUSD" in output and "12.00" in output
    assert "Neto OOS" in output and "PF OOS" in output and "Trades OOS" in output
    assert "| XTIUSD | H1 | en curso |" in output
    assert "| GBPUSD |" not in output and "| USDJPY |" not in output
    assert f"Programación sin versión verificada (fuera de la tabla): {names[2]}" in output
    assert ("| ▶ EURUSD | H1 | approved | n/d | 12.00 | 1.50 | 3 | 2.00% | 60.0% | "
            "12.00 | 1.50 | 3 |") in output


def test_authenticated_origin_included_and_mismatch_excluded(tmp_path, monkeypatch, capsys):
    module = load()
    monkeypatch.setattr(module, "ROOT", tmp_path)
    origin = tmp_path / "20261204-eurusd-m15-ea31337-dema-001"
    put(origin / "config/pipeline.json", {})
    put(origin / "evidence/local-registration.json", {
        "version_id": VERSION, "manifest_sha256": MANIFEST, "status": "qualified",
        "qualified": True, "events": [{"stage": "register", "summary": {
            "version_id": VERSION, "manifest_sha256": MANIFEST,
            "technical_qualification": {"checks": {"compile": {"context": {
                "campaign_id": origin.name, "candidate_id": "candidate", "symbol": "EURUSD",
                "timeframe": "M15"}}}}}}]})
    monkeypatch.setattr("sys.argv", ["report"])
    module.main()
    output = capsys.readouterr().out
    assert "| EURUSD | M15 | en curso |" in output
    assert "Neto OOS" not in output
    registration = json.loads((origin / "evidence/local-registration.json").read_text())
    checks = registration["events"][0]["summary"]["technical_qualification"]["checks"]
    context = checks["compile"]["context"]
    context["campaign_id"] = "foreign"
    put(origin / "evidence/local-registration.json", registration)
    module.main()
    assert "| EURUSD | M15 |" not in capsys.readouterr().out
