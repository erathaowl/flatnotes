"""Local user authentication with revocable sessions."""

from base64 import b32encode
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from pyotp import TOTP

from flatnotes.global_config import AuthType, GlobalConfig
from flatnotes.helpers import get_env
from flatnotes.users import LoginRateLimit, UserStore

from ..base import BaseAuth
from ..models import Login, Token

global_config = GlobalConfig()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/token", auto_error=False)


class LocalAuth(BaseAuth):
    JWT_ALGORITHM = "HS256"

    def __init__(self):
        self.secret_key = get_env("FLATNOTES_SECRET_KEY", mandatory=True)
        self.session_expiry_days = get_env("FLATNOTES_SESSION_EXPIRY_DAYS", default=30, cast_int=True)
        self.is_totp_enabled = global_config.auth_type == AuthType.TOTP
        self.users = UserStore(get_env("FLATNOTES_PATH", mandatory=True), self.secret_key,
                               require_totp=self.is_totp_enabled)
        seed = get_env("FLATNOTES_TOTP_KEY")
        self.totp_key = b32encode(seed.encode()) if seed else None
        user = self.users.bootstrap(get_env("FLATNOTES_USERNAME"), get_env("FLATNOTES_PASSWORD"),
                                    self.totp_key if self.is_totp_enabled else None)
        self.bootstrap_user_id = user["id"]
        self.username = user["username"]
        self.totp = TOTP(self.users.decrypt_secret(user["totp_secret"])) if user["totp_enabled"] else None

    def login(self, data: Login, request=None):
        self.users.rate_limit("global-login", limit=300)
        if request is not None:
            self.users.rate_limit("client:" + (request.client.host if request.client else "unknown"), limit=30)
        return self.issue_token(self.verify_login(data))

    def verify_login(self, data: Login):
        return self.users.verify(data.username, data.password, data.totp)

    def verify_fresh(self, user, password, totp=""):
        current = self.users.verify(user["username"], password, totp or None)
        if current["id"] != user["id"] or current["token_version"] != user["token_version"]:
            raise ValueError("Account credentials changed; sign in again")
        return current

    def issue_token(self, user=None):
        if user is None:
            user = self.users.get(self.bootstrap_user_id)
        current = self.users.get(user["id"])
        if not current or not current["enabled"] or current["token_version"] != user["token_version"]:
            raise ValueError("Invalid authentication credentials")
        if current["temporary_password_expires_at"] is not None and current["temporary_password_expires_at"] <= datetime.now(timezone.utc).timestamp():
            raise ValueError("Temporary credentials expired")
        access_token = self._create_access_token({"sub": current["id"], "ver": current["token_version"]})
        return Token(access_token=access_token)

    def authenticate_setup(self, request: Request, token: str = Depends(oauth2_scheme)):
        if not isinstance(token, str):
            token = request.cookies.get("token")
            if token:
                self.check_cookie_origin(request)
        try:
            return self._validate_token(token)
        except (JWTError, ValueError, TypeError):
            raise HTTPException(401, "Invalid authentication credentials",
                                headers={"WWW-Authenticate": "Bearer"}) from None

    def authenticate(self, request: Request, token: str = Depends(oauth2_scheme)):
        user = self.authenticate_setup(request, token)
        if self.users.setup_required(user):
            raise HTTPException(403, "Complete account setup before accessing notes")
        return user

    @staticmethod
    def check_cookie_origin(request):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return
        if request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "Cross-origin requests are not allowed")
        origin = request.headers.get("origin")
        if not origin or urlsplit(origin).netloc != request.url.netloc or urlsplit(origin).scheme != request.url.scheme:
            raise HTTPException(403, "A same-origin request is required")

    def _validate_token(self, token):
        if not token:
            raise ValueError("Authentication required")
        payload = jwt.decode(token, self.secret_key, algorithms=[self.JWT_ALGORITHM],
                             options={"require_exp": True, "require_sub": True})
        user = self.users.get(payload.get("sub"))
        if not user or not user["enabled"] or payload.get("ver") != user["token_version"]:
            raise ValueError("Invalid authentication credentials")
        if user["temporary_password_expires_at"] is not None and user["temporary_password_expires_at"] <= datetime.now(timezone.utc).timestamp():
            raise ValueError("Temporary credentials expired")
        return user

    def _create_access_token(self, data):
        return jwt.encode({**data, "exp": datetime.now(timezone.utc) + timedelta(days=self.session_expiry_days)},
                          self.secret_key, algorithm=self.JWT_ALGORITHM)

    def _display_totp_enrolment(self):
        """Enrollment is now displayed only in the authenticated account screen."""
