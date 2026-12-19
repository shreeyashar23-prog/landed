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
    accounts = client.get("/accounts").json()
    assert {a["currency"] for a in accounts} == {"CAD", "INR"}

    stats = client.get("/stats").json()
    assert stats["transactions"] > 0 and stats["audit"]["ok"] is True

    feed = client.get("/transactions?limit=3").json()
    assert len(feed) == 3 and "source_name" in feed[0]

    tx = client.get(f"/transactions/{feed[0]['id']}").json()
    for ccy in {e["currency"] for e in tx["entries"]}:
        assert sum(e["amount"] for e in tx["entries"] if e["currency"] == ccy) == 0

    rem = client.get("/remittances").json()
    assert len(rem["remittances"]) == 12
    assert rem["what_if"]["could_have_saved"] > 0   # the sample uses a bank

    assert client.get("/").status_code == 200
    assert client.post("/demo/reset").status_code == 200
    assert client.get("/stats").json()["audit"]["ok"] is True


def test_reset_disabled_outside_demo_mode(client):
    assert client.post("/demo/reset").status_code in (404, 405)


def test_remittance_endpoint(client):
    cad = make_account(client, "Family", "CAD")
    inr = make_account(client, "Relatives", "INR")
    client.post("/deposits", json={"account_id": cad, "amount": 200_000},
                headers={"Idempotency-Key": "d"})
    body = {"source_id": cad, "recipient_id": inr, "amount": 100_000, "fee": 0,
            "rate": "63.7471", "mid_rate": "64.0668", "provider": "Western Union"}
    r = client.post("/remittances", json=body, headers={"Idempotency-Key": "r"})
    assert r.status_code == 201
    assert r.json()["delivered"] == 6_374_710
    assert client.post("/remittances", json=body, headers={"Idempotency-Key": "r"}).json()["replayed"]
    bad = {**body, "rate": "not-a-number"}
    assert client.post("/remittances", json=bad, headers={"Idempotency-Key": "x"}).status_code == 400
    assert client.get("/audit").json()["ok"] is True


def test_analysis_endpoints(client):
    m = client.get("/api/market").json()
    assert len(m["history"]) > 2000 and m["windows"]["1y"]["annual_vol"] > 0
    c = client.get("/api/compare?amount=1000").json()
    costs = [r["total_cost"] for r in c["rows"]]
    assert costs == sorted(costs) and len(costs) >= 5
    assert client.get("/api/curves").json()["switches"]
    t = client.get("/api/timing?amount=2000&provider=Wise&pieces=3").json()
    assert t["plans"][0]["sd_inr"] == 0 and len(t["backtests"]) == 2
    assert client.get("/api/timing?provider=Nobody").status_code == 400
    g = client.get("/api/target?rise_pct=1&days=20").json()
    assert 0 < g["model_probability"] < 1
    assert client.get("/api/providers").json()["providers"]
