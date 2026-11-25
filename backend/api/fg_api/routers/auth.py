from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import select

from fg_api.core.deps import CurrentUser, DbSession, audit
from fg_api.core.ratelimit import login_throttle
from fg_api.core.security import (
    ACCESS,
    REFRESH,
    create_token,
    decode_token_claims,
    hash_password,
    verify_password,
)
from fg_api.models import User
from fg_api.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    RefreshRequest,
    TokenPair,
    UserOut,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _token_pair(user: User) -> TokenPair:
    return TokenPair(
        access_token=create_token(user.id, ACCESS, user.token_version),
        refresh_token=create_token(user.id, REFRESH, user.token_version),
    )


@router.post("/login", response_model=TokenPair)
def login(body: LoginRequest, request: Request, db: DbSession) -> TokenPair:
    email = body.email.strip().lower()
    client_ip = request.client.host if request.client else "unknown"
    keys = (f"email:{email}", f"ip:{client_ip}")
    wait = max(login_throttle.retry_after(k) for k in keys)
    if wait:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many failed login attempts. Try again later.",
            {"Retry-After": str(wait)},
        )
    user = db.scalar(select(User).where(User.email == email))
    valid = verify_password(body.password, user.password_hash if user else None)
    if not (user and valid and user.is_active):
        for k in keys:
            login_throttle.record_failure(k)
        audit(db, None, "login_failed", body.email[:120])
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    login_throttle.reset(keys[0])
    audit(db, user, "login")
    db.commit()
    return _token_pair(user)


@router.post("/refresh", response_model=TokenPair)
def refresh(body: RefreshRequest, db: DbSession) -> TokenPair:
    claims = decode_token_claims(body.refresh_token, REFRESH)
    user = db.get(User, claims[0]) if claims else None
    if user is None or not user.is_active or claims[1] != user.token_version:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
    return _token_pair(user)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> User:
    return user


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(body: ChangePasswordRequest, user: CurrentUser, db: DbSession) -> None:
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    audit(db, user, "change_password")
    db.commit()
