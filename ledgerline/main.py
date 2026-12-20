"""HTTP API. Run with:  uvicorn ledgerline.main:app --reload"""
import os
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .db import connect
from .ledger import Ledger, LedgerError
from .remit import service, site
from .seed import seed

STATIC = Path(__file__).parent / "static"


class AccountIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    currency: str = Field(min_length=3, max_length=3, examples=["USD"])


class MoneyIn(BaseModel):
    account_id: str
    amount: int = Field(gt=0, description="Minor units, e.g. 1050 = $10.50")
    description: str | None = Field(default=None, max_length=200)


class TransferIn(BaseModel):
    source_id: str
    dest_id: str
    amount: int = Field(gt=0, description="Minor units, e.g. 1050 = $10.50")
    description: str | None = Field(default=None, max_length=200)


class RemittanceIn(BaseModel):
    source_id: str
    recipient_id: str
    amount: int = Field(gt=0, description="Cents sent, fee included, e.g. 100000 = $1,000.00")
    fee: int = Field(ge=0, description="Upfront fee in cents")
    rate: str = Field(description="Rate the provider gave, e.g. '63.7471' INR per CAD", max_length=20)
    mid_rate: str = Field(description="Mid-market rate at the time", max_length=20)
    provider: str = Field(min_length=1, max_length=60)
    description: str | None = Field(default=None, max_length=200)


def create_app(ledger: Ledger | None = None, demo: bool | None = None) -> FastAPI:
    app = FastAPI(
        title="RupeeCheck",
        description="What it really costs to send money from Canada to India: real quotes, "
                    "hidden FX markups, rate risk, and a double-entry ledger that records it all.",
        version="2.0.0",
    )
    if ledger is None:
        ledger = Ledger(connect(os.getenv("LEDGERLINE_DB", "ledgerline.db")))
    if demo is None:
        demo = os.getenv("LEDGERLINE_DEMO", "1") == "1"
    app.state.ledger = ledger
    if demo and not ledger.list_accounts():
        seed(ledger)

    def get_ledger(request: Request) -> Ledger:
        return request.app.state.ledger

    @app.exception_handler(LedgerError)
    async def ledger_error(_: Request, exc: LedgerError):
        return JSONResponse(status_code=exc.status_code,
                            content={"error": type(exc).__name__, "detail": str(exc)})

    IdemKey = Header(..., alias="Idempotency-Key", min_length=1, max_length=128)

    @app.get("/", include_in_schema=False)
    def dashboard():
        return FileResponse(STATIC / "index.html")

    @app.get("/accounts")
    def list_accounts(ledger: Ledger = Depends(get_ledger)):
        return ledger.list_accounts()

    @app.get("/transactions")
    def recent(limit: int = 50, ledger: Ledger = Depends(get_ledger)):
        return ledger.recent_transactions(min(max(limit, 1), 500))

    @app.get("/stats")
    def stats(ledger: Ledger = Depends(get_ledger)):
        return {**ledger.stats(), "audit": ledger.verify()}

    if demo:
        @app.post("/demo/reset")
        def demo_reset(ledger: Ledger = Depends(get_ledger)):
            """Wipe everything and reload the demo accounts. Demo mode only."""
            ledger.reset()
            return seed(ledger)

    @app.post("/accounts", status_code=201)
    def create_account(body: AccountIn, ledger: Ledger = Depends(get_ledger)):
        return ledger.create_account(body.name, body.currency)

    @app.get("/accounts/{account_id}")
    def get_account(account_id: str, ledger: Ledger = Depends(get_ledger)):
        return ledger.get_account(account_id)

    @app.get("/accounts/{account_id}/statement")
    def statement(account_id: str, limit: int = 100, ledger: Ledger = Depends(get_ledger)):
        return ledger.statement(account_id, min(max(limit, 1), 1000))

    @app.post("/deposits", status_code=201)
    def deposit(body: MoneyIn, idempotency_key: str = IdemKey,
                ledger: Ledger = Depends(get_ledger)):
        return ledger.deposit(body.account_id, body.amount, idempotency_key, body.description)

    @app.post("/withdrawals", status_code=201)
    def withdraw(body: MoneyIn, idempotency_key: str = IdemKey,
                 ledger: Ledger = Depends(get_ledger)):
        return ledger.withdraw(body.account_id, body.amount, idempotency_key, body.description)

    @app.post("/transfers", status_code=201)
    def transfer(body: TransferIn, idempotency_key: str = IdemKey,
                 ledger: Ledger = Depends(get_ledger)):
        return ledger.transfer(body.source_id, body.dest_id, body.amount,
                               idempotency_key, body.description)

    @app.get("/transactions/{tx_id}")
    def get_transaction(tx_id: str, ledger: Ledger = Depends(get_ledger)):
        return ledger.get_transaction(tx_id)

    # ----------------------------------------------------------- remittances
    @app.post("/remittances", status_code=201)
    def send_remittance(body: RemittanceIn, idempotency_key: str = IdemKey,
                        ledger: Ledger = Depends(get_ledger)):
        return ledger.send_remittance(body.source_id, body.recipient_id, body.amount, body.fee,
                                      body.rate, body.mid_rate, body.provider,
                                      idempotency_key, body.description)

    @app.get("/remittances")
    def remittances(ledger: Ledger = Depends(get_ledger)):
        rows = ledger.remittances()
        return {"remittances": rows, "totals": ledger.remittance_totals(),
                "what_if": service.what_if(rows)}

    # -------------------------------------------------------------- analysis
    @app.get("/data.json", include_in_schema=False)
    def page_data():
        if not hasattr(app.state, "page_data"):
            app.state.page_data = {**site.build(), "ledger": True}
        return app.state.page_data

    @app.get("/api/market")
    def market():
        return service.market()

    @app.get("/api/compare")
    def compare(amount: float = Query(1000, gt=0, le=100_000)):
        return service.compare_amount(amount)

    @app.get("/api/curves")
    def curves():
        return service.cost_curves()

    @app.get("/api/providers")
    def providers():
        meta, ps, mid = service.snapshot()
        return {"meta": meta, "mid": mid, "providers": [
            {"name": p.name, "kind": p.kind, "notes": p.notes,
             "points": [{"amount": pt.amount, "fee": pt.fee, "markup": pt.markup} for pt in p.points]}
            for p in ps]}

    @app.get("/api/timing")
    def timing(amount: float = Query(2000, gt=0, le=100_000), provider: str = "Wise",
               pieces: int = Query(4, ge=2, le=8), gap: int = Query(5, ge=1, le=30),
               window: str = "3y", z: float = Query(1.645, ge=0, le=3)):
        try:
            return service.timing_analysis(amount, provider, pieces, gap, window, z)
        except (KeyError, ValueError) as e:
            raise HTTPException(400, f"bad parameter: {e}") from None

    @app.get("/api/target")
    def target(rise_pct: float = Query(1.0, gt=0, le=20), days: int = Query(20, ge=1, le=120),
               window: str = "3y"):
        try:
            return service.target_analysis(rise_pct, days, window)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/audit")
    def audit(ledger: Ledger = Depends(get_ledger)):
        return ledger.verify()

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


_app: FastAPI | None = None


def __getattr__(name: str):
    # Build the default app lazily so importing this module (e.g. in tests)
    # doesn't create a database file. `uvicorn ledgerline.main:app` still works.
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    raise AttributeError(name)
