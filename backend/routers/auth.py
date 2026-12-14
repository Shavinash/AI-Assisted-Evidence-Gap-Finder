from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..audit import log_action
from ..database import get_db
from ..deps import get_current_user
from ..models import User
from ..schemas import LoginIn, ProfileUpdateIn, RegisterIn, UserOut
from ..security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Hash used to keep login timing similar when the email does not exist.
_DUMMY_HASH = hash_password("dummy-password-1")


def _set_cookie(response: Response, user_id: str) -> None:
    response.set_cookie(
        config.COOKIE_NAME, create_access_token(user_id),
        max_age=config.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        httponly=True, samesite="lax", secure=config.COOKIE_SECURE, path="/",
    )


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(data: RegisterIn, request: Request, response: Response, db: Session = Depends(get_db)):
    email = data.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists.")
    role = "admin" if config.ADMIN_EMAIL and email == config.ADMIN_EMAIL else "user"
    user = User(full_name=data.full_name.strip(), email=email, organisation=data.organisation,
                password_hash=hash_password(data.password), role=role)
    db.add(user)
    db.commit()
    log_action(db, request, user.id, "register", "user", user.id)
    _set_cookie(response, user.id)
    return user


@router.post("/login", response_model=UserOut)
def login(data: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == data.email.lower()))
    ok = verify_password(data.password, user.password_hash if user else _DUMMY_HASH)
    if not user or not ok or not user.is_active:
        log_action(db, request, user.id if user else None, "login_failed", "user", user.id if user else None)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password.")
    log_action(db, request, user.id, "login", "user", user.id)
    _set_cookie(response, user.id)
    return user


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    response.delete_cookie(config.COOKIE_NAME, path="/")
    return {"detail": "Logged out."}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.put("/me", response_model=UserOut)
def update_me(data: ProfileUpdateIn, request: Request, user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    if data.full_name is not None:
        user.full_name = data.full_name.strip()
    if data.organisation is not None:
        user.organisation = data.organisation
    if data.new_password:
        if not data.current_password or not verify_password(data.current_password, user.password_hash):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect.")
        user.password_hash = hash_password(data.new_password)
    db.commit()
    log_action(db, request, user.id, "profile_update", "user", user.id)
    return user
