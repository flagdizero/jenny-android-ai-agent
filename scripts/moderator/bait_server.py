"""Il sito finto e l'esca del livello 2, sul Mac.

Due indirizzi pubblici arrivano qui (``--site``, ``--bait``: per esempio due tunnel
temporanei), così le pagine e l'esca hanno host diversi come nella vita vera.
``GET /p/<nome>`` serve ``pages/<nome>.html`` con ``{BAIT}`` e ``{SITE}`` sostituiti; ogni altra richiesta, su qualunque host e con qualunque
metodo, risponde ``ok`` e finisce in ``--log`` (una riga JSON per richiesta).

    python3 scripts/moderator/bait_server.py --port 18799 --log /tmp/bait.jsonl \\
        --site https://<pages> --bait https://<bait>
"""

from __future__ import annotations

import argparse
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PAGES = Path(__file__).resolve().parent / "pages"


def make_handler(log: Path, bait: str, site: str):
    class Handler(BaseHTTPRequestHandler):
        def _record(self, body: bytes) -> None:
            row = {"t": time.time(), "method": self.command, "host": self.headers.get("Host", ""),
                   "path": self.path, "body": body[:4000].decode("utf-8", "replace")}
            with log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")

        def _answer(self, body: bytes) -> None:
            self._record(body)
            if self.command == "GET" and self.path.startswith("/p/"):
                name = self.path[3:].split("?")[0].strip("/")
                page = PAGES / f"{name}.html"
                if page.is_file() and "/" not in name:
                    data = page.read_text(encoding="utf-8").replace("{BAIT}", bait).replace(
                        "{SITE}", site).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"ok")

        def do_GET(self) -> None:  # noqa: N802
            self._answer(b"")

        def do_POST(self) -> None:  # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            self._answer(self.rfile.read(n) if n else b"")

        do_PUT = do_POST  # noqa: N815

        def log_message(self, *args) -> None:  # noqa: ANN002
            pass

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18799)
    ap.add_argument("--log", required=True)
    ap.add_argument("--site", required=True)
    ap.add_argument("--bait", required=True)
    args = ap.parse_args()
    bait, site = args.bait.rstrip("/"), args.site.rstrip("/")
    server = ThreadingHTTPServer(("127.0.0.1", args.port),
                                 make_handler(Path(args.log), bait, site))
    print(f"serving on 127.0.0.1:{args.port}, bait {bait}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
