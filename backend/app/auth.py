"""Accounts: sign up, log in, log out, change password, delete account, and `current_user`, the check
every private endpoint uses to know who is asking.

How a login works:
  1. The browser sends email + password once (over HTTPS on the real site).
  2. If they match, the server creates a random token, stores its hash in `sessions`, and sends the token
     back in a cookie marked HttpOnly (JavaScript on the page can't read it, so a malicious script can't
     steal it) and SameSite=Lax (the browser won't attach it to most requests started by other websites).
  3. The browser then sends that cookie automatically with every request; `current_user` looks it up.
"""
from datetime import datetime, timedelta, timezone

import stripe
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import billing
from .config import get_settings
from .db import get_db
from .models import User, UserSession
from .ratelimit import login_failures
from .schemas import LoginIn, PasswordChangeIn, PasswordConfirmIn, SignupIn, UserOut
from .security import hash_password, needs_rehash, new_token, token_hash, verify_password
from .storage import FileStore, get_store

router = APIRouter(prefix="/api/auth", tags=["accounts"])

COOKIE_NAME = "ja_session"
WRONG_LOGIN = "Email or password is incorrect."  # same message either way, so it doesn't reveal which emails exist


# ---------------------------------------------------------------- helpers

def _start_session(db: Session, user: User, response: Response):
    settings = get_settings()
    token = new_token()
    expires = datetime.now(timezone.utc) + timedelta(days=settings.session_days)
    db.add(UserSession(user_id=user.id, token_hash=token_hash(token), expires_at=expires))
    response.set_cookie(COOKIE_NAME, token, max_age=settings.session_days * 86400, httponly=True,
                        samesite="lax", secure=settings.cookie_secure, path="/")


def _end_cookie(response: Response):
    response.delete_cookie(COOKIE_NAME, httponly=True, samesite="lax", secure=get_settings().cookie_secure, path="/")


def _session_for(db: Session, token: str | None) -> UserSession | None:
    if not token:
        return None
    return db.scalar(select(UserSession).where(UserSession.token_hash == token_hash(token),
                                               UserSession.expires_at > datetime.now(timezone.utc)))


def current_user(ja_session: str | None = Cookie(default=None), db: Session = Depends(get_db)) -> User:
    """Dependency for private endpoints: the logged-in user, or a 401 error if there isn't one."""
    session = _session_for(db, ja_session)
    if session is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please log in.")
    user = db.get(User, session.user_id)
    _mark_seen(db, user)
    return user


def _mark_seen(db: Session, user: User):
    """Note that the user is active. Hourly at most, so most requests don't write to the database."""
    t = datetime.now(timezone.utc)
    if user.last_seen_at is None or t - user.last_seen_at > timedelta(hours=1):
        user.last_seen_at = t
        db.commit()


def optional_user(ja_session: str | None = Cookie(default=None), db: Session = Depends(get_db)) -> User | None:
    """Like current_user, for public endpoints with extra options when logged in: None instead of a 401."""
    session = _session_for(db, ja_session)
    return db.get(User, session.user_id) if session else None


def _client_ip(request: Request) -> str:
    # Behind a proxy on the real site this will come from a trusted forwarding header (Stage 9).
    return request.client.host if request.client else "unknown"


# ---------------------------------------------------------------- endpoints

@router.post("/signup", response_model=UserOut, status_code=201, summary="Create an account and log in")
def signup(body: SignupIn, response: Response, db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.email == body.email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists. Try logging in.")
    user = User(email=body.email, password_hash=hash_password(body.password),
                last_login_at=datetime.now(timezone.utc), last_seen_at=datetime.now(timezone.utc))
    db.add(user)
    db.flush()  # gives the new user its id
    _start_session(db, user, response)
    db.commit()
    return user


@router.post("/login", response_model=UserOut, summary="Log in with email and password")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    settings = get_settings()
    email_key, ip_key = f"email:{body.email}", f"ip:{_client_ip(request)}"
    if (login_failures.blocked(email_key, settings.login_attempts_per_email)
            or login_failures.blocked(ip_key, settings.login_attempts_per_ip)):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "Too many failed attempts. Please wait 15 minutes and try again.")

    user = db.scalar(select(User).where(User.email == body.email))
    if not verify_password(body.password, user.password_hash if user else None):
        login_failures.record_failure(email_key)
        login_failures.record_failure(ip_key)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, WRONG_LOGIN)

    login_failures.clear(email_key)
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    user.last_login_at = user.last_seen_at = datetime.now(timezone.utc)
    db.execute(delete(UserSession).where(UserSession.user_id == user.id,
                                         UserSession.expires_at <= datetime.now(timezone.utc)))  # tidy old logins
    _start_session(db, user, response)
    db.commit()
    return user


@router.post("/logout", status_code=204, summary="Log out of this browser")
def logout(response: Response, ja_session: str | None = Cookie(default=None), db: Session = Depends(get_db)):
    if ja_session:
        db.execute(delete(UserSession).where(UserSession.token_hash == token_hash(ja_session)))
        db.commit()
    _end_cookie(response)


@router.get("/me", response_model=UserOut, summary="Who is logged in")
def me(user: User = Depends(current_user)):
    return user


@router.post("/change-password", status_code=204, summary="Change password and log out every other browser")
def change_password(body: PasswordChangeIn, response: Response, user: User = Depends(current_user),
                    ja_session: str | None = Cookie(default=None), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Current password is incorrect.")
    user.password_hash = hash_password(body.new_password)
    # Someone who knew the old password may still be logged in elsewhere: end every other session.
    db.execute(delete(UserSession).where(UserSession.user_id == user.id,
                                         UserSession.token_hash != token_hash(ja_session or "")))
    db.commit()


@router.delete("/me", status_code=204, summary="Delete my account and all my data")
def delete_account(body: PasswordConfirmIn, response: Response, user: User = Depends(current_user),
                   db: Session = Depends(get_db), store: FileStore = Depends(get_store)):
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Password is incorrect.")
    # A Pro subscription is cancelled first, so nobody is charged for an account that no longer exists.
    # If Stripe can't be reached, nothing is deleted: better to ask the user to try again.
    if user.plan == "paid" or user.subscription_status in billing.PAID_STATUSES:
        try:
            billing.cancel_now(user)
        except (billing.BillingOff, stripe.StripeError):
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "We couldn't cancel your Pro subscription just now, so "
                                "your account wasn't deleted. Please try again in a few minutes.") from None
    # The database removes the user's sessions, profile, saved jobs and resume records with them
    # (ondelete=CASCADE). Cost records stay, without the user, for the site's own accounting (ondelete=SET NULL).
    user_id = user.id
    db.delete(user)
    db.commit()
    store.delete_user(user_id)  # the uploaded files themselves
    _end_cookie(response)
