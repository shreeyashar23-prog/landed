def make_account(client, name="Alice", currency="USD"):
    r = client.post("/accounts", json={"name": name, "currency": currency})
    assert r.status_code == 201
    return r.json()["id"]


def test_full_flow(client, clock):
    a, b = make_account(client), make_account(client, "Bob")
    r = client.post("/deposits", json={"account_id": a, "amount": 50_000},
                    headers={"Idempotency-Key": "d1"})
    assert r.status_code == 201
    clock.advance(10 ** 6)

    r = client.post("/transfers", json={"source_id": a, "dest_id": b, "amount": 1_250},
                    headers={"Idempotency-Key": "t1"})
    assert r.status_code == 201
    tx = r.json()
    assert client.get(f"/transactions/{tx['id']}").json()["amount"] == 1_250
    assert client.get(f"/accounts/{b}").json()["balance"] == 1_250
    assert client.get("/audit").json()["ok"] is True


def test_missing_idempotency_key_is_422(client):
    a, b = make_account(client), make_account(client, "Bob")
    r = client.post("/transfers", json={"source_id": a, "dest_id": b, "amount": 1})
    assert r.status_code == 422


def test_error_mapping(client):
    a, b = make_account(client), make_account(client, "Bob")
    r = client.post("/transfers", json={"source_id": a, "dest_id": b, "amount": 1},
                    headers={"Idempotency-Key": "x"})
    assert r.status_code == 422 and r.json()["error"] == "InsufficientFunds"
    assert client.get("/accounts/acc_missing").status_code == 404


def test_conflicting_replay_is_409(client):
    a = make_account(client)
    client.post("/deposits", json={"account_id": a, "amount": 100},
                headers={"Idempotency-Key": "d"})
    r = client.post("/deposits", json={"account_id": a, "amount": 999},
                    headers={"Idempotency-Key": "d"})
    assert r.status_code == 409


def test_dashboard_endpoints_and_demo_seed(ledger):
    from fastapi.testclient import TestClient
    from ledgerline.main import create_app

    client = TestClient(create_app(ledger, demo=True))
    names = [a["name"] for a in client.get("/accounts").json()]
    assert names[0] == "Shreeya" and "Maya (roommate)" in names

    stats = client.get("/stats").json()
    assert stats["transactions"] > 0 and stats["audit"]["ok"] is True

    feed = client.get("/transactions?limit=3").json()
    assert len(feed) == 3 and "source_name" in feed[0]

    tx = client.get(f"/transactions/{feed[0]['id']}").json()
    assert sum(e["amount"] for e in tx["entries"]) == 0

    assert client.get("/").status_code == 200
    assert client.post("/demo/reset").status_code == 200
    assert client.get("/stats").json()["audit"]["ok"] is True


def test_reset_disabled_outside_demo_mode(client):
    assert client.post("/demo/reset").status_code in (404, 405)
