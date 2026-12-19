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
