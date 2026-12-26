"""Each test gets its own empty library in a temporary folder, and never your real one."""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import accounts, config, main, worker  # noqa: E402

LIAR = config.SAMPLES / "fake-news-detection" / "P17-2067.pdf"
STYLE = config.SAMPLES / "fake-news-detection" / "P18-1022.pdf"


class Browser(TestClient):
    """Acts like the web page: remembers the cookie and sends the header the app expects."""

    def __init__(self):
        super().__init__(main.app, headers={"X-Workspace": "1"})

    def upload(self, path, name=None):
        return self.post("/api/papers", files={"file": (name or path.name, path.read_bytes(), "application/pdf")})


@pytest.fixture(scope="session")
def library(tmp_path_factory):
    """One user with two real papers, already read. Shared by the tests that only look."""
    config.DATA = tmp_path_factory.mktemp("library")
    config.LLM_API_KEY = ""
    with Browser() as browser:
        browser.post("/api/sign-up", json={"name": "Aisha", "email": "aisha@example.com", "password": "correct horse"})
        browser.ids = {p.name: browser.upload(p).json()["id"] for p in (LIAR, STYLE)}
        worker.jobs.join()
        yield browser


@pytest.fixture(autouse=True)
def forget_attempts():
    accounts._attempts.clear()
