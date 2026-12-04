"""Il lato WebUI delle altre Jenny: il link del QR.

La funzione vera, ritagliata dal sorgente (``shared/peer-link.js``) e incollata
in uno script: si prova che cosa decide. Le righe della stanza «Altre Jenny»
hanno il loro banco in ``test_home_peers_menu_client.py``.
"""

from __future__ import annotations

import json

from support.js_harness import ASSETS, function, requires_node, run_js

PEER_LINK = (ASSETS / "shared" / "peer-link.js").read_text(encoding="utf-8")


def _parse(link: object) -> object:
    script = function(PEER_LINK, "parsePairLink") + f"""
console.log(JSON.stringify(parsePairLink({json.dumps(link)})));
"""
    return json.loads(run_js(script))


@requires_node
def test_the_qr_link_gives_address_port_and_code() -> None:
    assert _parse("jenny://pair?host=pixel-personale&ip=100.101.1.2&port=18790&code=K7Q4MZP2") == {
        "host": "pixel-personale", "ip": "100.101.1.2", "port": 18790, "code": "K7Q4MZP2",
    }


@requires_node
def test_a_link_with_only_the_ip_is_enough() -> None:
    assert _parse("jenny://pair?ip=100.101.1.2&code=K7Q4MZP2") == {
        "host": "", "ip": "100.101.1.2", "port": None, "code": "K7Q4MZP2",
    }


@requires_node
def test_links_that_are_not_pairing_links_are_ignored() -> None:
    assert _parse("https://example.com/?code=K7Q4MZP2&host=x") is None
    assert _parse("jenny://pair?host=pixel") is None  # senza codice
    assert _parse("jenny://pair?code=K7Q4MZP2") is None  # senza indirizzo
    assert _parse(None) is None


@requires_node
def test_a_silly_port_is_dropped_not_trusted() -> None:
    parsed = _parse("jenny://pair?host=p&port=99999&code=K7Q4MZP2")
    assert isinstance(parsed, dict) and parsed["port"] is None
