import pytest
from fastapi.testclient import TestClient

from ledgerline.db import connect
from ledgerline.ledger import Ledger
from ledgerline.main import create_app


class FakeClock:
    def __init__(self, start: float = 1_700_000_000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def ledger(clock):
    return Ledger(connect(":memory:"), clock=clock)


@pytest.fixture
def client(ledger):
    return TestClient(create_app(ledger, demo=False))


@pytest.fixture
def funded(ledger, clock):
    """Two USD accounts, aged past the new-account window, Alice holding $1,000."""
    a = ledger.create_account("Alice", "USD")
    b = ledger.create_account("Bob", "USD")
    ledger.deposit(a["id"], 100_000, "seed-alice")
    clock.advance(2 * 24 * 3600)
    return a["id"], b["id"]
