"""Walk through the API end to end without starting a server.

    python scripts/demo.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient  # noqa: E402

from ledgerline.db import connect  # noqa: E402
from ledgerline.ledger import Ledger  # noqa: E402
from ledgerline.main import create_app  # noqa: E402

client = TestClient(create_app(Ledger(connect(":memory:")), demo=False))


def show(label, resp):
    print(f"\n== {label}  [{resp.status_code}]")
    print(json.dumps(resp.json(), indent=2))


alice = client.post("/accounts", json={"name": "Alice", "currency": "USD"}).json()["id"]
bob = client.post("/accounts", json={"name": "Bob", "currency": "USD"}).json()["id"]

show("Deposit $2,000 to Alice", client.post(
    "/deposits", json={"account_id": alice, "amount": 200_000},
    headers={"Idempotency-Key": "dep-1"}))

show("Transfer $25 Alice -> Bob", client.post(
    "/transfers", json={"source_id": alice, "dest_id": bob, "amount": 2_500,
                        "description": "pizza"},
    headers={"Idempotency-Key": "tx-1"}))

show("Same request retried (network blip): replayed, not double-charged", client.post(
    "/transfers", json={"source_id": alice, "dest_id": bob, "amount": 2_500,
                        "description": "pizza"},
    headers={"Idempotency-Key": "tx-1"}))

show("Brand-new account tries to move $1,900 (risk engine)", client.post(
    "/transfers", json={"source_id": alice, "dest_id": bob, "amount": 190_000},
    headers={"Idempotency-Key": "tx-2"}))

show("Overdraft attempt", client.post(
    "/transfers", json={"source_id": bob, "dest_id": alice, "amount": 10_000_000},
    headers={"Idempotency-Key": "tx-3"}))

show("Alice's statement", client.get(f"/accounts/{alice}/statement"))
show("Audit: do the books balance?", client.get("/audit"))
