"""La firma dell'indice della bottega: chi può dire cosa c'è in vetrina.

L'indice (``index.json``) arriva con una firma staccata (``index.json.sig``):
ECDSA P-256 con SHA-256, in DER, sui byte esatti del file. La fa la CLI della
bottega sul Mac, con una chiave che non sta mai sul server; qui si verifica con
le chiavi **pubbliche** scritte in questo file. Il server serve byte: se viene
bucato può spegnere la bottega, non far installare un pezzo che non è firmato.

Due backend, come ``jenny/snapshot/crypto_backends/``: sul telefono la JCA di
Android (``java.security.Signature``, ``SHA256withECDSA``, c'è da sempre; Ed25519
arriverebbe solo con l'API 33), altrove ``cryptography``.

La chiave ``test`` è quella delle prove (sta in chiaro nel repo della bottega):
vale solo fuori da Android (i test, il gateway sul Mac) e in un APK debuggable.
Un APK di release non la conosce.
"""

from __future__ import annotations

import base64

# Le chiavi pubbliche ammesse, per nome (il campo ``key`` dell'indice). La
# riserva non firma niente finché la principale non si perde o si teme rubata:
# allora si firma con lei, e la release dopo porta una riserva nuova. Le private
# stanno cifrate sul Mac di chi tiene la bottega, mai sul server.
PUBLIC_KEYS: dict[str, str] = {
    "main-2026": (
        "-----BEGIN PUBLIC KEY-----\n"
        "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEkJ/wgzA8VINT9axwUA9SC/1k857w\n"
        "Pn3aU2/1snaDRZBxELscHrkuUJQ1PvD/qBigaRatC87f2N7owH34t+u5rw==\n"
        "-----END PUBLIC KEY-----\n"
    ),
    "spare-2026": (
        "-----BEGIN PUBLIC KEY-----\n"
        "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEGNlAEHAlpbLMBNmGdD0bKApQLxqF\n"
        "GE8Eei9NinkHFt0eUAZZ02BLfFJjJzPYPp+t7MFibvP/6xqZwmCuBbdMzA==\n"
        "-----END PUBLIC KEY-----\n"
    ),
    "test": (
        "-----BEGIN PUBLIC KEY-----\n"
        "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEeiCFgkYyLgRYZmqXMPk2wKM2XBLw\n"
        "lb8+RFqRlLQv/NdAMSRO9BqGA0jVGTZdIrVe4GOimEsJtXr5sq0HeV00Vg==\n"
        "-----END PUBLIC KEY-----\n"
    ),
}
TEST_KEY = "test"


def _der(pem: str) -> bytes:
    body = "".join(line for line in pem.strip().splitlines() if not line.startswith("-----"))
    return base64.b64decode(body)


def test_key_allowed() -> bool:
    """La chiave di prova vale fuori da Android e in un APK debuggable, mai in una release."""
    from jenny.runtime.context import get_android_context

    context = get_android_context()
    if context is None:
        return True
    try:
        flags = int(context.getApplicationInfo().flags)
    except Exception:  # noqa: BLE001 — nel dubbio, niente chiave di prova
        return False
    return bool(flags & 0x2)  # ApplicationInfo.FLAG_DEBUGGABLE


def accepted(name: str) -> bool:
    if name not in PUBLIC_KEYS:
        return False
    return name != TEST_KEY or test_key_allowed()


def verify(name: str, data: bytes, signature: bytes) -> bool:
    """La firma *signature* di *data* torna con la chiave *name*, ed è una chiave ammessa qui."""
    if not accepted(name) or not signature:
        return False
    der = _der(PUBLIC_KEYS[name])
    from jenny.runtime.context import get_android_context

    if get_android_context() is not None:
        return _verify_jca(der, data, signature)
    return _verify_dev(der, data, signature)


def _verify_jca(der: bytes, data: bytes, signature: bytes) -> bool:
    # Chaquopy passa i ``bytes`` come ``byte[]`` (come ``snapshot/crypto_backends/android.py``).
    from java import jclass  # importabile solo sotto Chaquopy

    public = jclass("java.security.KeyFactory").getInstance("EC").generatePublic(
        jclass("java.security.spec.X509EncodedKeySpec")(der))
    verifier = jclass("java.security.Signature").getInstance("SHA256withECDSA")
    verifier.initVerify(public)
    verifier.update(data)
    try:
        return bool(verifier.verify(signature))
    except Exception:  # noqa: BLE001 — una firma malformata è una firma che non torna
        return False


def _verify_dev(der: bytes, data: bytes, signature: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    public = serialization.load_der_public_key(der)
    if not isinstance(public, ec.EllipticCurvePublicKey):
        return False
    try:
        public.verify(signature, data, ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError):
        return False
    return True
