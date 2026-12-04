from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.models import User
from app.schemas import AuthOut, LoginIn, RegisterIn, UserOut
from app.security import (
    burn_password_check,
    clear_auth_cookies,
    create_access_token,
    get_current_user,
    hash_password,
    set_auth_cookies,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _issue(user: User, response: Response) -> AuthOut:
    token, exp = create_access_token(user.id)
    set_auth_cookies(response, token, exp)
    return AuthOut(user=UserOut.model_validate(user), access_token=token, expires_at=exp)


@router.post("/register", response_model=AuthOut, status_code=201)
def register(body: RegisterIn, response: Response, db: Session = Depends(get_db)) -> AuthOut:
    email = body.email.lower()
    if db.scalar(select(func.count()).select_from(User).where(User.email == email)):
        raise AppError(409, "EMAIL_TAKEN", "An account with this email already exists")
    user = User(
        email=email,
        password_hash=hash_password(body.password),
        display_name=body.display_name.strip(),
        locale=body.locale,
    )
    db.add(user)
    db.commit()
    return _issue(user, response)


@router.post("/login", response_model=AuthOut)
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)) -> AuthOut:
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None:
        burn_password_check(body.password)
        raise AppError(401, "INVALID_CREDENTIALS", "Email or password is incorrect")
    if not verify_password(user.password_hash, body.password) or not user.is_active:
        raise AppError(401, "INVALID_CREDENTIALS", "Email or password is incorrect")
    return _issue(user, response)


@router.post("/logout", status_code=204)
def logout(response: Response) -> Response:
    clear_auth_cookies(response)
    response.status_code = 204
    return response


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> User:
    return user
