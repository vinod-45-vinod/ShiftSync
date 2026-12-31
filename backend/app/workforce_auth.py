from dataclasses import dataclass
from datetime import timedelta, timezone
from hashlib import pbkdf2_hmac, sha256
from secrets import compare_digest, token_hex

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.employees import Employee
from app.workforce_models import LoginSession, Restaurant, User, utc_now
from app.workforce_schemas import AuthSession, Login

ITERATIONS = 600_000
TOKEN_LIFETIME = timedelta(hours=8)


class DomainError(ValueError):
    def __init__(self, detail, status_code: int = 409):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


@dataclass(frozen=True)
class Actor:
    restaurant_id: int
    role: str
    label: str
    employee_id: int | None = None
    source: str = "rest"

    def manager(self) -> None:
        if self.role != "manager":
            raise DomainError("Manager role required.", 403)


def encode_password(password: str) -> str:
    salt = token_hex(16)
    digest = pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS).hex()
    return f"pbkdf2-sha256${ITERATIONS}${salt}${digest}"


def verify_password(password: str, encoded: str | None) -> bool:
    encoded = encoded or f"pbkdf2-sha256${ITERATIONS}${'0' * 32}${'0' * 64}"
    _, iterations, salt, digest = encoded.split("$")
    calculated = pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations)).hex()
    return compare_digest(calculated, digest)


def token_digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def as_utc(value):
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def active_user(session: Session, user: User) -> bool:
    if user.role == "manager":
        return True
    employee = session.get(Employee, user.employee_id)
    return employee is not None and employee.restaurant_id == user.restaurant_id and employee.status == "active"


def login(session: Session, data: Login) -> AuthSession:
    user = session.scalar(
        select(User).join(Restaurant).where(Restaurant.slug == data.restaurant, User.email == str(data.email).lower())
    )
    verified = verify_password(data.password.get_secret_value(), user.password_hash if user else None)
    if not verified or user is None or not active_user(session, user):
        raise DomainError("Invalid credentials.", 401)
    now = utc_now()
    token = token_hex(32)
    expiry = now + TOKEN_LIFETIME
    session.execute(delete(LoginSession).where(LoginSession.user_id == user.id, LoginSession.expires_at <= now))
    session.add(LoginSession(token_digest=token_digest(token), user_id=user.id, expires_at=expiry))
    return AuthSession(access_token=token, expires_at=expiry, role=user.role)


def user_for_token(session: Session, token: str) -> tuple[User, LoginSession] | None:
    if len(token) != 64 or not token.isascii() or not token.isalnum():
        return None
    login_session = session.get(LoginSession, token_digest(token))
    if login_session is None or as_utc(login_session.expires_at) <= utc_now():
        return None
    user = session.get(User, login_session.user_id)
    if user is None or not active_user(session, user):
        return None
    return user, login_session


def actor_for_token(session: Session, token: str) -> Actor | None:
    identity = user_for_token(session, token)
    if identity is None:
        return None
    user, _ = identity
    return Actor(user.restaurant_id, user.role, f"user:{user.id}", employee_id=user.employee_id)
