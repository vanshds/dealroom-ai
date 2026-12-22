"""Login for Portfolio AI: JWT in an HTTP-only cookie, and per-user ownership.

Ownership is enforced in one place: once `require_user` has run, every ORM read
on that request's session is filtered to the user, and new rows are stamped.
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import os
import re
import secrets
from pathlib import Path

import jwt
from app.core.config import get_settings
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import DateTime, String, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column, with_loader_criteria

from app.db.base import Base
from app.db.session import get_db
from app.portfolio.algo_models import AlgoPaper, AlgoRun, AlgoStrategy, AlgoVersion
from app.portfolio.models import Portfolio

COOKIE = "dealroom_token"
LIFETIME = datetime.timedelta(days=7)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def _secret() -> str:
    """JWT_SECRET if set, otherwise a random key kept in backend/.jwt_secret."""
    if os.environ.get("JWT_SECRET"):
        return os.environ["JWT_SECRET"]
    if os.environ.get("ENVIRONMENT", "").lower() == "production":
        # a key file inside a container disappears on rebuild and would sign everyone out; refuse to guess in production
        raise RuntimeError("JWT_SECRET must be set when ENVIRONMENT=production.")
    path = Path(__file__).resolve().parents[2] / ".jwt_secret"
    if not path.exists():
        path.write_text(secrets.token_hex(32))
    return path.read_text().strip()


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    salt = bytes.fromhex(stored.split("$", 1)[0])
    return hmac.compare_digest(hash_password(password, salt), stored)


def require_user(request: Request, db: Session = Depends(get_db)) -> User:
    header = request.headers.get("authorization", "")
    token = header[7:] if header.lower().startswith("bearer ") else request.cookies.get(COOKIE)
    try:
        user_id = int(jwt.decode(token or "", _secret(), algorithms=["HS256"])["sub"])
    except (jwt.InvalidTokenError, KeyError, ValueError):
        raise HTTPException(401, "Please log in.")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(401, "Please log in.")
    db.info["user_id"] = user.id
    return user


@event.listens_for(Session, "do_orm_execute")
def _only_own_rows(state) -> None:
    uid = state.session.info.get("user_id")
    if uid is None or not state.is_select:
        return
    own = select(AlgoStrategy.__table__.c.id).where(AlgoStrategy.__table__.c.user_id == uid)
    state.statement = state.statement.options(
        with_loader_criteria(Portfolio, Portfolio.user_id == uid),
        with_loader_criteria(AlgoStrategy, AlgoStrategy.user_id == uid),
        *(with_loader_criteria(m, m.strategy_id.in_(own)) for m in (AlgoVersion, AlgoRun, AlgoPaper)),
    )


@event.listens_for(Session, "before_flush")
def _stamp_owner(session, _context, _instances) -> None:
    uid = session.info.get("user_id")
    if uid is None:
        return
    for obj in session.new:
        if isinstance(obj, (Portfolio, AlgoStrategy)):
            obj.user_id = uid


class Credentials(BaseModel):
    email: str
    password: str


router = APIRouter()


def _sign_in(response: Response, user: User) -> dict:
    now = datetime.datetime.now(datetime.timezone.utc)
    token = jwt.encode({"sub": str(user.id), "iat": now, "exp": now + LIFETIME}, _secret(), algorithm="HS256")
    response.set_cookie(COOKIE, token, max_age=int(LIFETIME.total_seconds()), httponly=True, samesite="lax",
                        secure=os.environ.get("COOKIE_SECURE") == "1")
    return {"email": user.email}


@router.post("/register", status_code=201)
def register(body: Credentials, response: Response, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 254:
        raise HTTPException(422, "Enter a valid email address.")
    if not 8 <= len(body.password) <= 128:
        raise HTTPException(422, "Password must be 8 to 128 characters.")
    user = User(email=email, password_hash=hash_password(body.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "That email already has an account. Log in instead.")
    return _sign_in(response, user)


@router.post("/login")
def login(body: Credentials, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    if user is None or not check_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password.")
    return _sign_in(response, user)


@router.post("/logout", status_code=204)
def logout(response: Response):
    response.delete_cookie(COOKIE)


def in_team(email: str) -> bool:
    """The DealRoom workspace is one shared space. With a team list, only those accounts get in; without one it is open in
    development and closed in production, so a public sign-up can never read the team's deals by default."""
    settings = get_settings()
    team = {e.strip().lower() for e in settings.dealroom_team_emails.split(",") if e.strip()}
    if team:
        return email.lower() in team
    return settings.environment.lower() != "production"


def require_team(user: User = Depends(require_user)) -> User:
    if not in_team(user.email):
        raise HTTPException(403, "This workspace is limited to the DealRoom team.")
    return user


@router.get("/me")
def me(user: User = Depends(require_user)):
    return {"email": user.email, "dealroom": in_team(user.email)}
