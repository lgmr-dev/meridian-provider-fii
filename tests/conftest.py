import pytest

from tests.support import network_guard


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    network_guard.install(monkeypatch)
