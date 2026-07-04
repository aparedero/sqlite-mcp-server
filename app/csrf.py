import hmac
import secrets

COOKIE_NAME = "mcp_csrf"
FIELD_NAME = "csrf_token"
FORM_CONTENT_TYPES = ("application/x-www-form-urlencoded", "multipart/form-data")
_TOKEN_BYTES = 32


def get_or_issue(request) -> tuple[str, bool]:
    token = request.cookies.get(COOKIE_NAME, "")
    if len(token) >= _TOKEN_BYTES:
        return token, False
    return secrets.token_urlsafe(_TOKEN_BYTES), True


def attach_cookie(response, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME, token, httponly=True, samesite="strict",
        max_age=60 * 60 * 24 * 365,
    )


def verify(request, submitted) -> bool:
    cookie_token = request.cookies.get(COOKIE_NAME, "")
    return bool(cookie_token) and bool(submitted) and hmac.compare_digest(cookie_token, str(submitted))


def is_form_request(request) -> bool:
    ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
    return ctype in FORM_CONTENT_TYPES


def field(request) -> str:
    token = request.scope.get("_csrf_token", "")
    return f'<input type="hidden" name="{FIELD_NAME}" value="{token}">'
