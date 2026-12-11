
import uuid

from fastapi import Cookie, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from jwt.exceptions import InvalidTokenError

from app.db.session import get_db
from app.models.company import Company
from app.models.user import User
from app.core.security import decode_access_token


def get_current_user(
    access_token: str | None = Cookie(default=None),
    db: Session = Depends(get_db)
) -> User:

    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"}
    )

    if not access_token:
        raise credentials_error

    try:
        payload = decode_access_token(access_token)

        user_id = payload.get("sub")

        if not user_id:
            raise credentials_error

        parsed_user_id = uuid.UUID(user_id)

    except (InvalidTokenError, ValueError, TypeError):
        raise credentials_error

    user = db.scalar(
        select(User).where(User.id == parsed_user_id)
    )

    if not user or not user.is_active:
        raise credentials_error

    return user


def get_owned_company(
    company_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> Company:
    """
    Return the company only if it belongs to the logged-in user.
    Someone else's company looks exactly like a company that does not exist.
    """
    company = db.scalar(
        select(Company).where(
            Company.id == company_id,
            Company.owner_user_id == current_user.id
        )
    )

    if not company:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found"
        )

    return company
