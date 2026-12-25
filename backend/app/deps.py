"""FastAPI dependencies shared across routers."""
from __future__ import annotations

from typing import Generator

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlalchemy.orm import Session

from app.auth import decode_access_token, password_fingerprint
from app.database import SessionLocal, lock_for_write
from app.models import User, UserRole

bearer_scheme = HTTPBearer(auto_error=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    credentials_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise credentials_exc
    try:
        payload = decode_access_token(credentials.credentials)
        username: str | None = payload.get("sub")
        if username is None:
            raise credentials_exc
    except JWTError:
        raise credentials_exc

    user = db.query(User).filter(User.username == username).first()
    if user is None or not user.is_active:
        raise credentials_exc
    if payload.get("pwd") != password_fingerprint(user.hashed_password):
        raise credentials_exc  # the password changed after this token was issued
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    """Only administrators may change data."""
    if user.role != UserRole.admin:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user


def get_write_db(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> Session:
    """Session that already holds the write lock, for check-then-save endpoints."""
    lock_for_write(db)
    return db
