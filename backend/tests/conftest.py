from secrets import token_hex

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.config import Settings


def pytest_addoption(parser):
    parser.addoption("--postgres", action="store_true", help="Run tests in isolated schemas on the configured local PostgreSQL server.")


@pytest.fixture
def settings(tmp_path, request):
    if not request.config.getoption("--postgres"):
        yield make_test_settings(f"sqlite:///{(tmp_path / 'employees.db').as_posix()}")
        return
    url = make_url(Settings().database_url)
    if url.get_backend_name() != "postgresql" or url.host not in {"localhost", "127.0.0.1", "::1"}:
        pytest.fail("--postgres requires a local PostgreSQL DATABASE_URL.")
    schema = f"shiftsync_test_{token_hex(8)}"
    engine = create_engine(url, connect_args={"connect_timeout": 5})
    created = False
    try:
        with engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        created = True
        isolated = url.update_query_dict({"options": f"-csearch_path={schema}"})
        yield make_test_settings(isolated.render_as_string(hide_password=False))
    finally:
        if created:
            with engine.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        engine.dispose()


def make_test_settings(database_url):
    return Settings(
        database_url=database_url,
        manager_token=token_hex(32),
        mcp_connector_token=token_hex(32),
        mcp_read_token=token_hex(32),
    )
