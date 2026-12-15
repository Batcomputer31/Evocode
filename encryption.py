"""
encryption.py — Fernet-based credential store for EVO.

Stores credentials encrypted at rest in ~/.config/evocode/credentials.enc.
Key stored in ~/.config/evocode/key.  Decrypts only in memory; never
prints secrets.  Tampered data is rejected.

Usage (imported by other modules):
    from encryption import init_store, store_credential, get_credential, list_credentials

    init_store()                        # create key + empty store if needed
    store_credential("github_token", "ghp_xxx")
    token = get_credential("github_token")
    for name in list_credentials():
        ...
"""

import json
import os
import stat
import sys
import textwrap
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

# ── paths ────────────────────────────────────────────────────────────────
_CONFIG_DIR = Path(os.path.expanduser("~/.config/evocode"))
_KEY_PATH = _CONFIG_DIR / "key"
_STORE_PATH = _CONFIG_DIR / "credentials.enc"

# ── helpers ──────────────────────────────────────────────────────────────

def _ensure_dir() -> None:
    """Create config directory if it doesn't exist."""
    _CONFIG_DIR.mkdir(parents=True, exist_ok=True)


def _write_secure(path: Path, data: bytes) -> None:
    """Write *data* to *path* with mode 0600."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def _read_file(path: Path) -> bytes:
    return path.read_bytes()


# ── public API ───────────────────────────────────────────────────────────

def init_store() -> None:
    """Generate a Fernet key and an empty credential store.

    Idempotent — if key and store already exist they are left untouched.
    """
    _ensure_dir()
    if _KEY_PATH.exists() and _STORE_PATH.exists():
        return
    key = Fernet.generate_key()
    _write_secure(_KEY_PATH, key)
    _write_secure(_STORE_PATH, b"{}")


def store_credential(name: str, value: str) -> None:
    """Encrypt and store *value* under *name*."""
    if not _KEY_PATH.exists() or not _STORE_PATH.exists():
        init_store()
    key = _read_file(_KEY_PATH)
    f = Fernet(key)
    store = _load_store(f)
    store[name] = value
    _write_secure(_STORE_PATH, f.encrypt(json.dumps(store).encode()))


def get_credential(name: str) -> str | None:
    """Return the decrypted value for *name*, or None if absent."""
    if not _STORE_PATH.exists():
        return None
    key = _read_file(_KEY_PATH)
    f = Fernet(key)
    store = _load_store(f)
    encrypted = store.get(name)
    if encrypted is None:
        return None
    return f.decrypt(encrypted.encode()).decode()


def list_credentials() -> list[str]:
    """Return sorted list of credential names (decrypted)."""
    if not _STORE_PATH.exists():
        return []
    key = _read_file(_KEY_PATH)
    f = Fernet(key)
    store = _load_store(f)
    return sorted(store.keys())


# ── internals ────────────────────────────────────────────────────────────

def _load_store(f: Fernet, store_path: Path | None = None) -> dict:
    """Decrypt and parse the credential store."""
    raw = _read_file(store_path or _STORE_PATH)
    data = json.loads(f.decrypt(raw).decode())
    if not isinstance(data, dict):
        raise ValueError("credential store has unexpected structure")
    return data


# ── selftest ─────────────────────────────────────────────────────────────

def _selftest() -> None:
    """Run a roundtrip + security selftest.  Prints PASS/FAIL."""
    import tempfile
    import shutil

    # Isolate test to a temp directory so we never touch the real store.
    tmp = Path(tempfile.mkdtemp(prefix="evo_enc_test_"))
    key_path = tmp / "key"
    store_path = tmp / "credentials.enc"

    try:
        # --- 1. roundtrip ---
        _write_secure(key_path, Fernet.generate_key())
        _write_secure(store_path, b"{}")
        f = Fernet(key_path.read_bytes())

        # store — encrypt the whole dict as one blob
        store_data = {"my_secret": "supersecret"}
        _write_secure(store_path, f.encrypt(json.dumps(store_data).encode()))

        # retrieve
        loaded = _load_store(f, store_path)
        decrypted = loaded["my_secret"]
        assert decrypted == "supersecret", f"roundtrip failed: {decrypted!r}"
        print("  roundtrip … PASS")

        # --- 2. no plaintext in file ---
        file_bytes = store_path.read_bytes()
        assert b"supersecret" not in file_bytes, "plaintext found in encrypted file"
        print("  no plaintext in file … PASS")

        # --- 3. mode 600 ---
        for p in (key_path, store_path):
            mode = stat.S_IMODE(p.stat().st_mode)
            assert mode == 0o600, f"{p.name} mode is {oct(mode)}, expected 0o600"
        print("  file modes 0600 … PASS")

        # --- 4. tampered file rejected ---
        tampered = store_path.read_bytes() + b"garbage"
        store_path.write_bytes(tampered)
        try:
            _load_store(f, store_path)
            assert False, "tampered file was not rejected"
        except InvalidToken:
            print("  tampered file rejected … PASS")

        print("\nAll selftests PASSED.")

    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ── entry point ──────────────────────────────────────────────────────────

if __name__ == "__main__":
    _selftest()
