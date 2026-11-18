# Final-results controlled preview

Read-only browser preview using the captured historical API fixture.
Run `python frontend/e2e/support/final-results-preview/server.py --port 8765`.
Open `http://127.0.0.1:8765/reports/final-results.html` for the catalogue.
The same page accepts `source` and `candidate` query parameters for detail.
The server serves report assets and controlled catalogue/detail JSON only.
It binds loopback, refuses port 8010 and non-GET/HEAD methods, and never writes files or opens SQLite.
Responses include the report CSP and nosniff header; no live service is required.
