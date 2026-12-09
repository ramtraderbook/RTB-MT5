from datetime import date

import pytest

from rtb.tester import diagnostic_runner
from rtb.tester.config_gen import BacktestConfig, _build_tester_ini_lines


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPJPY"])
@pytest.mark.parametrize("change", [None, "model", "symbol", "period", "start", "end", "duplicate"])
def test_generated_config_must_match_diagnostic_scope(symbol, change):
    config = BacktestConfig(expert="diagnostic.ex5", symbol=symbol, period="H1",
                            from_date=date(2024, 1, 1), to_date=date(2024, 1, 3),
                            report="report", model=4)
    lines = _build_tester_ini_lines(config)
    replacements = {"model": ("Model=4", "Model=1"),
                    "symbol": (f"Symbol={symbol}", "Symbol=FOREIGN"),
                    "period": ("Period=H1", "Period=M1"),
                    "start": ("FromDate=2024.01.01", "FromDate=2024.01.02"),
                    "end": ("ToDate=2024.01.03", "ToDate=2024.01.04")}
    if change in replacements:
        old, new = replacements[change]
        lines[lines.index(old)] = new
    if change == "duplicate":
        lines.append("Model=1")
    raw = ("\r\n".join(lines) + "\r\n").encode("utf-16-le")
    kwargs = dict(symbol=symbol, timeframe="H1", start=date(2024, 1, 1),
                  end=date(2024, 1, 3))
    if change is None:
        assert diagnostic_runner.authenticate_diagnostic_config(raw, **kwargs)
    else:
        with pytest.raises(ValueError):
            diagnostic_runner.authenticate_diagnostic_config(raw, **kwargs)
