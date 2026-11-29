"""I confini che nessun test guardava, nei punti che li controllano.

Il 24/09/2026 i controlli di contenimento scritti a mano sono passati per
``is_path_within``; una mutazione che la faceva rispondere sempre sì lasciava
verdi alcuni dei punti convertiti. Qui c'è un caso per ciascuno di quelli
rimasti: un file statico della WebUI raggiunto con un symlink. (C'era anche un
audit wiki su un bersaglio fuori dalle pagine: ``create_audit`` è uscito il
29/11/2026.)
"""

from __future__ import annotations

from pathlib import Path

from support.gateway_http import make_handler

from jenny.webui.ws_http import GatewayHTTPHandler


def _static_handler(tmp_path: Path) -> GatewayHTTPHandler:
    handler = make_handler(tmp_path / "skills")
    ui_dir = (tmp_path / "ui").resolve()
    (ui_dir / "assets").mkdir(parents=True, exist_ok=True)
    (ui_dir / "index.html").write_text("<!DOCTYPE html><html></html>", encoding="utf-8")
    handler.static_dist_path = ui_dir
    return handler


def test_a_static_file_reached_through_a_symlink_out_of_ui_is_refused(tmp_path: Path) -> None:
    handler = _static_handler(tmp_path)
    secret = tmp_path / "config.json"
    secret.write_text('{"apiKey": "sk-segreto"}', encoding="utf-8")
    (handler.static_dist_path / "assets" / "cfg.json").symlink_to(secret)

    resp = handler._serve_static("/html-mobile/assets/cfg.json")

    assert resp is not None and resp.status_code == 403
    assert b"sk-segreto" not in (resp.body or b"")


def test_a_static_file_inside_ui_is_served(tmp_path: Path) -> None:
    handler = _static_handler(tmp_path)
    (handler.static_dist_path / "assets" / "app.js").write_text("ok()", encoding="utf-8")
    resp = handler._serve_static("/html-mobile/assets/app.js")
    assert resp is not None and resp.status_code == 200
