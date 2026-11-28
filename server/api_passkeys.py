"""WebAuthn endpoints for the configured single-user account."""
import hashlib
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.security.utils import get_authorization_scheme_param
from pydantic import Field, StringConstraints
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

from flatnotes.auth.models import Login, Token
from flatnotes.auth.passkeys import InvalidPasskey, PasskeyConflict, PasskeyRateLimit
from flatnotes.context import auth, auth_deps, passkey_store
from flatnotes.helpers import CustomBaseModel

router = APIRouter(prefix="/api/passkeys")


class FreshCredentials(CustomBaseModel):
    password: str = Field(max_length=4096, repr=False)
    totp: str = Field(default="", max_length=6, repr=False)


class Verification(CustomBaseModel):
    challenge_id: str = Field(min_length=43, max_length=43)
    credential: dict[str, Any] = Field(repr=False)


class Registration(Verification):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


def guard(request):
    if request.headers.get("origin") != passkey_store.origin:
        raise HTTPException(403, "Invalid request origin")
    try:
        passkey_store.rate_limit(request.client.host if request.client else "unknown")
    except PasskeyRateLimit:
        raise HTTPException(429, "Too many passkey requests", headers={"Retry-After": "60"})


def session_binding(request):
    scheme, token = get_authorization_scheme_param(request.headers.get("authorization"))
    if scheme.lower() != "bearer":
        token = request.cookies.get("token")
    if not token:
        raise HTTPException(401, "Authentication required")
    return hashlib.sha256(token.encode()).hexdigest()


def verify_fresh(data):
    if auth.is_totp_enabled and (len(data.totp) != 6 or not data.totp.isascii() or not data.totp.isdigit()):
        raise HTTPException(401, "Invalid account credentials")
    password = data.password + data.totp if auth.is_totp_enabled else data.password
    try:
        auth.verify_login(Login(username=auth.username, password=password))
    except ValueError:
        raise HTTPException(401, "Invalid account credentials") from None


@router.post("/register/options", dependencies=auth_deps)
def registration_options(request: Request, data: FreshCredentials, response: Response):
    guard(request)
    verify_fresh(data)
    response.headers["Cache-Control"] = "no-store"
    try:
        return passkey_store.registration_options(session_binding(request))
    except PasskeyConflict:
        raise HTTPException(409, "Passkey limit reached") from None
    except PasskeyRateLimit:
        raise HTTPException(429, "Too many outstanding challenges") from None


@router.post("/register/verify", status_code=201, dependencies=auth_deps)
def register(request: Request, data: Registration, response: Response):
    guard(request)
    response.headers["Cache-Control"] = "no-store"
    try:
        return passkey_store.register(
            data.challenge_id, session_binding(request), data.name, data.credential
        )
    except InvalidPasskey:
        raise HTTPException(400, "Passkey registration failed") from None
    except PasskeyConflict:
        raise HTTPException(409, "Passkey already registered or limit reached") from None


@router.post("/login/options")
def authentication_options(request: Request, response: Response):
    guard(request)
    response.headers["Cache-Control"] = "no-store"
    try:
        return passkey_store.authentication_options()
    except PasskeyRateLimit:
        raise HTTPException(429, "Too many outstanding challenges") from None


@router.post("/login/verify", response_model=Token)
def authenticate(request: Request, data: Verification, response: Response):
    guard(request)
    response.headers["Cache-Control"] = "no-store"
    try:
        passkey_store.authenticate(data.challenge_id, data.credential)
    except InvalidPasskey:
        raise HTTPException(401, "Passkey authentication failed") from None
    return auth.issue_token()


@router.get("", dependencies=auth_deps)
def list_passkeys(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return passkey_store.list_credentials()


@router.delete("/{credential_id}", status_code=204, dependencies=auth_deps)
def delete_passkey(request: Request, credential_id: str, data: FreshCredentials):
    guard(request)
    verify_fresh(data)
    try:
        raw_id = base64url_to_bytes(credential_id)
        if bytes_to_base64url(raw_id) != credential_id:
            raise ValueError()
    except (ValueError, TypeError):
        raise HTTPException(404, "Passkey not found") from None
    if not passkey_store.delete(raw_id):
        raise HTTPException(404, "Passkey not found")
    return Response(status_code=204)
