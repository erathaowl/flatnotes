"""Authenticated account setup and administrator-managed provisioning."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field
from pyotp import TOTP

from flatnotes.auth.local.local import oauth2_scheme
from flatnotes.context import auth, global_config
from flatnotes.helpers import CustomBaseModel
from flatnotes.logger import logger
from flatnotes.users import LoginRateLimit


def no_store(response: Response):
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(dependencies=[Depends(no_store)])


def setup_user(request: Request, token: str = Depends(oauth2_scheme)):
    if auth is None:
        raise HTTPException(404, "Accounts are not enabled")
    return auth.authenticate_setup(request, token)


def ready_user(request: Request, token: str = Depends(oauth2_scheme)):
    if auth is None:
        raise HTTPException(404, "Accounts are not enabled")
    return auth.authenticate(request, token)


def admin_user(user=Depends(ready_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Administrator access required")
    return user


class FreshCredentials(CustomBaseModel):
    password: str = Field(max_length=4096, repr=False)
    totp: str = Field(default="", max_length=6, repr=False)


class PasswordChange(CustomBaseModel):
    current_password: str = Field(max_length=4096, repr=False)
    new_password: str = Field(min_length=12, max_length=4096, repr=False)
    totp: str = Field(default="", max_length=6, repr=False)


class TotpConfirmation(CustomBaseModel):
    code: str = Field(pattern=r"^[0-9]{6}$", repr=False)


class UserCreate(CustomBaseModel):
    username: str = Field(min_length=1, max_length=64)
    role: Literal["admin", "user"] = "user"


class UserUpdate(CustomBaseModel):
    role: Literal["admin", "user"] | None = None
    enabled: bool | None = None


def fresh(user, password, totp=""):
    try:
        return auth.verify_fresh(user, password, totp)
    except LoginRateLimit:
        raise HTTPException(429, "Too many authentication attempts", headers={"Retry-After": "60"}) from None
    except ValueError:
        raise HTTPException(401, "Invalid account credentials") from None


def session_response(user):
    return {**auth.issue_token(user).model_dump(), "user": auth.users.public(user)}


@router.get("/api/me")
def me(user=Depends(setup_user)):
    return auth.users.public(user)


@router.post("/api/me/password")
def change_password(data: PasswordChange, user=Depends(setup_user)):
    current = fresh(user, data.current_password, data.totp)
    try:
        updated = auth.users.change_password(user["id"], data.new_password, current["token_version"])
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    logger.info("Account password changed: user=%s", user["id"])
    return session_response(updated)


@router.post("/api/me/totp/setup")
def start_totp(data: FreshCredentials, user=Depends(setup_user)):
    current = fresh(user, data.password, data.totp)
    try:
        secret = auth.users.start_totp(user["id"], current["token_version"])
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    return {"secret": secret, "uri": TOTP(secret).provisioning_uri(
        name=user["username"], issuer_name=global_config.site_title)}


@router.post("/api/me/totp/confirm")
def confirm_totp(data: TotpConfirmation, user=Depends(setup_user)):
    try:
        auth.users.rate_limit("totp-confirm:" + user["id"], limit=10)
        updated = auth.users.confirm_totp(user["id"], data.code, user["token_version"])
    except LoginRateLimit:
        raise HTTPException(429, "Too many authentication attempts", headers={"Retry-After": "60"}) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    logger.info("Account TOTP enabled: user=%s", user["id"])
    return session_response(updated)


@router.delete("/api/me/totp")
def disable_totp(data: FreshCredentials, user=Depends(ready_user)):
    if user["totp_required"]:
        raise HTTPException(403, "TOTP is required for this account")
    current = fresh(user, data.password, data.totp)
    try:
        updated = auth.users.disable_totp(user["id"], current["token_version"])
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    logger.info("Account TOTP disabled: user=%s", user["id"])
    return session_response(updated)


@router.get("/api/admin/users")
def list_users(admin=Depends(admin_user)):
    return [auth.users.public(user) for user in auth.users.list_users()]


@router.post("/api/admin/users", status_code=201)
def create_user(data: UserCreate, admin=Depends(admin_user)):
    try:
        user, password = auth.users.create(data.username, data.role)
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    logger.info("Account created: actor=%s target=%s", admin["id"], user["id"])
    return {"user": auth.users.public(user), "temporaryPassword": password}


@router.patch("/api/admin/users/{user_id}")
def update_user(user_id: str, data: UserUpdate, admin=Depends(admin_user)):
    try:
        user = auth.users.update(user_id, data.role, data.enabled)
    except KeyError:
        raise HTTPException(404, "User not found") from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    logger.info("Account updated: actor=%s target=%s", admin["id"], user_id)
    return auth.users.public(user)


def reset(user_id, admin, recover=False):
    try:
        user, password = auth.users.reset_password(user_id, recover=recover)
    except KeyError:
        raise HTTPException(404, "User not found") from None
    if recover:
        from flatnotes.context import passkey_store
        if passkey_store:
            passkey_store.revoke_user(user_id)
    logger.info("Account credentials reset: actor=%s target=%s recovery=%s", admin["id"], user_id, recover)
    return {"user": auth.users.public(user), "temporaryPassword": password}


@router.post("/api/admin/users/{user_id}/reset-password")
def reset_password(user_id: str, admin=Depends(admin_user)):
    return reset(user_id, admin)


@router.post("/api/admin/users/{user_id}/recover")
def recover_account(user_id: str, admin=Depends(admin_user)):
    return reset(user_id, admin, recover=True)


@router.get("/api/share-recipients")
def share_recipients(q: str = "", user=Depends(ready_user)):
    query = q.strip().lower()
    return [{"id": item["id"], "username": item["username"]}
            for item in auth.users.list_users()
            if item["enabled"] and item["id"] != user["id"] and query in item["username"]][:100]
