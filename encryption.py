"""encryption.py — encrypted credential store for EVO.

Credentials are encrypted at rest (Fernet: AES-128-CBC + HMAC) in
~/.config/evocode/credentials.enc. The key comes from $EVO_ENCRYPTION_KEY
if set, else ~/.config/evocode/key (0600, dir 0700). Decrypts only in
memory; secrets are never printed. Tampered/corrupt data is rejected
with a clear error, never silently wiped.

    from encryption import store_credential, get_credential, list_credentials
    store_credential("github_token", "...")   # value never echoed back
    token = get_credential("github_token")    # or None
"""
import json
import os
import stat
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

_CONFIG_DIR = Path(os.path.expanduser("~/.config/evocode"))
_KEY_PATH = _CONFIG_DIR / "key"
_STORE_PATH = _CONFIG_DIR / "credentials.enc"


def _ensure_dir() -> None:
    _CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        _CONFIG_DIR.chmod(0o700)
    except OSError:
        pass


def _write_secure(path: Path, data: bytes) -> None:
    """Atomic write with mode 0600 (tightens existing files too)."""
    _ensure_dir()
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".evo-")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        path.chmod(0o600)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _fernet(create: bool = False) -> Fernet | None:
    """Key from env, else key file. Creates key file only when asked."""
    env_key = os.environ.get("EVO_ENCRYPTION_KEY", "").strip()
    if env_key:
        try:
            return Fernet(env_key.encode())
        except Exception as e:
            raise ValueError("EVO_ENCRYPTION_KEY is not a valid Fernet key") from e
    if _KEY_PATH.exists():
        try:
            _KEY_PATH.chmod(0o600)
        except OSError:
            pass
        try:
            return Fernet(_KEY_PATH.read_bytes().strip())
        except Exception as e:
            raise ValueError("credential key file is corrupt; refusing to continue") from e
    if not create:
        return None
    _ensure_dir()
    key = Fernet.generate_key()
    _write_secure(_KEY_PATH, key)
    return Fernet(key)


def _load_store(f: Fernet) -> dict:
    if not _STORE_PATH.exists():
        return {}
    raw = _STORE_PATH.read_bytes()
    if not raw.strip():
        return {}
    try:
        data = json.loads(f.decrypt(raw).decode())
    except InvalidToken as e:
        raise ValueError(
            "credential store cannot be decrypted (wrong key or tampered); "
            "nothing was changed") from e
    except (ValueError, UnicodeDecodeError) as e:
        raise ValueError("credential store is corrupt; nothing was changed") from e
    if not isinstance(data, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in data.items()):
        raise ValueError("credential store has unexpected structure; nothing was changed")
    return data


def init_store() -> None:
    """Create key + empty encrypted store if needed. Idempotent."""
    f = _fernet(create=True)
    if not _STORE_PATH.exists():
        _write_secure(_STORE_PATH, f.encrypt(b"{}"))


def store_credential(name: str, value: str) -> None:
    name = str(name).strip()
    if not name or any(ch.isspace() for ch in name):
        raise ValueError("credential name must be one word, e.g. github_token")
    if not isinstance(value, str) or not value:
        raise ValueError("credential value must be a non-empty string")
    f = _fernet(create=True)
    store = _load_store(f)
    store[name] = value
    _write_secure(_STORE_PATH, f.encrypt(json.dumps(store).encode()))


def get_credential(name: str) -> str | None:
    f = _fernet()
    if f is None:
        return None
    return _load_store(f).get(str(name).strip())


def delete_credential(name: str) -> bool:
    f = _fernet()
    if f is None:
        return False
    store = _load_store(f)
    if str(name).strip() not in store:
        return False
    del store[str(name).strip()]
    _write_secure(_STORE_PATH, f.encrypt(json.dumps(store).encode()))
    return True


def list_credentials() -> list[str]:
    """Names only — values are never listed or printed."""
    f = _fernet()
    if f is None:
        return []
    return sorted(_load_store(f).keys())


def _selftest() -> None:
    """Roundtrip on a temp store; never touches the real one."""
    import shutil
    global _CONFIG_DIR, _KEY_PATH, _STORE_PATH
    tmp = Path(tempfile.mkdtemp(prefix="evo_enc_test_"))
    saved = (_CONFIG_DIR, _KEY_PATH, _STORE_PATH)
    _CONFIG_DIR, _KEY_PATH, _STORE_PATH = tmp, tmp / "key", tmp / "credentials.enc"
    try:
        init_store(); init_store()  # idempotent
        store_credential("my_secret", "supersecret-value")
        assert get_credential("my_secret") == "supersecret-value"
        assert get_credential("missing") is None
        assert list_credentials() == ["my_secret"]
        assert b"supersecret" not in _STORE_PATH.read_bytes()
        for p in (_KEY_PATH, _STORE_PATH):
            assert stat.S_IMODE(p.stat().st_mode) == 0o600, p
        assert stat.S_IMODE(tmp.stat().st_mode) == 0o700
        raw = _STORE_PATH.read_bytes()
        _STORE_PATH.write_bytes(raw + b"garbage")
        try:
            get_credential("my_secret")
            raise AssertionError("tampered store not rejected")
        except ValueError:
            pass
        _STORE_PATH.write_bytes(raw)
        assert delete_credential("my_secret") and list_credentials() == []
        print("encryption selftest PASS")
    finally:
        _CONFIG_DIR, _KEY_PATH, _STORE_PATH = saved
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    _selftest()
