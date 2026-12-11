from __future__ import annotations

import importlib.util
import json
import os
from typing import Any, Optional
from urllib.parse import urlencode, urlsplit, urlunsplit

import streamlit as st
import streamlit.components.v1 as components

try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover - optional dependency
    load_dotenv = None

if load_dotenv is not None:
    load_dotenv()

_LOGOUT_QUERY_PARAM = "force_local_logout"


def _secret_or_env(name: str, default: str = "") -> str:
    env_value = os.getenv(name)
    if env_value:
        return str(env_value)
    try:
        value = st.secrets.get(name)
    except Exception:
        value = None
    return str(value) if value is not None else default


def _nested_secret(*keys: str) -> Any:
    try:
        current: Any = st.secrets
        for key in keys:
            current = current[key]
        return current
    except Exception:
        return None


def _is_truthy(value: Any) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def is_local_dev_auth_enabled() -> bool:
    return _is_truthy(_secret_or_env("AUTH_LOCAL_DEV_BYPASS", ""))


def _local_dev_is_admin() -> bool:
    return _is_truthy(_secret_or_env("AUTH_LOCAL_DEV_IS_ADMIN", "true"))


def _local_dev_user() -> dict[str, Any]:
    user_id = _secret_or_env("AUTH_LOCAL_DEV_USER_ID", "local-dev-user").strip() or "local-dev-user"
    name = _secret_or_env("AUTH_LOCAL_DEV_USER_NAME", "Local Admin").strip() or "Local Admin"
    email = _secret_or_env("AUTH_LOCAL_DEV_USER_EMAIL", "local-dev@example.com").strip() or "local-dev@example.com"
    claims: dict[str, Any] = {"_local_dev_bypass": True}
    if _local_dev_is_admin():
        claims["local_role"] = "admin"
    return {
        "sub": user_id,
        "name": name,
        "nickname": name,
        "email": email,
        "email_verified": True,
        "picture": "",
        "claims": claims,
    }


def _is_local_dev_user(user: Optional[dict[str, Any]]) -> bool:
    if not user:
        return False
    claims = dict(user.get("claims", {}) or {})
    return bool(claims.get("_local_dev_bypass"))


def _auth0_oidc_configured() -> bool:
    auth_cfg = _nested_secret("auth")
    provider_cfg = _nested_secret("auth", "auth0")
    return bool(auth_cfg and provider_cfg)


def auth0_runtime_status() -> tuple[bool, str]:
    if is_local_dev_auth_enabled():
        return True, "AUTH_LOCAL_DEV_BYPASS is enabled."
    if importlib.util.find_spec("authlib") is None:
        return False, "Λείπει το πακέτο `authlib`. Εγκατέστησέ το από το `requirements.txt`."
    if not hasattr(st, "login") or not hasattr(st, "logout") or not hasattr(st, "user"):
        return False, "Η τρέχουσα έκδοση του Streamlit δεν υποστηρίζει OIDC login/logout."
    if not _auth0_oidc_configured():
        return False, (
            "Λείπει το OIDC configuration. Συμπλήρωσε το `.streamlit/secrets.toml` "
            "με βάση το `.streamlit/secrets.toml.example`."
        )
    return True, ""


def _normalize_domain(domain_or_url: str) -> str:
    raw = str(domain_or_url or "").strip()
    if not raw:
        return ""
    if "://" in raw:
        parts = urlsplit(raw)
        return parts.netloc.strip("/")
    return raw.replace("https://", "").replace("http://", "").strip("/")


def _auth0_domain() -> str:
    configured = _secret_or_env("AUTH0_DOMAIN", "")
    if configured:
        return _normalize_domain(configured)
    metadata_url = _nested_secret("auth", "auth0", "server_metadata_url")
    return _normalize_domain(str(metadata_url or ""))


def _auth0_client_id() -> str:
    configured = _secret_or_env("AUTH0_CLIENT_ID", "")
    if configured:
        return configured
    provider_cfg = _nested_secret("auth", "auth0")
    if provider_cfg is not None and hasattr(provider_cfg, "get"):
        return str(provider_cfg.get("client_id", "") or "")
    return ""


def _current_app_url() -> str:
    try:
        url = str(getattr(st.context, "url", "") or "").strip()
    except Exception:
        url = ""
    if url:
        return url
    return _secret_or_env("AUTH0_FULL_LOGOUT_RETURN_TO", "").strip()


def _base_app_url() -> str:
    explicit = _secret_or_env("AUTH0_FULL_LOGOUT_RETURN_TO", "").strip()
    if explicit:
        return explicit
    current_url = _current_app_url()
    if not current_url:
        return ""
    parts = urlsplit(current_url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _with_query_param(url: str, key: str, value: str) -> str:
    parts = urlsplit(str(url or ""))
    if not parts.scheme or not parts.netloc:
        return url
    query_params = []
    if parts.query:
        for piece in parts.query.split("&"):
            if not piece:
                continue
            name = piece.split("=", 1)[0]
            if name != key:
                query_params.append(piece)
    query_params.append(urlencode({key: value}))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "&".join(query_params), parts.fragment))


def _redirect(url: str) -> None:
    safe_url = json.dumps(str(url or ""))
    components.html(
        f"""
        <script>
        window.top.location.href = {safe_url};
        </script>
        """,
        height=0,
        width=0,
    )


def _claim_value(claims: dict[str, Any], claim_path: str) -> Any:
    if not claim_path:
        return None
    if claim_path in claims:
        return claims.get(claim_path)

    current: Any = claims
    for part in claim_path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current.get(part)
    return current


def _matches_claim_value(value: Any, expected: str) -> bool:
    if isinstance(value, list):
        return any(_matches_claim_value(item, expected) for item in value)
    if isinstance(value, bool):
        return str(value).lower() == str(expected).strip().lower()
    return str(value or "").strip().lower() == str(expected or "").strip().lower()


def _clear_local_session_state() -> None:
    preserved = {}
    for key in ("theme_mode", "main_navigation_page"):
        if key in st.session_state:
            preserved[key] = st.session_state[key]
    for key in list(st.session_state.keys()):
        del st.session_state[key]
    for key, value in preserved.items():
        st.session_state[key] = value


def get_current_user() -> Optional[dict[str, Any]]:
    raw: Optional[dict[str, Any]] = None
    try:
        user = st.user
        if bool(getattr(user, "is_logged_in", False)):
            raw = dict(user.to_dict())
    except Exception:
        raw = None

    if raw is None and is_local_dev_auth_enabled():
        return _local_dev_user()
    if raw is None:
        return None

    return {
        "sub": str(raw.get("sub", "") or raw.get("user_id", "") or ""),
        "name": str(raw.get("name", "") or raw.get("nickname", "") or raw.get("email", "") or "User"),
        "nickname": str(raw.get("nickname", "") or raw.get("preferred_username", "") or raw.get("name", "") or "User"),
        "email": str(raw.get("email", "") or ""),
        "email_verified": bool(raw.get("email_verified", False)),
        "picture": str(raw.get("picture", "") or ""),
        "claims": raw,
    }


def is_authenticated() -> bool:
    return get_current_user() is not None


def is_admin_user(user: Optional[dict[str, Any]] = None) -> bool:
    current_user = user or get_current_user()
    if current_user is None:
        return False
    if _is_local_dev_user(current_user):
        return _local_dev_is_admin()

    claim_path = _secret_or_env("AUTH0_ADMIN_CLAIM_PATH", "").strip()
    if not claim_path:
        return False

    claim_value = _secret_or_env("AUTH0_ADMIN_CLAIM_VALUE", "").strip()
    claim = _claim_value(dict(current_user.get("claims", {}) or {}), claim_path)
    if claim_value:
        return _matches_claim_value(claim, claim_value)
    return bool(claim)


def login_screen(message: str = "Κάνε login με Auth0 για να συνεχίσεις.") -> None:
    ready, status_message = auth0_runtime_status()
    st.title("🔐 Login required")
    st.info(message)
    if not ready:
        st.error(status_message)
        st.caption(
            "Το κουμπί Auth0 login εμφανίζεται μόνο όταν υπάρχουν και το πακέτο `authlib` "
            "και πραγματικές ρυθμίσεις OIDC στο `.streamlit/secrets.toml`."
        )
        if "secrets.toml" in status_message or "OIDC" in status_message:
            st.code(
                "cp .streamlit/secrets.toml.example .streamlit/secrets.toml\n"
                "# Μετά συμπλήρωσε client_id, client_secret και server_metadata_url από το Auth0.",
                language="bash",
            )
        return
    if st.button("Login with Auth0", type="primary"):
        st.login("auth0")


def consume_logout_callback() -> None:
    try:
        logout_flag = st.query_params.get(_LOGOUT_QUERY_PARAM)
    except Exception:
        logout_flag = None
    if logout_flag is None:
        return

    try:
        del st.query_params[_LOGOUT_QUERY_PARAM]
    except Exception:
        pass
    _clear_local_session_state()
    try:
        if bool(getattr(st.user, "is_logged_in", False)):
            st.logout()
    except Exception:
        st.rerun()


def logout() -> None:
    if is_local_dev_auth_enabled():
        _clear_local_session_state()
        st.rerun()
        return

    base_url = _base_app_url()
    domain = _auth0_domain()
    client_id = _auth0_client_id()
    if not (base_url and domain and client_id):
        _clear_local_session_state()
        try:
            st.logout()
        except Exception:
            st.rerun()
        return

    return_to = _with_query_param(base_url, _LOGOUT_QUERY_PARAM, "1")
    logout_url = (
        f"https://{domain}/v2/logout?"
        + urlencode(
            {
                "client_id": client_id,
                "returnTo": return_to,
            }
        )
    )
    _redirect(logout_url)
    st.stop()


__all__ = [
    "auth0_runtime_status",
    "consume_logout_callback",
    "get_current_user",
    "is_admin_user",
    "is_authenticated",
    "is_local_dev_auth_enabled",
    "login_screen",
    "logout",
]
