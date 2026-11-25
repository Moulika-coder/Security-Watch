from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from fg_api.core.db import get_db
from fg_api.core.security import ACCESS, decode_token_claims
from fg_api.models import AuditLog, Role, User

DbSession = Annotated[Session, Depends(get_db)]
_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    db: DbSession,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    claims = decode_token_claims(creds.credentials, ACCESS) if creds else None
    user = db.get(User, claims[0]) if claims else None
    if user is None or not user.is_active or claims[1] != user.token_version:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Not authenticated", {"WWW-Authenticate": "Bearer"}
        )
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_admin(user: CurrentUser) -> User:
    if user.role != Role.admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin access required")
    return user


AdminUser = Annotated[User, Depends(require_admin)]


def audit(db: Session, user: User | None, action: str, target: str = "") -> None:
    db.add(AuditLog(user_id=user.id if user else None, action=action, target=target))
