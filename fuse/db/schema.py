"""Relational schema (SQLAlchemy Core). Portable between SQLite and PostgreSQL.

Periods are stored as 'YYYY-MM' strings so that every analytical query can
group and range-filter months without dialect-specific date functions.
"""

from __future__ import annotations

from sqlalchemy import (
    Column,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
)

metadata = MetaData()

departments = Table(
    "departments",
    metadata,
    Column("department_id", Integer, primary_key=True),
    Column("name", String(64), nullable=False, unique=True),
    Column("code", String(8), nullable=False, unique=True),
)

categories = Table(
    "categories",
    metadata,
    Column("category_id", Integer, primary_key=True),
    Column("name", String(64), nullable=False, unique=True),
)

budget = Table(
    "budget",
    metadata,
    Column("department_id", Integer, ForeignKey("departments.department_id"), primary_key=True),
    Column("category_id", Integer, ForeignKey("categories.category_id"), primary_key=True),
    Column("period", String(7), primary_key=True),
    Column("amount", Float, nullable=False),
)

transactions = Table(
    "transactions",
    metadata,
    Column("txn_id", Integer, primary_key=True),
    Column("reference_id", String(16), nullable=False, unique=True),
    Column("txn_date", Date, nullable=False),
    Column("period", String(7), nullable=False),
    Column("department_id", Integer, ForeignKey("departments.department_id"), nullable=False),
    Column("category_id", Integer, ForeignKey("categories.category_id"), nullable=False),
    Column("vendor", String(64), nullable=False),
    Column("description", String(128), nullable=False),
    Column("amount", Float, nullable=False),
    Index("ix_txn_dept_period", "department_id", "period"),
    Index("ix_txn_cat_period", "category_id", "period"),
)

ledger_entries = Table(
    "ledger_entries",
    metadata,
    Column("entry_id", Integer, primary_key=True),
    Column("reference_id", String(16), nullable=False, index=True),
    Column("posting_date", Date, nullable=False),
    Column("period", String(7), nullable=False),
    Column("department_id", Integer, ForeignKey("departments.department_id"), nullable=False),
    Column("category_id", Integer, ForeignKey("categories.category_id"), nullable=False),
    Column("amount", Float, nullable=False),
)

# Ground-truth labels written by the generator. Only the evaluation tests read
# these; the detectors never do (tests/test_anomaly.py asserts that).
label_anomalies = Table(
    "label_anomalies",
    metadata,
    Column("txn_id", Integer, primary_key=True),
    Column("multiplier", Float, nullable=False),
)

label_reconciliation = Table(
    "label_reconciliation",
    metadata,
    Column("reference_id", String(16), primary_key=True),
    Column("discrepancy_type", String(32), nullable=False),
)

# Outputs of the analysis stage.
anomaly_flags = Table(
    "anomaly_flags",
    metadata,
    Column("txn_id", Integer, ForeignKey("transactions.txn_id"), primary_key=True),
    Column("robust_z", Float, nullable=False),
    Column("group_median", Float, nullable=False),
    Column("ratio_to_median", Float, nullable=False),
)

reconciliation_results = Table(
    "reconciliation_results",
    metadata,
    Column("reference_id", String(16), primary_key=True),
    Column("status", String(32), nullable=False),
    Column("txn_amount", Float),
    Column("ledger_amount", Float),
    Column("amount_diff", Float),
    Column("exposure", Float, nullable=False),
    Column("lag_days", Integer),
    Column("department_id", Integer),
    Column("category_id", Integer),
    Column("period", String(7)),
)

schema_version = Table(
    "schema_version",
    metadata,
    Column("version", Integer, primary_key=True),
    Column("description", String(128), nullable=False),
)

V_TRANSACTIONS_SQL = """
CREATE VIEW v_transactions AS
SELECT t.txn_id, t.reference_id, t.txn_date, t.period,
       d.name AS department, c.name AS category,
       t.vendor, t.description, t.amount
FROM transactions t
JOIN departments d ON d.department_id = t.department_id
JOIN categories c ON c.category_id = t.category_id
"""

V_BUDGET_SQL = """
CREATE VIEW v_budget AS
SELECT d.name AS department, c.name AS category, b.period, b.amount
FROM budget b
JOIN departments d ON d.department_id = b.department_id
JOIN categories c ON c.category_id = b.category_id
"""
