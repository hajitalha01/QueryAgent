import logging

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Response,
    status
)

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.user import User

from app.schemas.auth import (
    SignupRequest,
    SignupResponse,
    LoginRequest,
    LoginResponse,
    MessageResponse,
    UpdateProfileRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    VerifyOTPRequest,
    VerifyOTPResponse,
    ResetPasswordRequest
)

from app.core.security import (
    hash_password,
    verify_password,
    create_access_token
)

from app.core.config import settings
from app.core.rate_limit import rate_limit
from app.api.dependencies import get_current_user
from app.services import otp_service
from app.services.email_service import (
    EmailDeliveryError,
    send_otp_email
)


logger = logging.getLogger("queryagent.auth")

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"]
)


# -------------------------
# HELPERS
# -------------------------

def user_response(user: User) -> SignupResponse:
    return SignupResponse(
        id=str(user.id),
        full_name=user.full_name,
        email=user.email,
        username=user.username,
        is_active=user.is_active,
        is_verified=user.is_verified
    )


def _cookie_options() -> dict:
    return {
        "key": "access_token",
        "httponly": True,
        "secure": settings.cookie_secure,
        "samesite": settings.cookie_samesite,
        "path": "/",
        "domain": settings.COOKIE_DOMAIN or None
    }


# -------------------------
# SIGNUP
# -------------------------

@router.post(
    "/signup",
    response_model=SignupResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("signup", 20, 3600))]
)
def signup(
    user_data: SignupRequest,
    db: Session = Depends(get_db)
):

    existing_user = db.scalar(
        select(User).where(User.email == user_data.email)
    )

    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists"
        )

    if user_data.username:
        username_taken = db.scalar(
            select(User).where(User.username == user_data.username)
        )

        if username_taken:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This username is already taken"
            )

    new_user = User(
        full_name=user_data.full_name,
        email=user_data.email,
        username=user_data.username,
        password_hash=hash_password(user_data.password)
    )

    try:
        db.add(new_user)
        db.commit()
        db.refresh(new_user)

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email or username already exists"
        )

    return user_response(new_user)


# -------------------------
# LOGIN
# -------------------------

@router.post(
    "/login",
    response_model=LoginResponse,
    dependencies=[Depends(rate_limit("login", 30, 300))]
)
def login(
    user_data: LoginRequest,
    response: Response,
    db: Session = Depends(get_db)
):

    user = db.scalar(
        select(User).where(User.email == user_data.email)
    )

    if not user or not verify_password(
        user_data.password,
        user.password_hash
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password"
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is inactive"
        )

    if user_data.remember:
        lifetime_minutes = settings.REMEMBER_ME_EXPIRE_DAYS * 24 * 60
    else:
        lifetime_minutes = settings.ACCESS_TOKEN_EXPIRE_MINUTES

    access_token = create_access_token(
        str(user.id),
        expires_minutes=lifetime_minutes
    )

    response.set_cookie(
        value=access_token,
        max_age=lifetime_minutes * 60,
        **_cookie_options()
    )

    return LoginResponse(
        message="Login successful",
        user=user_response(user)
    )


# -------------------------
# LOGOUT
# -------------------------

@router.post("/logout")
def logout(response: Response):

    options = _cookie_options()
    response.delete_cookie(**options)

    return {
        "message": "Logout successful"
    }


# -------------------------
# CURRENT USER (PROTECTED)
# -------------------------

@router.get(
    "/me",
    response_model=SignupResponse
)
def get_my_profile(
    current_user: User = Depends(get_current_user)
):

    return user_response(current_user)


@router.patch(
    "/me",
    response_model=SignupResponse
)
def update_my_profile(
    profile_data: UpdateProfileRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):

    provided = profile_data.model_fields_set

    if "full_name" in provided and profile_data.full_name:
        current_user.full_name = profile_data.full_name

    if "username" in provided:
        new_username = profile_data.username

        if new_username and new_username != current_user.username:
            taken = db.scalar(
                select(User).where(
                    User.username == new_username,
                    User.id != current_user.id
                )
            )

            if taken:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This username is already taken"
                )

        current_user.username = new_username

    try:
        db.commit()
        db.refresh(current_user)

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This username is already taken"
        )

    return user_response(current_user)


# -------------------------
# CHANGE PASSWORD (LOGGED IN)
# -------------------------

@router.post(
    "/change-password",
    response_model=MessageResponse,
    dependencies=[Depends(rate_limit("change-password", 10, 900))]
)
def change_password(
    data: ChangePasswordRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):

    if not verify_password(
        data.current_password,
        current_user.password_hash
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Your current password is incorrect"
        )

    if data.current_password == data.new_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Choose a new password that is different from the current one"
        )

    current_user.password_hash = hash_password(data.new_password)
    otp_service.invalidate_active_records(db, current_user.id)
    db.commit()

    return MessageResponse(message="Password updated successfully")


# -------------------------
# FORGOT PASSWORD (OTP)
# -------------------------

GENERIC_FORGOT_MESSAGE = (
    "If an account matches, a verification code has been sent to its email address."
)

INVALID_CODE_MESSAGE = "The verification code is invalid or has expired."


def _deliver_otp(email: str, full_name: str, otp: str) -> None:
    """Runs after the response is sent, so timing does not reveal the account."""
    try:
        send_otp_email(
            email,
            full_name,
            otp,
            settings.OTP_EXPIRE_MINUTES
        )

    except EmailDeliveryError as exc:
        # Never log the code itself
        logger.error("Could not send password reset email: %s", exc)

    except Exception:
        logger.exception("Unexpected error while sending password reset email")


@router.post(
    "/forgot-password",
    response_model=MessageResponse,
    dependencies=[Depends(rate_limit("forgot-password", 10, 900))]
)
def forgot_password(
    data: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """
    Always answers the same way, whether or not the account exists, whether
    or not an email was sent.
    """

    user = otp_service.find_user_by_identifier(db, data.identifier)

    if user is not None and user.is_active:
        otp_service.purge_old_records(db)
        otp = otp_service.request_otp(db, user)

        if otp is not None:
            background_tasks.add_task(
                _deliver_otp,
                user.email,
                user.full_name,
                otp
            )

    return MessageResponse(message=GENERIC_FORGOT_MESSAGE)


@router.post(
    "/verify-otp",
    response_model=VerifyOTPResponse,
    dependencies=[Depends(rate_limit("verify-otp", 20, 900))]
)
def verify_otp(
    data: VerifyOTPRequest,
    db: Session = Depends(get_db)
):

    user = otp_service.find_user_by_identifier(db, data.identifier)

    reset_token = None

    if user is not None and user.is_active:
        reset_token = otp_service.verify_otp(db, user, data.otp)

    if reset_token is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=INVALID_CODE_MESSAGE
        )

    return VerifyOTPResponse(
        reset_token=reset_token,
        expires_in_seconds=settings.RESET_TOKEN_EXPIRE_MINUTES * 60
    )


@router.post(
    "/reset-password",
    response_model=MessageResponse,
    dependencies=[Depends(rate_limit("reset-password", 10, 900))]
)
def reset_password(
    data: ResetPasswordRequest,
    db: Session = Depends(get_db)
):

    user = otp_service.find_user_by_identifier(db, data.identifier)

    success = False

    if user is not None and user.is_active:
        success = otp_service.reset_password(
            db,
            user,
            data.reset_token,
            hash_password(data.new_password)
        )

    if not success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This password reset request is invalid or has expired. Please start again."
        )

    return MessageResponse(message="Your password has been reset. You can now log in.")
