"""Upstox session lifecycle — daily token refresh and login state.

Upstox uses OAuth 2.0. The access token expires every morning at 03:30 IST.
Provides:
  * status(): {connected, auth_required, reason, user_id, expires_at, hours_remaining}
  * login_url(): the browser URL to start authorization
  * complete_login(code_or_url): exchange redirect code for fresh access token
  * load_cached_session(): restore still-valid token on startup
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import urllib.parse
from datetime import datetime, time as dt_time, timedelta
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo
import requests

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
IST = ZoneInfo("Asia/Kolkata")
ENV_PATH = ROOT / "upstox_secrets.env"
TOKEN_FILE = DATA_DIR / "upstox_session.json"

TOKEN_CUTOFF = dt_time(3, 30)

AUTH_URL = "https://api.upstox.com/v2/login/authorization/dialog"
TOKEN_URL = "https://api.upstox.com/v2/login/authorization/token"
PROFILE_URL = "https://api.upstox.com/v2/user/profile"


def most_recent_token_cutoff(now: Optional[datetime] = None) -> datetime:
    now = now or datetime.now(IST)
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    today = now.replace(hour=TOKEN_CUTOFF.hour, minute=TOKEN_CUTOFF.minute, second=0, microsecond=0)
    return today if now >= today else today - timedelta(days=1)


def next_token_expiry(now: Optional[datetime] = None) -> datetime:
    return most_recent_token_cutoff(now) + timedelta(days=1)


def decode_jwt_expiry(token: str) -> Optional[datetime]:
    try:
        import base64
        payload = token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        exp = data.get("exp")
        if exp:
            return datetime.fromtimestamp(int(exp), tz=ZoneInfo("UTC")).astimezone(IST)
    except Exception:
        pass
    return None


def read_upstox_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for p in (ROOT / "broker_secrets.env", ROOT / "upstox_secrets.env", ROOT / ".env"):
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    env[key.strip()] = value.strip().strip('"').strip("'")
    for key in ("UPSTOX_USER_ID", "UPSTOX_PASSWORD", "UPSTOX_API_KEY", "UPSTOX_API_SECRET", "UPSTOX_REDIRECT_URI", "UPSTOX_ACCESS_TOKEN", "UPSTOX_API_NAME"):
        if os.getenv(key):
            env[key] = os.getenv(key, "")
    return env


class UpstoxAuth:
    def __init__(self, token_file: Path = TOKEN_FILE) -> None:
        self.token_file = token_file
        self._lock = threading.RLock()
        self._access_token: Optional[str] = None
        self._user_id: str = ""
        self._token_issued_at: Optional[datetime] = None
        self._token_expires_at: Optional[datetime] = None
        self._auth_required: bool = True
        self._auth_reason: str = "no token loaded yet"
        self._last_probe: Optional[datetime] = None
        self._last_probe_ok: bool = False
        self.load_cached_session()

    @property
    def access_token(self) -> Optional[str]:
        with self._lock:
            return self._access_token

    def has_valid_token(self) -> bool:
        with self._lock:
            return bool(self._access_token and not self._auth_required)

    def missing_credentials(self) -> list[str]:
        env = read_upstox_env()
        missing = []
        for key in ("UPSTOX_API_KEY", "UPSTOX_API_SECRET", "UPSTOX_REDIRECT_URI"):
            if not env.get(key):
                missing.append(key)
        return missing

    def login_url(self) -> str:
        env = read_upstox_env()
        key = env.get("UPSTOX_API_KEY")
        if not key:
            raise ValueError("Cannot generate login URL: missing UPSTOX_API_KEY")
        redirect_uri = env.get("UPSTOX_REDIRECT_URI") or "http://127.0.0.1:6080/api/broker/upstox/callback"
        params = {
            "response_type": "code",
            "client_id": key,
            "redirect_uri": redirect_uri,
        }
        return f"{AUTH_URL}?{urllib.parse.urlencode(params)}"

    @staticmethod
    def extract_code(raw: str) -> str:
        raw = (raw or "").strip().strip('"').strip("'")
        if not raw:
            return ""
        if "code=" in raw:
            parsed = urllib.parse.urlparse(raw)
            qs = urllib.parse.parse_qs(parsed.query or parsed.fragment or "")
            if qs.get("code"):
                return qs["code"][0].strip()
            return raw.split("code=", 1)[1].split("&")[0].strip()
        return raw

    def complete_login(self, code_or_url: str) -> dict[str, Any]:
        code = self.extract_code(code_or_url)
        if not code:
            raise ValueError("An authorization code (or full redirect URL) is required")
        missing = self.missing_credentials()
        if missing:
            raise ValueError(f"Missing Upstox credentials: {', '.join(missing)}")

        env = read_upstox_env()
        base_uri = env.get("UPSTOX_REDIRECT_URI", "http://127.0.0.1:6080/api/broker/upstox/callback")
        candidates = [base_uri]
        if base_uri.endswith("/"):
            candidates.append(base_uri.rstrip("/"))
        else:
            candidates.append(base_uri + "/")
        if "127.0.0.1" in base_uri:
            candidates.append(base_uri.replace("127.0.0.1", "localhost"))
            candidates.append(base_uri.replace("127.0.0.1", "localhost").rstrip("/") + "/")
        elif "localhost" in base_uri:
            candidates.append(base_uri.replace("localhost", "127.0.0.1"))
            candidates.append(base_uri.replace("localhost", "127.0.0.1").rstrip("/") + "/")
        candidates.extend([
            "http://127.0.0.1:6080/api/broker/upstox/callback",
            "http://localhost:6080/api/broker/upstox/callback",
            "http://127.0.0.1:6080/api/brokers/upstox/callback",
            "http://localhost:6080/api/brokers/upstox/callback",
            "http://127.0.0.1:5100/",
            "http://localhost:5100/"
        ])

        result = None
        first_error = ""
        last_error = ""
        for uri in candidates:
            try:
                try:
                    from swingscreener.ratelimit import get_limiter
                    get_limiter("upstox", 0.95).acquire()
                except Exception:
                    pass
                resp = requests.post(
                    TOKEN_URL,
                    headers={"accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"},
                    data={
                        "code": code,
                        "client_id": env["UPSTOX_API_KEY"],
                        "client_secret": env["UPSTOX_API_SECRET"],
                        "redirect_uri": uri,
                        "grant_type": "authorization_code",
                    },
                    timeout=20,
                )
                if resp.status_code == 429:
                    try:
                        from swingscreener.ratelimit import get_limiter
                        get_limiter("upstox", 0.95).penalize_429()
                    except Exception:
                        pass
                if resp.status_code == 200:
                    result = resp.json() or {}
                    break
                if not first_error:
                    first_error = f"HTTP {resp.status_code}: {resp.text[:300]}"
                last_error = f"HTTP {resp.status_code}: {resp.text[:300]}"
                if "redirect" not in resp.text.lower() and "uri" not in resp.text.lower():
                    break
            except Exception as e:
                if not first_error:
                    first_error = str(e)
                last_error = str(e)

        if not result or not result.get("access_token"):
            detail = first_error or last_error
            hint = ""
            low = detail.lower()
            if "udapi100068" in low or "redirect_uri" in low or "client_id" in low:
                want = env.get("UPSTOX_REDIRECT_URI", "")
                hint = (f" Upstox requires the app's Redirect URI to match '{want}' exactly "
                        f"(scheme, host and port; no trailing slash). Register it under the Upstox "
                        f"developer app's Redirect URIs, or set UPSTOX_REDIRECT_URI to a registered value.")
            raise RuntimeError(f"Upstox rejected token exchange: {detail}{hint}")

        with self._lock:
            self._access_token = result["access_token"]
            self._user_id = result.get("user_id", "") or env.get("UPSTOX_USER_ID", "")
            self._token_issued_at = datetime.now(IST)
            self._token_expires_at = decode_jwt_expiry(self._access_token) or next_token_expiry(self._token_issued_at)
            self._auth_required = False
            self._auth_reason = ""
            os.environ["UPSTOX_ACCESS_TOKEN"] = self._access_token
            if self._user_id:
                os.environ["UPSTOX_USER_ID"] = self._user_id
            self._save_session()
            return {
                "user_id": self._user_id,
                "expires_at": self._token_expires_at.isoformat() if self._token_expires_at else None,
                "issued_at": self._token_issued_at.isoformat() if self._token_issued_at else None,
                "hours_remaining": round(max(0, (self._token_expires_at - datetime.now(IST)).total_seconds()) / 3600.0, 1) if self._token_expires_at else 0.0,
            }

    def _save_session(self) -> None:
        payload = {
            "access_token": self._access_token,
            "user_id": self._user_id,
            "issued_at": self._token_issued_at.isoformat() if self._token_issued_at else None,
            "expires_at": self._token_expires_at.isoformat() if self._token_expires_at else None,
            "api_key_last4": read_upstox_env().get("UPSTOX_API_KEY", "")[-4:],
        }
        try:
            self.token_file.parent.mkdir(parents=True, exist_ok=True)
            self.token_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.error("Failed to save Upstox token: %s", exc)

    def load_cached_session(self) -> None:
        token = ""
        user_id = ""
        issued_at = None
        expires_at = None

        if self.token_file.exists():
            try:
                data = json.loads(self.token_file.read_text(encoding="utf-8"))
                token = data.get("access_token", "")
                user_id = data.get("user_id", "")
                if data.get("issued_at"):
                    issued_at = datetime.fromisoformat(data["issued_at"]).astimezone(IST)
                if data.get("expires_at"):
                    expires_at = datetime.fromisoformat(data["expires_at"]).astimezone(IST)
            except Exception:
                pass

        if not token:
            env = read_upstox_env()
            token = env.get("UPSTOX_ACCESS_TOKEN", "")
            user_id = env.get("UPSTOX_USER_ID", "")

        if token:
            exp = decode_jwt_expiry(token) or expires_at
            now = datetime.now(IST)
            if exp and now >= exp:
                self._auth_required = True
                self._auth_reason = f"token expired at {exp:%Y-%m-%d %H:%M} IST"
                return

            self._access_token = token
            self._user_id = user_id
            self._token_issued_at = issued_at
            self._token_expires_at = exp
            os.environ["UPSTOX_ACCESS_TOKEN"] = token
            self._auth_required = False
            self._auth_reason = ""

    def status(self) -> dict[str, Any]:
        with self._lock:
            token = self._access_token
            expires_at = self._token_expires_at
            now = datetime.now(IST)
            token_expired = bool(expires_at and expires_at <= now)
            if token_expired:
                self._auth_required = True
                self._auth_reason = "token expired"
            connected = bool(token and not self._auth_required and not token_expired)
            secs_left = int((expires_at - now).total_seconds()) if (connected and expires_at) else 0
            hours_left = round(secs_left / 3600.0, 1)
            expiring_soon = bool(connected and secs_left < 3600)
            url = None
            if not connected:
                try:
                    url = self.login_url()
                except Exception:
                    url = None
            return {
                "broker": "UPSTOX",
                "status": "CONNECTED" if connected else ("EXPIRED" if token_expired else "OFFLINE"),
                "connected": connected,
                "auth_required": not connected,
                "reason": "" if connected else (self._auth_reason or ("token expired" if token_expired else "authentication required")),
                "user_id": self._user_id,
                "expires_at": expires_at.isoformat() if expires_at else None,
                "seconds_remaining": max(0, secs_left),
                "hours_remaining": max(0.0, hours_left),
                "expiring_soon": expiring_soon,
                "login_url": url,
            }


_UPSTOX_AUTH_SINGLETON: Optional[UpstoxAuth] = None
_UPSTOX_LOCK = threading.Lock()

def get_upstox_auth() -> UpstoxAuth:
    global _UPSTOX_AUTH_SINGLETON
    with _UPSTOX_LOCK:
        if _UPSTOX_AUTH_SINGLETON is None:
            _UPSTOX_AUTH_SINGLETON = UpstoxAuth()
        return _UPSTOX_AUTH_SINGLETON

def reset_upstox_auth() -> None:
    global _UPSTOX_AUTH_SINGLETON
    with _UPSTOX_LOCK:
        _UPSTOX_AUTH_SINGLETON = None
