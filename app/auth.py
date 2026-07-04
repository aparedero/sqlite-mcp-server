import base64
import binascii
import hmac
import os
import secrets
import string

from starlette.responses import Response

from . import config

_PW_FILE = "admin_password.txt"
_ALPHABET = string.ascii_letters + string.digits
_SYMBOLS = string.punctuation
_MIN_LENGTH = 8


def _pw_file_path() -> str:
    return os.path.join(config.DATA_DIR, _PW_FILE)


def _generate() -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(20))


def current_password() -> str:
    if config.ADMIN_PASSWORD_ENV:
        return config.ADMIN_PASSWORD_ENV  # env var always wins over the stored file
    path = _pw_file_path()
    try:
        with open(path, encoding="utf-8") as fh:
            stored = fh.read().strip()
        if stored:
            return stored
    except FileNotFoundError:
        pass
    pw = _generate()
    _write_password_file(pw)
    return pw


def _write_password_file(pw: str) -> None:
    os.makedirs(config.DATA_DIR, exist_ok=True)
    path = _pw_file_path()
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(pw + "\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def password_is_from_env() -> bool:
    return bool(config.ADMIN_PASSWORD_ENV)


def set_password(new_password: str) -> None:
    if password_is_from_env():
        raise PermissionError(
            "Password is fixed by the ADMIN_PASSWORD environment variable; "
            "change it there and restart."
        )
    if not new_password or len(new_password) < _MIN_LENGTH:
        raise ValueError(f"Password must be at least {_MIN_LENGTH} characters.")
    if not any(c in _SYMBOLS for c in new_password):
        raise ValueError("Password must contain at least one symbol (e.g. ! @ # $ % - _).")
    _write_password_file(new_password)


def check(username: str, password: str) -> bool:
    user_ok = hmac.compare_digest(username, config.ADMIN_USER)
    pass_ok = hmac.compare_digest(password, current_password())
    return user_ok and pass_ok


def parse_basic_auth(header: str | None) -> tuple[str, str] | None:
    if not header or not header.lower().startswith("basic "):
        return None
    try:
        raw = base64.b64decode(header[6:].strip()).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return None
    if ":" not in raw:
        return None
    user, _, pw = raw.partition(":")
    return user, pw


def is_authorized(request) -> bool:
    creds = parse_basic_auth(request.headers.get("authorization"))
    return bool(creds) and check(creds[0], creds[1])


def unauthorized() -> Response:
    return Response(
        "401 Unauthorized",
        status_code=401,
        headers={"WWW-Authenticate": 'Basic realm="MCP admin", charset="UTF-8"'},
    )
