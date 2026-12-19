"""HTTP API. Run with:  uvicorn ledgerline.main:app --reload"""
import os
from pathlib import Path

from fastapi import Depends, FastAPI, Header, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .db import connect
from .ledger import Ledger, LedgerError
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


def create_app(ledger: Ledger | None = None, demo: bool | None = None) -> FastAPI:
    app = FastAPI(
        title="Ledgerline",
        description="Double-entry ledger and payments API with idempotency and risk scoring.",
        version="1.0.0",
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
