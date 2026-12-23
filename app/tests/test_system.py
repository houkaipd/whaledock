from __future__ import annotations

from whaledock.win_utils import SecretStore, protect_secret, unprotect_secret, get_wallpaper


def test_dpapi_roundtrip_and_unicode():
    plain = "whsec_test-key_密钥_123"
    cipher = protect_secret(plain)
    assert cipher
    assert plain.encode("utf-8") not in cipher
    assert unprotect_secret(cipher) == plain


def test_secret_store_writes_no_plaintext_and_clears(tmp_path):
    path = tmp_path / "api_key.dat"
    store = SecretStore(path)
    assert store.load() == ""
    assert store.has_key() is False
    key = "example-secret-value-not-real"
    store.save(key)
    raw = path.read_bytes()
    assert key.encode("utf-8") not in raw
    assert store.load() == key
    assert store.has_key() is True
    store.clear()
    assert not path.exists()
    assert store.load() == ""


def test_wallpaper_getter_returns_a_string():
    assert isinstance(get_wallpaper(), str)

