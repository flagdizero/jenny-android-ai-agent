"""La bottega in rete: l'indice firmato, la copia, i pacchetti, e quando non si va in rete.

Il server è finto (``httpx.MockTransport``) e la chiave è una generata qui, messa fra
quelle ammesse solo per il test: il repo della bottega ha la sua chiave di prova, ma
Jenny non deve dipendere da un altro repo per i suoi test.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from jenny.store import catalog as catalog_mod
from jenny.store import ledger, owned, remote, signing
from jenny.store.package import Package, outline, read_zip
from jenny.webui.store_commands import store_get, store_install, store_list
from tests.store.sample_pieces import APP_ID, ICON, SKILL_ID, sample_zips
from tests.store.shop_catalog import built

BASE = "https://shop.test/v1/"


def _key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


def _pem(key: ec.EllipticCurvePrivateKey) -> str:
    return key.public_key().public_bytes(serialization.Encoding.PEM,
                                         serialization.PublicFormat.SubjectPublicKeyInfo).decode()


class FakeShop:
    """Un server della bottega in memoria: ``index``, ``sig``, ``files``, e le richieste viste."""

    def __init__(self, key: ec.EllipticCurvePrivateKey) -> None:
        self.key = key
        self.files: dict[str, bytes] = {}
        self.requests: list[httpx.Request] = []
        self.index_body = b""
        self.sig = b""
        self.down = False
        self.publish(1)

    def publish(self, serial: int, *, drop: str | None = None, sign_with=None,
                sources: dict[str, dict] | None = None) -> None:
        entries = []
        for data in [*built().values(), *sample_zips()]:
            package = read_zip(data)
            if package.id == drop:
                continue
            url = f"p/{package.id}/{package.version}.jenny"
            self.files[url] = data
            refs: dict[str, dict | None] = {"cover": None, "icon": None}
            for key, image in (("cover", package.cover), ("icon", package.icon_image)):
                if image is None:
                    continue
                name, raw = image
                sha = hashlib.sha256(raw).hexdigest()
                ext = name.rsplit(".", 1)[1]
                refs[key] = {"url": f"c/{sha}.{ext}", "sha256": sha, "size": len(raw)}
                self.files[refs[key]["url"]] = raw
            entries.append({
                "id": package.id, "kind": package.kind, "version": package.version, "url": url,
                "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                "meta": package.meta, "outline": outline(package),
                "minJenny": 0, "hasCode": package.has_code, **refs,
                **({"source": sources[package.id]} if package.id in (sources or {}) else {})})
        index = {"format": 1, "serial": serial, "published": "2026-12-01T00:00:00Z",
                 "key": "unit", "packages": entries, "featured": [], "retired": []}
        self.index_body = json.dumps(index, sort_keys=True).encode("utf-8")
        self.sig = (sign_with or self.key).sign(self.index_body, ec.ECDSA(hashes.SHA256()))

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("down", request=request)
        rel = str(request.url.copy_with(query=None)).removeprefix(BASE)
        etag = '"' + hashlib.sha256(self.index_body).hexdigest()[:16] + '"'
        if rel == "index.json":
            if request.headers.get("if-none-match") == etag:
                return httpx.Response(304, headers={"ETag": etag})
            return httpx.Response(200, content=self.index_body, headers={"ETag": etag})
        if rel == "index.json.sig":
            return httpx.Response(200, content=self.sig)
        if rel in self.files:
            return httpx.Response(200, content=self.files[rel])
        return httpx.Response(404, json={"error": "not_found"})


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    root = tmp_path / "runtime" / "workspace"
    (root / "skills").mkdir(parents=True)
    (root / "apps").mkdir()
    return root


@pytest.fixture
def shop(monkeypatch, ws: Path) -> FakeShop:
    key = _key()
    monkeypatch.setitem(signing.PUBLIC_KEYS, "unit", _pem(key))
    fake = FakeShop(key)
    transport = httpx.MockTransport(fake.handler)
    monkeypatch.setattr(remote, "_client", lambda: httpx.AsyncClient(transport=transport))
    monkeypatch.setattr(remote, "_validate", lambda url: (True, None))
    monkeypatch.setattr(remote, "base_url", lambda: BASE)
    monkeypatch.setattr(remote, "enabled", lambda: True)
    monkeypatch.setattr(catalog_mod, "current_workspace", lambda: ws)
    remote._MEMO.clear()
    return fake


@pytest.fixture
def ctx(ws: Path):
    context = MagicMock()
    context.get_workspace_root.return_value = ws
    return context


# ── la firma ─────────────────────────────────────────────────────────────


def test_the_keys_in_jenny_are_three_different_p256_public_keys() -> None:
    """La principale, la riserva e quella di prova: tre chiavi, nessuna ripetuta."""
    assert set(signing.PUBLIC_KEYS) == {"main-2026", "spare-2026", "test"}
    seen = set()
    for pem in signing.PUBLIC_KEYS.values():
        public = serialization.load_der_public_key(signing._der(pem))
        assert isinstance(public, ec.EllipticCurvePublicKey) and public.curve.name == "secp256r1"
        seen.add(signing._der(pem))
    assert len(seen) == 3


def test_a_release_apk_accepts_the_real_keys_only(monkeypatch) -> None:
    release = SimpleNamespace(getApplicationInfo=lambda: SimpleNamespace(flags=0))
    monkeypatch.setattr("jenny.runtime.context.get_android_context", lambda: release)
    assert signing.accepted("main-2026") and signing.accepted("spare-2026")
    assert not signing.accepted("test")


def test_a_release_apk_does_not_know_the_test_key(monkeypatch) -> None:
    def context(flags: int):
        return SimpleNamespace(getApplicationInfo=lambda: SimpleNamespace(flags=flags))

    monkeypatch.setattr("jenny.runtime.context.get_android_context", lambda: context(0))
    assert not signing.accepted("test")
    monkeypatch.setattr("jenny.runtime.context.get_android_context", lambda: context(0x2))
    assert signing.accepted("test")
    monkeypatch.setattr("jenny.runtime.context.get_android_context", lambda: None)
    assert signing.accepted("test") and not signing.accepted("nobody")


# ── l'indice ─────────────────────────────────────────────────────────────


async def test_a_signed_index_becomes_the_shop_window(shop: FakeShop, ws: Path) -> None:
    result = await remote.refresh(ws)
    assert result["status"] == "updated" and result["serial"] == 1
    pieces = {p.id: p for p in catalog_mod.catalog()}
    assert set(pieces) == set(built()) | {SKILL_ID, APP_ID}
    viaggio = pieces["jenny.viaggio"]
    assert viaggio.partial and viaggio.conducts and viaggio.lives == "notebook"
    assert viaggio.remote is not None and "paid" not in viaggio.remote
    assert catalog_mod.from_shop()
    covers = list((remote.cache_dir(ws) / "covers").iterdir())
    assert covers and all(len(c.stem) == 64 for c in covers)


async def test_the_square_icon_travels_with_the_index(shop: FakeShop, ws: Path, ctx) -> None:
    """L'icona dell'app arriva nella copia come la copertina, e la casa la riceve a parte."""
    await remote.refresh(ws)
    sha = hashlib.sha256(ICON).hexdigest()
    assert remote.cover_path(ws, f"{sha}.svg") is not None
    listed = await store_list(ctx, {})
    card = next(i for i in listed["items"] if i["id"] == APP_ID)
    assert card["icon_image"].startswith("data:image/svg+xml;base64,")
    assert base64.b64decode(card["icon_image"].split(",", 1)[1]) == ICON


COMMIT = "0123456789abcdef0123456789abcdef01234567"
REPO = "https://github.com/flagdizero/jenny-store"


async def test_the_sheet_links_the_code_the_index_names(shop: FakeShop, ws: Path, ctx) -> None:
    """Dall'indice 18 ogni voce dice da quale commit viene: la scheda ha il link al codice."""
    shop.publish(2, sources={APP_ID: {"repo": REPO, "commit": COMMIT,
                                      "path": f"catalog/{APP_ID}"}})
    await remote.refresh(ws)
    item = (await store_get(ctx, {"id": APP_ID}))["item"]
    assert item["source"] == {"url": f"{REPO}/tree/{COMMIT}/catalog/{APP_ID}",
                              "commit": COMMIT[:7]}
    # Un pezzo la cui voce non lo dice (un indice di prima) non ha link.
    assert (await store_get(ctx, {"id": SKILL_ID}))["item"]["source"] is None


@pytest.mark.parametrize("source", [
    {"repo": "http://github.com/flagdizero/jenny-store", "commit": COMMIT, "path": "catalog/x.y"},
    {"repo": "https://github.com.evil.net/a/b", "commit": COMMIT, "path": "catalog/x.y"},
    {"repo": "https://gitlab.com/a/b", "commit": COMMIT, "path": "catalog/x.y"},
    {"repo": "https://github.com/a/b/../c", "commit": COMMIT, "path": "catalog/x.y"},
    {"repo": REPO, "commit": COMMIT[:12], "path": "catalog/x.y"},
    {"repo": REPO, "commit": COMMIT.upper(), "path": "catalog/x.y"},
    {"repo": REPO, "commit": COMMIT, "path": "catalog/other.piece"},
    {"repo": REPO, "commit": COMMIT, "path": "catalog/../x.y"},
    {"repo": REPO, "commit": COMMIT, "path": "/catalog/x.y"},
    {"repo": REPO, "commit": COMMIT, "path": "catalog/x.y?a=1"},
    {"repo": REPO, "commit": COMMIT},
    "catalog/x.y",
])
def test_a_source_that_is_not_plainly_github_gives_no_link(source) -> None:
    assert remote.source_link({"source": source}, "x.y") is None


def test_a_part_links_its_folder_inside_the_piece() -> None:
    link = remote.source_link({"source": {
        "repo": REPO, "commit": COMMIT, "path": "catalog/jenny.corso/parts/jenny.parte"}},
        "jenny.parte")
    assert link == {"url": f"{REPO}/tree/{COMMIT}/catalog/jenny.corso/parts/jenny.parte",
                    "commit": COMMIT[:7]}
    assert remote.source_link(None, "x.y") is None


async def test_a_bad_signature_leaves_the_good_copy(shop: FakeShop, ws: Path) -> None:
    await remote.refresh(ws)
    shop.publish(2, sign_with=_key())
    assert (await remote.refresh(ws, force=True))["status"] == "rejected"
    assert remote.cached_index(ws)["serial"] == 1


async def test_an_older_index_is_not_taken_back(shop: FakeShop, ws: Path) -> None:
    shop.publish(5)
    await remote.refresh(ws)
    shop.publish(4)
    assert (await remote.refresh(ws, force=True))["status"] == "rejected"
    assert remote.cached_index(ws)["serial"] == 5


async def test_an_unchanged_index_is_a_304(shop: FakeShop, ws: Path) -> None:
    await remote.refresh(ws)
    assert (await remote.refresh(ws, force=True))["status"] == "unchanged"
    assert shop.requests[-1].headers.get("if-none-match")


async def test_refresh_by_hand_goes_past_the_cache(shop: FakeShop, ws: Path) -> None:
    """L'«Aggiorna» a mano: indice e firma con lo stesso ``?v=``, così la cache davanti
    al server non ridà la vetrina di ore fa. Il giro normale non lo mette."""
    await remote.refresh(ws)
    assert not any(r.url.query for r in shop.requests)
    seen = len(shop.requests)
    assert (await remote.refresh(ws, force=True, past_cache=True))["status"] == "unchanged"
    bust = {r.url.params.get("v") for r in shop.requests[seen:]}
    assert len(bust) == 1 and None not in bust
    shop.publish(serial=2)
    seen = len(shop.requests)
    assert (await remote.refresh(ws, force=True, past_cache=True))["status"] == "updated"
    index_req, sig_req = shop.requests[seen:seen + 2]
    assert index_req.url.path.endswith("/index.json") and sig_req.url.path.endswith(".sig")
    assert index_req.url.params["v"] == sig_req.url.params["v"]


async def test_a_fresh_copy_does_not_go_online(shop: FakeShop, ws: Path) -> None:
    await remote.refresh(ws)
    seen = len(shop.requests)
    assert (await remote.refresh(ws))["status"] == "fresh"
    assert len(shop.requests) == seen


async def test_a_server_that_does_not_answer_keeps_the_window(shop: FakeShop, ws: Path) -> None:
    await remote.refresh(ws)
    shop.down = True
    assert (await remote.refresh(ws, force=True))["status"] == "offline"
    assert len(catalog_mod.catalog()) == len(built()) + 2


async def test_a_shop_switched_off_makes_no_request(shop: FakeShop, ws: Path, ctx,
                                                     monkeypatch) -> None:
    monkeypatch.setattr(remote, "enabled", lambda: False)
    assert (await remote.refresh(ws, force=True))["status"] == "off"
    assert (await remote.daily_check(ws))["status"] == "skipped"
    with pytest.raises(remote.ShopError) as err:
        await remote.fetch_package(ws, {"id": SKILL_ID, "version": "1.0",
                                        "url": f"p/{SKILL_ID}/1.0.jenny"})
    assert err.value.code == "shop_off"
    await store_list(ctx, {})
    assert shop.requests == []


async def test_a_redirect_to_http_is_refused(shop: FakeShop, ws: Path, monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://shop.test/v1/index.json"})

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(remote, "_client", lambda: httpx.AsyncClient(transport=transport))
    assert (await remote.refresh(ws, force=True))["status"] == "offline"
    assert remote.cached_index(ws) is None


# ── i pacchetti ──────────────────────────────────────────────────────────


async def test_a_free_piece_downloads_checks_and_stays_yours(shop: FakeShop, ws: Path) -> None:
    await remote.refresh(ws)
    full = await catalog_mod.package(ws, SKILL_ID)
    assert not full.partial and "SKILL.md" in full.payload
    assert owned.get(ws, SKILL_ID) is not None
    seen = len(shop.requests)
    again = await catalog_mod.package(ws, SKILL_ID)
    assert again.payload == full.payload and len(shop.requests) == seen


async def test_every_piece_downloads_free(shop: FakeShop, ws: Path) -> None:
    """Ogni pezzo della bottega è gratis: «Viaggio» si scarica come la skill."""
    await remote.refresh(ws)
    full = await catalog_mod.package(ws, "jenny.viaggio")
    assert not full.partial and "run.py" in full.payload
    assert not any("x-store-owner" in r.headers for r in shop.requests)


async def test_bytes_that_do_not_match_the_index_are_refused(shop: FakeShop, ws: Path) -> None:
    await remote.refresh(ws)
    url = f"p/{SKILL_ID}/1.0.jenny"
    shop.files[url] = shop.files[url] + b"x"
    with pytest.raises(remote.ShopError) as err:
        await catalog_mod.package(ws, SKILL_ID)
    assert err.value.code == "bad_package"
    assert owned.get(ws, SKILL_ID) is None


def test_a_window_piece_cannot_be_installed_without_downloading(ws: Path, shop) -> None:
    from jenny.store import installer

    listing = Package(id="jenny.x", kind="skill", version="1.0", meta={}, partial=True)
    with pytest.raises(installer.StoreError) as err:
        installer.install(ws, listing, origin="bottega", reviewed=True)
    assert err.value.code == "not_downloaded"


# ── i gesti, dalla casa ──────────────────────────────────────────────────


async def test_install_from_the_shop(shop: FakeShop, ws: Path, ctx) -> None:
    await remote.refresh(ws)
    listed = await store_list(ctx, {})
    assert listed["shop"]["online"] and listed["shop"]["host"] == "shop.test"
    card = next(i for i in listed["items"] if i["id"] == SKILL_ID)
    assert card["cover"].startswith("data:image/svg+xml;base64,")
    assert "paid" not in card and "price" not in card
    assert card["icon_image"] is None
    out = await store_install(ctx, {"id": SKILL_ID})
    assert out["item"]["origin"] == "bottega"
    assert (ws / "skills" / ledger.get(ws, SKILL_ID).folder / "SKILL.md").is_file()
    assert remote.wants_daily_check(ws)


async def test_the_store_tool_never_goes_online(shop: FakeShop, ws: Path) -> None:
    from jenny.agent.tools.store import StoreTool

    await remote.refresh(ws)
    seen = len(shop.requests)
    out = json.loads(await StoreTool(workspace=ws).execute(action="search", query=""))
    assert SKILL_ID in {p["id"] for p in out["pieces"]}
    assert len(shop.requests) == seen


async def test_the_shop_says_nothing_about_an_owner(shop: FakeShop, ws: Path, ctx) -> None:
    await remote.refresh(ws)
    listed = await store_list(ctx, {})
    assert "owner" not in listed["shop"]
    assert all("paid" not in i and "price" not in i for i in listed["items"])
