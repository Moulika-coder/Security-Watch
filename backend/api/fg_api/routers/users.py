from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from fg_api.core.deps import AdminUser, DbSession, audit
from fg_api.core.security import hash_password
from fg_api.models import Role, User
from fg_api.schemas import UserCreate, UserOut, UserUpdate

router = APIRouter(prefix="/users", tags=["users"])


def _get_or_404(db: DbSession, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return user


def _active_admin_count(db: DbSession) -> int:
    return db.scalar(
        select(func.count()).select_from(User).where(User.role == Role.admin, User.is_active)
    )


@router.get("", response_model=list[UserOut])
def list_users(_: AdminUser, db: DbSession) -> list[User]:
    return list(db.scalars(select(User).order_by(User.id)))


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, admin: AdminUser, db: DbSession) -> User:
    email = body.email.lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already in use")
    user = User(
        email=email,
        full_name=body.full_name,
        password_hash=hash_password(body.password),
        role=body.role,
    )
    db.add(user)
    audit(db, admin, "user_create", email)
    db.commit()
    return user


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: UserUpdate, admin: AdminUser, db: DbSession) -> User:
    user = _get_or_404(db, user_id)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    loses_admin = user.role == Role.admin and (
        changes.get("role", Role.admin) != Role.admin or changes.get("is_active", True) is False
    )
    if loses_admin and _active_admin_count(db) <= 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "Cannot remove the last active admin")
    if "password" in changes:
        user.password_hash = hash_password(changes.pop("password"))
        user.token_version += 1
    for field, value in changes.items():
        setattr(user, field, value)
    audit(db, admin, "user_update", user.email)
    db.commit()
    return user


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(user_id: int, admin: AdminUser, db: DbSession) -> None:
    user = _get_or_404(db, user_id)
    if user.id == admin.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "You cannot delete your own account")
    if user.role == Role.admin and user.is_active and _active_admin_count(db) <= 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "Cannot remove the last active admin")
    audit(db, admin, "user_delete", user.email)
    db.delete(user)
    db.commit()
