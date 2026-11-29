"""Read-only, loopback-only preview of the final-results fixture."""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[4]
ASSETS = ROOT / "frontend/report/final-results"
FIXTURE = ROOT / "backend/tests/fixtures/historical_metrics/captured-api-dto.json"
SOURCE = {"id": "controlled-xauusd", "label": "Controlled XAUUSD fixture"}
DETAIL = "/final-results-report/sources/controlled-xauusd/20260805-xauusd-h4-macd-rsi-c001"
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)


def catalogue(dto):
    identity = dto["identity"]
    item = {"candidate_id": dto["candidate_id"], "verdict": dto["verdict"],
            "symbol": identity["symbol"], "timeframe": identity["timeframe"],
            "source": SOURCE, "detail_url": DETAIL}
    for key in ("campaign_id", "metrics", "mini_series"):
        if key in dto:
            item[key] = dto[key]
    for key in ("display_name", "strategy_id", "strategy_summary", "design_id"):
        if key in identity:
            item[key] = identity[key]
    counters = {
        key: int(dto["verdict"] == key) for key in ("approved", "rejected", "positive_inconclusive")
    }
    counters["total"] = 1
    return {"items": [item], "total": 1, "counters": counters,
            "groups": [{"symbol": item["symbol"], "timeframe": item["timeframe"], "count": 1}],
            "source_coverage": [{**SOURCE, "available": True}], "limit": 25, "offset": 0}


class Handler(BaseHTTPRequestHandler):
    def send_data(self, status, data, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def json_response(self, status, value):
        self.send_data(
            status, json.dumps(value, ensure_ascii=False).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    def do_GET(self):
        path = unquote(urlsplit(self.path).path)
        if path == "/final-results-report":
            return self.json_response(200, catalogue(self.server.dto))
        if path == DETAIL:
            return self.json_response(200, self.server.dto)
        if path == "/reports/final-results.html":
            asset = ASSETS / "index.html"
        elif path.startswith("/reports/final-results/"):
            name = path.removeprefix("/reports/final-results/")
            if not name or "/" in name or "\\" in name or name in (".", ".."):
                return self.json_response(404, {"error": "not found"})
            asset = ASSETS / name
        else:
            return self.json_response(404, {"error": "not found"})
        types = {
            ".js": "text/javascript", ".mjs": "text/javascript",
            ".css": "text/css", ".html": "text/html",
        }
        if (asset.suffix not in types or not asset.is_file()
                or asset.resolve().parent != ASSETS.resolve()):
            return self.json_response(404, {"error": "not found"})
        self.send_data(200, asset.read_bytes(), types[asset.suffix] + "; charset=utf-8")

    do_HEAD = do_GET

    def method_not_allowed(self):
        self.json_response(405, {"error": "method not allowed"})

    def __getattr__(self, name):
        if name.startswith("do_"):
            return self.method_not_allowed
        raise AttributeError(name)

    def send_error(self, code, message=None, explain=None):
        self.json_response(code, {"error": message or "request error"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, type=int)
    args = parser.parse_args()
    if args.port == 8010 or not 0 <= args.port <= 65535:
        parser.error("port must be 0-65535 and must not be 8010")
    dto = json.loads(FIXTURE.read_text(encoding="utf-8"))["dto"]
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.dto = dto
        print(f"listening http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
