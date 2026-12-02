"""pytest 公共夹具：强制使用独立的 ccdev_test 库，每个用例清表。"""

import os

# 必须在导入 app.config 之前设置
os.environ.setdefault(
    "DATABASE_URL", "postgresql+psycopg://ccdev:ccdev@127.0.0.1:5432/ccdev_test"
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.database import engine, init_db  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _ensure_schema():
    init_db()
    yield


@pytest.fixture(autouse=True)
def _truncate_tables():
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE TABLE reminder_todos, reminder_dues, reminder_rules, "
                "quiet_hours_settings, operations, sessions, events, calendars, users "
                "RESTART IDENTITY CASCADE"
            )
        )
    yield


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def auth_client(client):
    """注册一个测试账号并返回 (client, headers, user)。"""
    r = client.post(
        "/api/auth/register",
        json={"username": "tester", "display_name": "测试员", "password": "test123456"},
    )
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    cal = client.post("/api/calendars", json={"name": "测试日历", "color": "#123456"}, headers=headers)
    assert cal.status_code == 201, cal.text
    calendar_id = cal.json()["calendar"]["id"]
    return client, headers, calendar_id
