"""Core ledger logic: accounts, double-entry postings, idempotency, balances."""
from __future__ import annotations

import functools
import hashlib
import json
import sqlite3
import threading
import time
import uuid
from typing import Callable

from .fraud import RiskConfig, assess

WORLD_ACCOUNT_PREFIX = "sys_world_"   # the outside world: source of deposits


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
            for table in ("entries", "transactions", "accounts"):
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

    # ------------------------------------------------------------------ audit
    @_locked
    def verify(self) -> dict:
        """Check the core double-entry invariant: every transaction nets to zero."""
        unbalanced = self.conn.execute(
            "SELECT transaction_id, SUM(amount) s FROM entries "
            "GROUP BY transaction_id HAVING s != 0"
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
