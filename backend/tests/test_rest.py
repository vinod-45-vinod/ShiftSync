from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import api_router
from app.employees import Base, EmployeeDetails, EmployeeService
from app.workforce_models import Restaurant


def test_manager_can_edit_persisted_drafts(settings):
    engine = create_engine(settings.database_url)
    service = EmployeeService(sessionmaker(engine))
    app = FastAPI()
    app.include_router(api_router(settings, service, engine))
    headers = {"Authorization": f"Bearer {settings.manager_token.get_secret_value()}"}
    connector = {"Authorization": f"Bearer {settings.mcp_connector_token.get_secret_value()}"}

    with TestClient(app) as client:
        assert client.get("/health/live").json() == {"status": "ok"}
        assert client.get("/health/ready").status_code == 503
        Base.metadata.create_all(engine)
        with service.sessions.begin() as session:
            session.add(Restaurant(
                id=1, slug="urban-kitchen", name="The Urban Kitchen", timezone_name="Asia/Kolkata",
                currency="INR", weekly_budget_minor=4_500_000,
            ))
        assert client.get("/health/ready").json() == {"status": "ready"}
        assert client.get("/api/employees").status_code == 401
        assert client.get("/api/employees", headers=connector).status_code == 401
        first = EmployeeDetails(name="Sam Rivera", email="SAM@example.com", role="server")
        draft = service.create_draft(first)
        service.create_draft(EmployeeDetails(name="Alex Lee", email="alex@example.com", role="host"))
        endpoint = f"/api/employees/{draft.id}"
        changes = {"name": "Sam R.", "email": "sam.r@example.com", "role": "host"}
        assert client.put(endpoint, json=changes).status_code == 401
        assert client.put(endpoint, headers=headers, json={**changes, "status": "active"}).status_code == 422
        assert client.put(endpoint, headers=headers, json={**changes, "email": "ALEX@example.com"}).status_code == 409
        assert client.put("/api/employees/999", headers=headers, json=changes).status_code == 404
        saved = client.put(endpoint, headers=headers, json=changes)
        assert saved.status_code == 200
        assert saved.json() == {"id": draft.id, "status": "draft", **changes}

    engine.dispose()
    reopened = create_engine(settings.database_url)
    try:
        records = EmployeeService(sessionmaker(reopened)).list()
        assert records[0].model_dump(mode="json") == saved.json()
        assert records[1].email == "alex@example.com"
    finally:
        reopened.dispose()
