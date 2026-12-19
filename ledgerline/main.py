"""HTTP API. Run with:  uvicorn ledgerline.main:app --reload"""
import os

from fastapi import Depends, FastAPI, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .db import connect
from .ledger import Ledger, LedgerError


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


def create_app(ledger: Ledger | None = None) -> FastAPI:
    app = FastAPI(
        title="Ledgerline",
        description="Double-entry ledger and payments API with idempotency and risk scoring.",
        version="1.0.0",
    )
    app.state.ledger = ledger or Ledger(connect(os.getenv("LEDGERLINE_DB", "ledgerline.db")))

    def get_ledger(request: Request) -> Ledger:
        return request.app.state.ledger

    @app.exception_handler(LedgerError)
    async def ledger_error(_: Request, exc: LedgerError):
        return JSONResponse(status_code=exc.status_code,
                            content={"error": type(exc).__name__, "detail": str(exc)})

    IdemKey = Header(..., alias="Idempotency-Key", min_length=1, max_length=128)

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

    return app


app = create_app()
