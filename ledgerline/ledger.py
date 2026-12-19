"""Core ledger logic: accounts, double-entry postings, idempotency, balances."""
from __future__ import annotations

import functools
import hashlib
import json
import sqlite3
import threading
import time
import uuid
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from typing import Callable

from .fraud import RiskConfig, assess

WORLD_ACCOUNT_PREFIX = "sys_world_"   # the outside world: source of deposits

# Where the money in a remittance goes besides the recipient. These are
# system accounts, one per currency, created on first use.
SYSTEM_ACCOUNTS = {
    "fees": "Transfer fees paid",
    "fxmarkup": "Hidden FX markup paid",
    "fx": "Currency conversion (clearing)",
}


class LedgerError(Exception):
    status_code = 400


class NotFound(LedgerError):
    status_code = 404


class InsufficientFunds(LedgerError):
    status_code = 422


class IdempotencyConflict(LedgerError):
    status_code = 409


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _hash_request(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _locked(method):
    """Serialise access to the shared SQLite connection across API threads."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


class Ledger:
    def __init__(self, conn: sqlite3.Connection,
                 clock: Callable[[], float] = time.time,
                 risk: RiskConfig | None = None):
        self.conn = conn
        self.clock = clock
        self.risk = risk or RiskConfig()
        # sqlite3 connections are shared across FastAPI worker threads, so
        # serialise writers in-process as well as with BEGIN IMMEDIATE.
        self._lock = threading.RLock()

    # ---------------------------------------------------------------- accounts
    def create_account(self, name: str, currency: str,
                       created_at: float | None = None) -> dict:
        name = name.strip()
        if not name:
            raise LedgerError("name is required")
        currency = currency.upper()
        if len(currency) != 3 or not currency.isalpha():
            raise LedgerError("currency must be a 3-letter ISO code")
        acc_id = _new_id("acc")
        with self._lock:
            self.conn.execute(
                "INSERT INTO accounts (id, name, currency, kind, allow_negative, created_at) "
                "VALUES (?, ?, ?, 'customer', 0, ?)",
                (acc_id, name, currency, self.clock() if created_at is None else created_at),
            )
        return self.get_account(acc_id)

    def _world(self, currency: str) -> str:
        acc_id = WORLD_ACCOUNT_PREFIX + currency.lower()
        self.conn.execute(
            "INSERT OR IGNORE INTO accounts (id, name, currency, kind, allow_negative, created_at) "
            "VALUES (?, ?, ?, 'system', 1, ?)",
            (acc_id, f"External funds ({currency})", currency, self.clock()),
        )
        return acc_id

    def _system(self, purpose: str, currency: str) -> str:
        acc_id = f"sys_{purpose}_{currency.lower()}"
        self.conn.execute(
            "INSERT OR IGNORE INTO accounts (id, name, currency, kind, allow_negative, created_at) "
            "VALUES (?, ?, ?, 'system', 1, ?)",
            (acc_id, f"{SYSTEM_ACCOUNTS[purpose]} ({currency})", currency, self.clock()),
        )
        return acc_id

    def _account_row(self, acc_id: str) -> sqlite3.Row:
        row = self.conn.execute("SELECT * FROM accounts WHERE id = ?", (acc_id,)).fetchone()
        if row is None:
            raise NotFound(f"account {acc_id} not found")
        return row

    def balance(self, acc_id: str) -> int:
        return self.conn.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM entries WHERE account_id = ?", (acc_id,)
        ).fetchone()[0]

    @_locked
    def get_account(self, acc_id: str) -> dict:
        row = self._account_row(acc_id)
        return {
            "id": row["id"], "name": row["name"], "currency": row["currency"],
            "kind": row["kind"], "balance": self.balance(acc_id),
            "created_at": row["created_at"],
        }

    @_locked
    def list_accounts(self) -> list[dict]:
        rows = self.conn.execute(
            """SELECT a.*, COALESCE(SUM(e.amount), 0) AS balance
               FROM accounts a LEFT JOIN entries e ON e.account_id = a.id
               WHERE a.kind = 'customer' GROUP BY a.id ORDER BY a.rowid"""
        ).fetchall()
        return [{"id": r["id"], "name": r["name"], "currency": r["currency"],
                 "kind": r["kind"], "balance": r["balance"], "created_at": r["created_at"]}
                for r in rows]

    @_locked
    def recent_transactions(self, limit: int = 50) -> list[dict]:
        rows = self.conn.execute(
            """SELECT t.*, s.name AS source_name, d.name AS dest_name
               FROM transactions t
               JOIN accounts s ON s.id = t.source_id JOIN accounts d ON d.id = t.dest_id
               ORDER BY t.rowid DESC LIMIT ?""", (limit,)
        ).fetchall()
        return [self._tx_dict(r) for r in rows]

    @_locked
    def stats(self) -> dict:
        row = self.conn.execute(
            """SELECT COUNT(*) AS n,
                      COALESCE(SUM(CASE WHEN status != 'declined' THEN amount END), 0) AS volume,
                      COALESCE(SUM(status = 'flagged'), 0) AS flagged,
                      COALESCE(SUM(status = 'declined'), 0) AS declined,
                      COALESCE(SUM(CASE WHEN status = 'declined' THEN amount END), 0) AS blocked
               FROM transactions"""
        ).fetchone()
        entries = self.conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        return {"transactions": row["n"], "volume": row["volume"], "flagged": row["flagged"],
                "declined": row["declined"], "blocked_amount": row["blocked"],
                "entries": entries}

    def reset(self) -> None:
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            for table in ("entries", "remittances", "transactions", "accounts"):
                self.conn.execute(f"DELETE FROM {table}")
            self.conn.execute("COMMIT")

    @_locked
    def statement(self, acc_id: str, limit: int = 100) -> list[dict]:
        self._account_row(acc_id)
        rows = self.conn.execute(
            """SELECT e.transaction_id, e.amount, e.created_at, t.kind, t.description,
                      SUM(e.amount) OVER (ORDER BY e.id) AS running_balance
               FROM entries e JOIN transactions t ON t.id = e.transaction_id
               WHERE e.account_id = ? ORDER BY e.id DESC LIMIT ?""",
            (acc_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------ transactions
    def deposit(self, account_id: str, amount: int, idempotency_key: str,
                description: str | None = None) -> dict:
        return self._post("deposit", None, account_id, amount, idempotency_key, description)

    def withdraw(self, account_id: str, amount: int, idempotency_key: str,
                 description: str | None = None) -> dict:
        return self._post("withdrawal", account_id, None, amount, idempotency_key, description)

    def transfer(self, source_id: str, dest_id: str, amount: int,
                 idempotency_key: str, description: str | None = None) -> dict:
        if source_id == dest_id:
            raise LedgerError("source and destination must differ")
        return self._post("transfer", source_id, dest_id, amount, idempotency_key, description)

    @_locked
    def get_transaction(self, tx_id: str) -> dict:
        row = self.conn.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,)).fetchone()
        if row is None:
            raise NotFound(f"transaction {tx_id} not found")
        tx = self._tx_dict(row)
        tx["entries"] = [dict(e) for e in self.conn.execute(
            """SELECT e.account_id, a.name AS account_name, e.amount, e.currency
               FROM entries e JOIN accounts a ON a.id = e.account_id
               WHERE e.transaction_id = ? ORDER BY e.id""", (tx_id,))]
        return tx

    @staticmethod
    def _tx_dict(row: sqlite3.Row) -> dict:
        d = dict(row)
        d["risk_reasons"] = json.loads(d["risk_reasons"])
        d.pop("request_hash", None)
        return d

    def _post(self, kind: str, source_id: str | None, dest_id: str | None,
              amount: int, idempotency_key: str, description: str | None) -> dict:
        if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
            raise LedgerError("amount must be a positive integer of minor units (cents)")
        if not idempotency_key:
            raise LedgerError("idempotency key is required")

        req_hash = _hash_request({"kind": kind, "source": source_id, "dest": dest_id,
                                  "amount": amount, "description": description})

        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                existing = self.conn.execute(
                    "SELECT * FROM transactions WHERE idempotency_key = ?", (idempotency_key,)
                ).fetchone()
                if existing is not None:
                    self.conn.execute("COMMIT")
                    if existing["request_hash"] != req_hash:
                        raise IdempotencyConflict(
                            "idempotency key reused with a different request")
                    return {**self._tx_dict(existing), "replayed": True}

                result = self._post_locked(kind, source_id, dest_id, amount,
                                           idempotency_key, req_hash, description)
                self.conn.execute("COMMIT")
                return result
            except IdempotencyConflict:
                raise
            except Exception:
                if self.conn.in_transaction:
                    self.conn.execute("ROLLBACK")
                raise

    def _post_locked(self, kind, source_id, dest_id, amount, idem_key, req_hash, description):
        now = self.clock()
        if kind == "deposit":
            dest = self._account_row(dest_id)
            currency = dest["currency"]
            source_id = self._world(currency)
        elif kind == "withdrawal":
            src = self._account_row(source_id)
            currency = src["currency"]
            dest_id = self._world(currency)
        else:
            src, dest = self._account_row(source_id), self._account_row(dest_id)
            if src["currency"] != dest["currency"]:
                raise LedgerError(
                    f"currency mismatch: {src['currency']} -> {dest['currency']}")
            currency = src["currency"]

        source = self._account_row(source_id)
        balance = self.balance(source_id)
        if not source["allow_negative"] and balance < amount:
            raise InsufficientFunds(f"balance {balance} < amount {amount}")

        status, score, reasons = "posted", 0, []
        if kind != "deposit":
            risk = assess(self.conn, source, amount, balance, now, self.risk)
            status, score, reasons = risk.decision, risk.score, risk.reasons

        tx_id = _new_id("tx")
        self.conn.execute(
            """INSERT INTO transactions (id, idempotency_key, request_hash, kind, status,
                   amount, currency, source_id, dest_id, description, risk_score,
                   risk_reasons, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (tx_id, idem_key, req_hash, kind, status, amount, currency, source_id,
             dest_id, description, score, json.dumps(reasons), now),
        )
        if status != "declined":
            self.conn.executemany(
                "INSERT INTO entries (transaction_id, account_id, amount, currency, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                [(tx_id, source_id, -amount, currency, now),
                 (tx_id, dest_id, amount, currency, now)],
            )
        row = self.conn.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,)).fetchone()
        return {**self._tx_dict(row), "replayed": False}


    # -------------------------------------------------------------- remittance
    def send_remittance(self, source_id: str, recipient_id: str, amount: int, fee: int,
                        rate: str | float, mid_rate: str | float, provider: str,
                        idempotency_key: str, description: str | None = None,
                        created_at: float | None = None) -> dict:
        """Record money sent abroad, splitting its cost into honest lines.

        For $1,000 with a $5 fee at a rate 1% under mid (mid 64.00, rate 63.36):
            net        = 1000 - 5                       = $995.00
            delivered  = 995 * 63.36                    = INR 63,043.20
            at mid     = 63,043.20 / 64.00              = $985.05
            markup     = 995 - 985.05                   = $9.95

            CAD  family account              -1000.00
            CAD  Transfer fees paid              +5.00
            CAD  Hidden FX markup paid           +9.95
            CAD  Currency conversion           +985.05     (sums to 0 in CAD)
            INR  Currency conversion        -63,043.20
            INR  recipient                  +63,043.20     (sums to 0 in INR)

        The conversion account is valued at the mid-market rate, so whatever
        the provider kept by giving a worse rate shows up as its own line.
        """
        if not isinstance(fee, int) or isinstance(fee, bool) or fee < 0:
            raise LedgerError("fee must be a non-negative integer of cents")
        if not isinstance(amount, int) or isinstance(amount, bool) or amount <= fee:
            raise LedgerError("amount must be a positive integer of cents larger than the fee")
        try:
            rate_d, mid_d = Decimal(str(rate)), Decimal(str(mid_rate))
        except InvalidOperation:
            raise LedgerError("rate and mid_rate must be numbers") from None
        if rate_d <= 0 or mid_d <= 0:
            raise LedgerError("rates must be positive")
        if not provider or not provider.strip():
            raise LedgerError("provider is required")
        if not idempotency_key:
            raise LedgerError("idempotency key is required")

        req_hash = _hash_request({"kind": "remittance", "source": source_id, "dest": recipient_id,
                                  "amount": amount, "fee": fee, "rate": str(rate_d),
                                  "mid": str(mid_d), "provider": provider,
                                  "description": description})
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                existing = self.conn.execute(
                    "SELECT * FROM transactions WHERE idempotency_key = ?", (idempotency_key,)
                ).fetchone()
                if existing is not None:
                    self.conn.execute("COMMIT")
                    if existing["request_hash"] != req_hash:
                        raise IdempotencyConflict("idempotency key reused with a different request")
                    return {**self._remittance_dict(existing["id"]), "replayed": True}
                tx_id = self._remit_locked(source_id, recipient_id, amount, fee, rate_d, mid_d,
                                           provider.strip(), idempotency_key, req_hash,
                                           description, created_at)
                self.conn.execute("COMMIT")
            except IdempotencyConflict:
                raise
            except Exception:
                if self.conn.in_transaction:
                    self.conn.execute("ROLLBACK")
                raise
            return {**self._remittance_dict(tx_id), "replayed": False}

    def _remit_locked(self, source_id, recipient_id, amount, fee, rate, mid, provider,
                      idem_key, req_hash, description, created_at):
        now = self.clock() if created_at is None else created_at
        src, dest = self._account_row(source_id), self._account_row(recipient_id)
        send_ccy, recv_ccy = src["currency"], dest["currency"]
        if send_ccy == recv_ccy:
            raise LedgerError("a remittance converts currency; use /transfers for same-currency payments")

        balance = self.balance(source_id)
        if not src["allow_negative"] and balance < amount:
            raise InsufficientFunds(f"balance {balance} < amount {amount}")

        net = amount - fee                                           # cents
        delivered = int((Decimal(net) * rate).quantize(Decimal(1), ROUND_HALF_EVEN))  # paise
        at_mid = int((Decimal(delivered) / mid).quantize(Decimal(1), ROUND_HALF_EVEN))  # cents
        markup = net - at_mid  # negative if the provider beat mid (a promo rate)

        risk = assess(self.conn, src, amount, balance, now, self.risk)
        tx_id = _new_id("tx")
        self.conn.execute(
            """INSERT INTO transactions (id, idempotency_key, request_hash, kind, status,
                   amount, currency, source_id, dest_id, description, risk_score,
                   risk_reasons, created_at)
               VALUES (?, ?, ?, 'remittance', ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (tx_id, idem_key, req_hash, risk.decision, amount, send_ccy, source_id,
             recipient_id, description, risk.score, json.dumps(risk.reasons), now),
        )
        self.conn.execute(
            """INSERT INTO remittances (transaction_id, provider, send_currency, receive_currency,
                   amount, fee, markup_cost, delivered, rate, mid_rate)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (tx_id, provider, send_ccy, recv_ccy, amount, fee, markup, delivered,
             str(rate), str(mid)),
        )
        if risk.decision != "declined":
            legs = [
                (source_id, -amount, send_ccy),
                (self._system("fees", send_ccy), fee, send_ccy),
                (self._system("fxmarkup", send_ccy), markup, send_ccy),
                (self._system("fx", send_ccy), at_mid, send_ccy),
                (self._system("fx", recv_ccy), -delivered, recv_ccy),
                (recipient_id, delivered, recv_ccy),
            ]
            self.conn.executemany(
                "INSERT INTO entries (transaction_id, account_id, amount, currency, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                [(tx_id, acc, amt, ccy, now) for acc, amt, ccy in legs if amt != 0],
            )
        return tx_id

    def _remittance_dict(self, tx_id: str) -> dict:
        row = self.conn.execute(
            """SELECT t.id, t.status, t.description, t.created_at, t.risk_score, t.risk_reasons,
                      t.source_id, t.dest_id, r.*
               FROM transactions t JOIN remittances r ON r.transaction_id = t.id
               WHERE t.id = ?""", (tx_id,)).fetchone()
        if row is None:
            raise NotFound(f"remittance {tx_id} not found")
        d = dict(row)
        d.pop("transaction_id")
        d["risk_reasons"] = json.loads(d["risk_reasons"])
        d["total_cost"] = d["fee"] + d["markup_cost"]
        return d

    @_locked
    def remittances(self, limit: int = 200) -> list[dict]:
        ids = [r[0] for r in self.conn.execute(
            "SELECT id FROM transactions WHERE kind = 'remittance' ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (limit,))]
        return [self._remittance_dict(i) for i in ids]

    @_locked
    def remittance_totals(self) -> dict:
        """What has gone where, straight from the ledger balances: the fee and
        markup accounts hold every cent ever lost to each kind of cost."""
        by_provider = [dict(r) for r in self.conn.execute(
            """SELECT r.provider, r.send_currency, COUNT(*) AS transfers,
                      SUM(r.amount) AS sent, SUM(r.fee) AS fees,
                      SUM(r.markup_cost) AS markup, SUM(r.delivered) AS delivered
               FROM remittances r JOIN transactions t ON t.id = r.transaction_id
               WHERE t.status != 'declined'
               GROUP BY r.provider, r.send_currency ORDER BY sent DESC""")]
        accounts = {r["id"]: r["balance"] for r in self.conn.execute(
            """SELECT a.id, COALESCE(SUM(e.amount), 0) AS balance FROM accounts a
               LEFT JOIN entries e ON e.account_id = a.id
               WHERE a.id LIKE 'sys_fees_%' OR a.id LIKE 'sys_fxmarkup_%' GROUP BY a.id""")}
        return {"by_provider": by_provider, "system_balances": accounts}

    # ------------------------------------------------------------------ audit
    @_locked
    def verify(self) -> dict:
        """Check the double-entry invariant: within every transaction, the
        entries in each currency net to zero."""
        unbalanced = self.conn.execute(
            "SELECT DISTINCT transaction_id FROM (SELECT transaction_id, currency, SUM(amount) s "
            "FROM entries GROUP BY transaction_id, currency HAVING s != 0)"
        ).fetchall()
        totals = self.conn.execute(
            "SELECT currency, SUM(amount) s FROM entries GROUP BY currency"
        ).fetchall()
        negative = self.conn.execute(
            """SELECT a.id FROM accounts a JOIN entries e ON e.account_id = a.id
               WHERE a.allow_negative = 0 GROUP BY a.id HAVING SUM(e.amount) < 0"""
        ).fetchall()
        ok = not unbalanced and all(t["s"] == 0 for t in totals) and not negative
        return {
            "ok": ok,
            "unbalanced_transactions": [r["transaction_id"] for r in unbalanced],
            "totals_by_currency": {t["currency"]: t["s"] for t in totals},
            "negative_customer_accounts": [r["id"] for r in negative],
        }
