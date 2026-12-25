from __future__ import annotations

import time
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.auth import (
    create_access_token,
    get_password_hash,
    password_fingerprint,
    verify_password,
)
from app.deps import get_current_user, get_db
from app.models import User
from app.schemas import LoginRequest, PasswordChange, Token, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])

MAX_FAILED_LOGINS = 10
FAILED_LOGIN_WINDOW_SECONDS = 300
MAX_TRACKED_CLIENTS = 10_000
# Kept in memory: enough for the single-process deployment this app uses.
_failed_logins: dict[tuple[str, str], list[float]] = defaultdict(list)


def _recent_failures(key: tuple[str, str]) -> list[float]:
    cutoff = time.monotonic() - FAILED_LOGIN_WINDOW_SECONDS
    recent = [t for t in _failed_logins.get(key, []) if t > cutoff]
    if recent:
        _failed_logins[key] = recent
    else:
        _failed_logins.pop(key, None)
    return recent


def _token_for(user: User) -> Token:
    return Token(
        access_token=create_access_token(
            {"sub": user.username, "pwd": password_fingerprint(user.hashed_password)}
        )
    )


@router.post("/login", response_model=Token)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    key = (request.client.host if request.client else "", payload.username)
    if len(_recent_failures(key)) >= MAX_FAILED_LOGINS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed attempts. Please wait five minutes and try again.",
        )

    user = db.query(User).filter(User.username == payload.username).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        if len(_failed_logins) >= MAX_TRACKED_CLIENTS:
            _failed_logins.clear()
        _failed_logins[key].append(time.monotonic())
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Account is inactive"
        )
    _failed_logins.pop(key, None)
    return _token_for(user)


@router.get("/me", response_model=UserOut)
def me(current_user: User = Depends(get_current_user)):
    return current_user


@router.post("/change-password", response_model=Token)
def change_password(
    payload: PasswordChange,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Change the password and sign out every other session."""
    if not verify_password(payload.current_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    current_user.hashed_password = get_password_hash(payload.new_password)
    db.commit()
    db.refresh(current_user)
    return _token_for(current_user)
