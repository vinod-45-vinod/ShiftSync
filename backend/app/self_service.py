import re
from datetime import timedelta
from secrets import token_hex

from typing import Annotated

from pydantic import EmailStr, Field, SecretStr, StringConstraints
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.workforce import WorkforceService
from app.workforce_auth import Actor, DomainError, as_utc, encode_password, login, token_digest
from app.workforce_models import ConnectorCredential, EmployeeInvitation, Restaurant, User, utc_now
from app.workforce_schemas import Login, Password

CONNECTOR_PREFIX = "ssm_"


class Registration(Password):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    email: EmailStr
    restaurant_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class InvitationClaim(Password):
    token: SecretStr = Field(min_length=64, max_length=64)


def register(session: Session, body: Registration) -> dict:
    base = re.sub(r"[^a-z0-9]+", "-", body.restaurant_name.lower()).strip("-")
    restaurant = Restaurant(
        slug=f"{base[:60].rstrip('-') or 'restaurant'}-{token_hex(6)}",
        name=body.restaurant_name, timezone_name="Asia/Kolkata", currency="INR",
        weekly_budget_minor=0, enforce_budget=False,
    )
    session.add(restaurant)
    session.flush()
    email = str(body.email).lower()
    session.add(User(
        restaurant_id=restaurant.id, email=email, display_name=body.name,
        role="manager", password_hash=encode_password(body.password.get_secret_value()),
    ))
    session.flush()
    auth = login(session, Login(restaurant=restaurant.slug, email=email, password=body.password))
    return {"restaurant": restaurant.slug, **auth.model_dump()}


def connector_status(app: WorkforceService) -> dict:
    app.actor.manager()
    credential = app.session.get(ConnectorCredential, app.tenant)
    expiry = as_utc(credential.expires_at) if credential else None
    return {"active": expiry is not None and expiry > utc_now(), "expires_at": expiry}


def rotate_connector(app: WorkforceService) -> dict:
    app.actor.manager()
    app.restaurant(lock=True)
    token = CONNECTOR_PREFIX + token_hex(32)
    expiry = utc_now() + timedelta(days=90)
    app.session.merge(ConnectorCredential(
        restaurant_id=app.tenant, token_digest=token_digest(token), expires_at=expiry,
    ))
    return {"token": token, "expires_at": expiry}


def revoke_connector(app: WorkforceService) -> None:
    app.actor.manager()
    app.restaurant(lock=True)
    app.session.execute(delete(ConnectorCredential).where(ConnectorCredential.restaurant_id == app.tenant))


def invite_employee(app: WorkforceService, employee_id: int) -> dict:
    app.actor.manager()
    app.restaurant(lock=True)
    employee = app.employee(employee_id)
    if employee.status != "active":
        raise DomainError("Activate the profile before inviting the employee.")
    if app.session.scalar(select(User.id).where(User.employee_id == employee.id)) is not None:
        raise DomainError("This employee already has a portal account.")
    token = token_hex(32)
    expiry = utc_now() + timedelta(hours=48)
    app.session.merge(EmployeeInvitation(
        employee_id=employee.id, restaurant_id=app.tenant, email=employee.email,
        token_digest=token_digest(token), expires_at=expiry,
    ))
    return {"token": token, "expires_at": expiry}


def claim_invitation(session: Session, body: InvitationClaim) -> dict:
    digest = token_digest(body.token.get_secret_value())
    valid = (
        EmployeeInvitation.token_digest == digest,
        EmployeeInvitation.expires_at > utc_now(),
    )
    invitation = session.scalar(select(EmployeeInvitation).where(*valid))
    error = DomainError("This invitation is invalid or has expired.", 410)
    if invitation is None:
        raise error
    employee_id = invitation.employee_id
    app = WorkforceService(session, Actor(invitation.restaurant_id, "manager", "invitation"))
    restaurant = app.restaurant(lock=True)
    employee = app.employee(employee_id)
    if employee.status != "active" or employee.email != invitation.email:
        raise error
    if session.scalar(select(User.id).where(User.employee_id == employee_id)) is not None:
        raise error
    if not session.execute(delete(EmployeeInvitation).where(
        EmployeeInvitation.token_digest == digest, EmployeeInvitation.expires_at > utc_now(),
    ).execution_options(synchronize_session=False)).rowcount:
        raise error
    app.set_employee_password(employee_id, body.password.get_secret_value())
    session.flush()
    auth = login(session, Login(restaurant=restaurant.slug, email=employee.email, password=body.password))
    return {"restaurant": restaurant.slug, "email": employee.email, **auth.model_dump()}
