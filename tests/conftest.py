"""End-to-end tests call a running app and are skipped when there is none."""
import os

import httpx
import pytest

APP_URL = os.getenv("APP_URL", "http://localhost:8000")


@pytest.fixture(scope="session")
def api():
    try:
        httpx.get(f"{APP_URL}/health", timeout=3).raise_for_status()
    except httpx.HTTPError:
        pytest.skip(f"app is not running at {APP_URL}")
    with httpx.Client(base_url=APP_URL, timeout=120) as client:
        yield client
