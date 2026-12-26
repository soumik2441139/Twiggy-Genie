"""Stateless OAuth 2.1 (PKCE S256 + Dynamic Client Registration) for remote MCP clients.

Enables Claude Web (claude.ai), ChatGPT Web connectors, and other OAuth-capable MCP clients
to authenticate users directly against Twiggy Genie while keeping raw Bearer tokens and
POST /api/eval/token fully intact.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.auth import Auth
from app.config import Settings
from app.db import Clock
from app.errors import DomainError
from app.schemas import EvalProfileInput

_CITIES = ("Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune")
_CODE_TTL_SECONDS = 300
_SCOPE = "twiggy:order"


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * ((4 - len(data) % 4) % 4)
    return base64.urlsafe_b64decode((data + pad).encode("ascii"))


def _signing_key(settings: Settings) -> bytes:
    if (
        settings.oauth_signing_secret is not None
        and settings.oauth_signing_secret.get_secret_value().strip()
    ):
        secret_material = settings.oauth_signing_secret.get_secret_value().strip()
    elif settings.environment in {"staging", "production"}:
        raise RuntimeError(
            "OAUTH_SIGNING_SECRET must be configured in staging/production environments."
        )
    else:
        secret_material = (
            f"dev-only-oauth-fallback:{settings.database_url.get_secret_value()}"
        )
    seed = f"twiggy-mcp-oauth-v1:{secret_material}"
    return hashlib.sha256(seed.encode("utf-8")).digest()


def _sign_token(settings: Settings, prefix: str, payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = _b64url_encode(raw)
    sig = hmac.new(
        _signing_key(settings), f"{prefix}.{b64}".encode("ascii"), hashlib.sha256
    ).digest()
    return f"{prefix}_{b64}.{_b64url_encode(sig)}"


def _verify_token(settings: Settings, prefix: str, token: str) -> dict[str, Any] | None:
    expected_prefix = f"{prefix}_"
    if not token or not token.startswith(expected_prefix):
        return None
    body = token[len(expected_prefix) :]
    if "." not in body:
        return None
    b64, sig_b64 = body.split(".", 1)
    expected_sig = _b64url_encode(
        hmac.new(
            _signing_key(settings), f"{prefix}.{b64}".encode("ascii"), hashlib.sha256
        ).digest()
    )
    if not hmac.compare_digest(sig_b64, expected_sig):
        return None
    try:
        parsed = json.loads(_b64url_decode(b64).decode("utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _is_allowed_redirect_uri(uri: str) -> bool:
    try:
        parsed = urlparse(uri)
    except Exception:
        return False
    if parsed.fragment:
        return False
    if parsed.scheme == "https" and bool(parsed.netloc):
        return True
    if parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}:
        return True
    return False


def request_origin(request: Request, settings: Settings | None = None) -> str:
    if settings is not None and settings.public_base_url:
        return settings.public_base_url.strip().rstrip("/")
    # Use validated Host header (enforced by TrustedHostMiddleware) rather than
    # spoofable X-Forwarded-Host headers.
    scheme = (request.url.scheme or "https").strip()
    host = (
        (request.headers.get("host") or request.url.netloc or "").split(",")[0].strip()
    )
    return f"{scheme}://{host}"


def _client_ip(request: Request) -> str:
    # Prefer the transport/Lambda source IP (populated from requestContext.http.sourceIp)
    # rather than the spoofable leftmost X-Forwarded-For entry.
    if (
        request.client
        and request.client.host
        and request.client.host not in {"", "unknown"}
    ):
        return request.client.host
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[-1].strip() or "unknown"
    return "unknown"


def _append_query(uri: str, params: dict[str, str]) -> str:
    parsed = urlparse(uri)
    existing = parse_qs(parsed.query, keep_blank_values=True)
    for k, v in params.items():
        if v:
            existing[k] = [v]
    new_query = urlencode(existing, doseq=True)
    return urlunparse(parsed._replace(query=new_query))


def _verify_pkce_s256(code_verifier: str, code_challenge: str) -> bool:
    if not code_verifier or len(code_verifier) < 43 or len(code_verifier) > 128:
        return False
    computed = _b64url_encode(hashlib.sha256(code_verifier.encode("ascii")).digest())
    return hmac.compare_digest(computed, code_challenge)


def _render_authorize_page(
    *,
    client_name: str,
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
    code_challenge_method: str,
    scope: str,
    resource: str,
    eval_enabled: bool,
    error: str | None = None,
) -> str:
    esc = html.escape
    err_html = f'<div class="err" role="alert">{esc(error)}</div>' if error else ""
    city_opts = "".join(f'<option value="{esc(c)}">{esc(c)}</option>' for c in _CITIES)
    demo_section = (
        f"""
        <div class="divider"><span>or try instantly without an account</span></div>
        <form method="post" action="/oauth/authorize" class="form">
          <input type="hidden" name="action" value="demo" />
          <input type="hidden" name="client_id" value="{esc(client_id)}" />
          <input type="hidden" name="redirect_uri" value="{esc(redirect_uri)}" />
          <input type="hidden" name="state" value="{esc(state)}" />
          <input type="hidden" name="code_challenge" value="{esc(code_challenge)}" />
          <input type="hidden" name="code_challenge_method" value="{esc(code_challenge_method)}" />
          <input type="hidden" name="scope" value="{esc(scope)}" />
          <input type="hidden" name="resource" value="{esc(resource)}" />
          <div class="row">
            <select name="city" aria-label="City">{city_opts}</select>
            <select name="diet" aria-label="Diet">
              <option value="veg">Veg</option>
              <option value="nonveg">Non-Veg</option>
              <option value="jain">Jain</option>
              <option value="eggetarian">Eggetarian</option>
            </select>
          </div>
          <button type="submit" class="btn secondary">Continue as Demo Guest (₹500 budget)</button>
        </form>
        """
        if eval_enabled
        else ""
    )

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Connect Twiggy Genie</title>
  <style>
    body {{
      margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #FDF9F3; color: #1C1C18; min-height: 100vh;
      display: flex; align-items: center; justify-content: center; padding: 20px;
    }}
    .card {{
      width: 100%; max-width: 420px; background: #fff; border: 1px solid #DFC0B7;
      border-radius: 22px; padding: 28px; box-shadow: 0 8px 30px rgba(28,28,24,0.06);
    }}
    .badge {{
      display: inline-block; background: #B9EBC8; color: #1E462E; font-size: 12px;
      font-weight: 600; padding: 4px 10px; border-radius: 999px; margin-bottom: 10px;
    }}
    h1 {{ margin: 0 0 6px; font-size: 22px; }}
    .sub {{ margin: 0 0 18px; font-size: 13px; color: #58423B; line-height: 1.45; }}
    .err {{
      background: #FFDAD6; color: #93000A; border: 1px solid #BA1A1A33;
      border-radius: 12px; padding: 10px 12px; font-size: 13px; margin-bottom: 14px;
    }}
    .form {{ display: flex; flex-direction: column; gap: 10px; }}
    label {{ font-size: 12px; font-weight: 600; color: #1C1C18; }}
    input[type="email"], input[type="password"], select {{
      width: 100%; box-sizing: border-box; padding: 10px 12px; font-size: 14px;
      border: 1px solid #DFC0B7; border-radius: 12px; background: #FDF9F3; color: #1C1C18;
    }}
    .row {{ display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }}
    .btn {{
      border: none; border-radius: 999px; padding: 12px 16px; font-size: 14px;
      font-weight: 600; cursor: pointer; background: #972B07; color: #fff;
    }}
    .btn:hover {{ background: #B8431F; }}
    .btn.secondary {{
      background: #F7F3ED; color: #1C1C18; border: 1px solid #DFC0B7;
    }}
    .btn.secondary:hover {{ background: #F1EDE7; }}
    .divider {{
      text-align: center; margin: 18px 0 14px; position: relative; font-size: 11px; color: #58423B;
    }}
    .divider::before {{
      content: ""; position: absolute; left: 0; right: 0; top: 50%; height: 1px; background: #DFC0B7;
    }}
    .divider span {{ position: relative; background: #fff; padding: 0 10px; }}
    .foot {{ margin-top: 16px; font-size: 11px; color: #58423B; line-height: 1.4; }}
  </style>
</head>
<body>
  <main class="card">
    <span class="badge">Twiggy Genie MCP · OAuth 2.1</span>
    <h1>Authorize {esc(client_name)}</h1>
    <p class="sub">
      Sign in with your Twiggy Genie account to give <strong>{esc(client_name)}</strong>
      access to search menus, manage your cart, and place confirmed orders with your
      dietary and allergen safeguards.
    </p>
    {err_html}
    <form method="post" action="/oauth/authorize" class="form">
      <input type="hidden" name="action" value="login" />
      <input type="hidden" name="client_id" value="{esc(client_id)}" />
      <input type="hidden" name="redirect_uri" value="{esc(redirect_uri)}" />
      <input type="hidden" name="state" value="{esc(state)}" />
      <input type="hidden" name="code_challenge" value="{esc(code_challenge)}" />
      <input type="hidden" name="code_challenge_method" value="{esc(code_challenge_method)}" />
      <input type="hidden" name="scope" value="{esc(scope)}" />
      <input type="hidden" name="resource" value="{esc(resource)}" />
      <div>
        <label for="email">Email</label>
        <input id="email" name="email" type="email" required autocomplete="email" placeholder="you@example.com" />
      </div>
      <div>
        <label for="password">Password</label>
        <input id="password" name="password" type="password" required autocomplete="current-password" placeholder="Your Twiggy Genie password" />
      </div>
      <button type="submit" class="btn">Sign in &amp; Connect</button>
    </form>
    {demo_section}
    <p class="foot">
      Every order still requires explicit preview confirmation (and a second confirmation above ₹2,000).
    </p>
  </main>
</body>
</html>"""


def _oauth_error(code: str, description: str, status: int = 400) -> JSONResponse:
    return JSONResponse(
        {"error": code, "error_description": description},
        status_code=status,
        headers={"Cache-Control": "no-store"},
    )


def register_mcp_oauth(
    app: FastAPI, *, auth: Auth, settings: Settings, clock: Clock
) -> None:
    router = APIRouter(include_in_schema=False)

    @router.get("/.well-known/oauth-protected-resource")
    @router.get("/.well-known/oauth-protected-resource/mcp")
    async def protected_resource_metadata(request: Request) -> JSONResponse:
        origin = request_origin(request, settings)
        return JSONResponse(
            {
                "resource": f"{origin}/mcp",
                "authorization_servers": [origin],
                "bearer_methods_supported": ["header"],
                "scopes_supported": [_SCOPE],
                "resource_name": "Twiggy Genie MCP",
            }
        )

    @router.get("/.well-known/oauth-authorization-server")
    @router.get("/.well-known/openid-configuration")
    async def authorization_server_metadata(request: Request) -> JSONResponse:
        origin = request_origin(request, settings)
        return JSONResponse(
            {
                "issuer": origin,
                "authorization_endpoint": f"{origin}/oauth/authorize",
                "token_endpoint": f"{origin}/oauth/token",
                "registration_endpoint": f"{origin}/oauth/register",
                "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code", "refresh_token"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none", "client_secret_post"],
                "scopes_supported": [_SCOPE],
            }
        )

    @router.post("/oauth/register")
    async def dynamic_client_register(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            return _oauth_error("invalid_client_metadata", "JSON body is required.")
        if not isinstance(body, dict):
            return _oauth_error("invalid_client_metadata", "JSON object is required.")
        raw_uris = body.get("redirect_uris")
        if not isinstance(raw_uris, list) or not raw_uris or len(raw_uris) > 10:
            return _oauth_error(
                "invalid_redirect_uri", "At least one redirect_uri is required."
            )
        uris = [str(u).strip() for u in raw_uris if isinstance(u, str) and u.strip()]
        if not uris or not all(_is_allowed_redirect_uri(u) for u in uris):
            return _oauth_error(
                "invalid_redirect_uri",
                "All redirect_uris must use https (or http://localhost).",
            )
        client_name = str(body.get("client_name") or "MCP Client").strip()[:80]
        issued_at = int(clock().timestamp())
        client_id = _sign_token(
            settings,
            "twgc",
            {"uris": uris, "name": client_name, "iat": issued_at},
        )
        return JSONResponse(
            {
                "client_id": client_id,
                "client_id_issued_at": issued_at,
                "client_name": client_name,
                "redirect_uris": uris,
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            },
            status_code=201,
        )

    def _validate_client_and_redirect(
        client_id: str, redirect_uri: str
    ) -> tuple[dict[str, Any] | None, str | None]:
        client = _verify_token(settings, "twgc", client_id)
        if client is None:
            return None, "Unknown or invalid client_id."
        uris = client.get("uris")
        if not isinstance(uris, list) or redirect_uri not in uris:
            return None, "redirect_uri is not registered for this client."
        return client, None

    @router.get("/oauth/authorize", response_model=None)
    async def authorize_get(request: Request) -> HTMLResponse | JSONResponse:
        q = request.query_params
        response_type = q.get("response_type", "")
        client_id = q.get("client_id", "")
        redirect_uri = q.get("redirect_uri", "")
        state = q.get("state", "")
        code_challenge = q.get("code_challenge", "")
        code_challenge_method = q.get("code_challenge_method", "S256")
        scope = q.get("scope", _SCOPE)
        resource = q.get("resource", "")

        if response_type != "code":
            return _oauth_error(
                "unsupported_response_type", "Only response_type=code is supported."
            )
        client, err = _validate_client_and_redirect(client_id, redirect_uri)
        if err or client is None:
            return _oauth_error("invalid_request", err or "Invalid client.")
        if not code_challenge or code_challenge_method != "S256":
            return _oauth_error(
                "invalid_request", "PKCE S256 code_challenge is required."
            )

        page = _render_authorize_page(
            client_name=str(client.get("name") or "MCP Client"),
            client_id=client_id,
            redirect_uri=redirect_uri,
            state=state,
            code_challenge=code_challenge,
            code_challenge_method=code_challenge_method,
            scope=scope,
            resource=resource,
            eval_enabled=settings.eval_enabled,
        )
        return HTMLResponse(page)

    @router.post("/oauth/authorize", response_model=None)
    async def authorize_post(
        request: Request,
    ) -> HTMLResponse | RedirectResponse | JSONResponse:
        raw_body = (await request.body()).decode("utf-8", errors="replace")
        form_multi = parse_qs(raw_body, keep_blank_values=True)
        form = {k: (v[0] if v else "") for k, v in form_multi.items()}

        client_id = form.get("client_id", "")
        redirect_uri = form.get("redirect_uri", "")
        state = form.get("state", "")
        code_challenge = form.get("code_challenge", "")
        code_challenge_method = form.get("code_challenge_method", "S256")
        scope = form.get("scope", _SCOPE)
        resource = form.get("resource", "")
        action = form.get("action", "login")

        client, err = _validate_client_and_redirect(client_id, redirect_uri)
        if err or client is None:
            return _oauth_error("invalid_request", err or "Invalid client.")
        if not code_challenge or code_challenge_method != "S256":
            return _oauth_error(
                "invalid_request", "PKCE S256 code_challenge is required."
            )

        client_name = str(client.get("name") or "MCP Client")
        ip = _client_ip(request)

        try:
            if action == "demo":
                demo_profile = EvalProfileInput(
                    city=form.get("city") or "Bengaluru",
                    diet=(form.get("diet") or "veg"),  # type: ignore[arg-type]
                    allergens=[],
                    budget=500,
                )
                user_id = await run_in_threadpool(
                    lambda: auth.create_demo_user_id(demo_profile, ip)
                )
            else:
                email = form.get("email", "")
                password = form.get("password", "")
                if not email or not password:
                    raise DomainError(
                        "UNAUTHORIZED", "Email and password are required.", 401
                    )
                user_id = await run_in_threadpool(
                    lambda: auth.verify_login_user_id(email, password, ip)
                )
        except (DomainError, ValidationError) as exc:
            msg = (
                exc.problem.message
                if isinstance(exc, DomainError)
                else "Invalid input."
            )
            page = _render_authorize_page(
                client_name=client_name,
                client_id=client_id,
                redirect_uri=redirect_uri,
                state=state,
                code_challenge=code_challenge,
                code_challenge_method=code_challenge_method,
                scope=scope,
                resource=resource,
                eval_enabled=settings.eval_enabled,
                error=msg,
            )
            return HTMLResponse(page, status_code=401)

        code = _sign_token(
            settings,
            "twga",
            {
                "uid": user_id,
                "cid": client_id,
                "ruri": redirect_uri,
                "cc": code_challenge,
                "exp": int(clock().timestamp()) + _CODE_TTL_SECONDS,
            },
        )
        target = _append_query(redirect_uri, {"code": code, "state": state})
        return RedirectResponse(url=target, status_code=302)

    @router.post("/oauth/token")
    async def token_endpoint(request: Request) -> JSONResponse:
        ctype = (request.headers.get("content-type") or "").lower()
        raw_body = (await request.body()).decode("utf-8", errors="replace")
        if "application/json" in ctype:
            try:
                parsed = json.loads(raw_body)
                params = (
                    {str(k): str(v) for k, v in parsed.items() if v is not None}
                    if isinstance(parsed, dict)
                    else {}
                )
            except Exception:
                return _oauth_error("invalid_request", "Malformed JSON body.")
        else:
            multi = parse_qs(raw_body, keep_blank_values=True)
            params = {k: (v[0] if v else "") for k, v in multi.items()}

        grant_type = params.get("grant_type", "")
        ip = _client_ip(request)

        if grant_type == "authorization_code":
            code = params.get("code", "")
            redirect_uri = params.get("redirect_uri", "")
            code_verifier = params.get("code_verifier", "")
            client_id = params.get("client_id", "")

            data = _verify_token(settings, "twga", code)
            if data is None:
                return _oauth_error("invalid_grant", "Invalid authorization code.")
            if int(data.get("exp", 0)) < int(clock().timestamp()):
                return _oauth_error("invalid_grant", "Authorization code has expired.")
            if client_id and client_id != str(data.get("cid", "")):
                return _oauth_error("invalid_grant", "client_id mismatch.")
            if redirect_uri != str(data.get("ruri", "")):
                return _oauth_error("invalid_grant", "redirect_uri mismatch.")
            if not _verify_pkce_s256(code_verifier, str(data.get("cc", ""))):
                return _oauth_error("invalid_grant", "PKCE verification failed.")

            code_digest = hashlib.sha256(code.encode("utf-8")).hexdigest()
            code_exp = int(data.get("exp", 0))
            try:
                access, refresh, expires_in = await run_in_threadpool(
                    lambda: auth.issue_oauth_tokens(
                        str(data["uid"]),
                        code_digest=code_digest,
                        code_exp=code_exp,
                    )
                )
            except DomainError as exc:
                return _oauth_error("invalid_grant", exc.problem.message)

            resp: dict[str, Any] = {
                "access_token": access,
                "token_type": "Bearer",
                "expires_in": expires_in,
                "scope": _SCOPE,
            }
            if refresh:
                resp["refresh_token"] = refresh
            return JSONResponse(resp, headers={"Cache-Control": "no-store"})

        if grant_type == "refresh_token":
            refresh_tok = params.get("refresh_token", "")
            if not refresh_tok:
                return _oauth_error("invalid_request", "refresh_token is required.")
            try:
                tokens = await run_in_threadpool(lambda: auth.refresh(refresh_tok, ip))
            except DomainError:
                return _oauth_error(
                    "invalid_grant", "Refresh token is invalid or expired."
                )
            return JSONResponse(
                {
                    "access_token": tokens.access_token,
                    "token_type": "Bearer",
                    "expires_in": tokens.expires_in,
                    "refresh_token": tokens.refresh_token,
                    "scope": _SCOPE,
                },
                headers={"Cache-Control": "no-store"},
            )

        return _oauth_error(
            "unsupported_grant_type",
            "Only authorization_code and refresh_token grants are supported.",
        )

    app.include_router(router)
