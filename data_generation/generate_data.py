"""
FUSE data generation.

Produces a SQLite database of SYNTHETIC/SIMULATED financial transactions.
No real company, vendor, or employee data is used anywhere in this file.

Design:
  - 4 departments x several categories each x 12 months get a planned
    budget figure (`budget` table), set once per department/category/month
    with mild seasonality so some months are naturally tighter than others.
  - Each department/category/month is then populated with many individual
    transaction rows (`transactions` table) whose amounts are drawn so that
    their sum lands close to -- but not exactly on -- the budget figure,
    producing realistic favorable/unfavorable variance.
  - A small, fixed number of department/months are deliberately pushed far
    out of their normal range (`anomalous_cells`, applied at generation time)
    so the downstream anomaly detector has real signal to find. This is the
    ONLY place synthetic anomalies are injected; nothing is written to make
    the detector's job easier later.
  - Everything is generated with a fixed RNG seed so the dataset -- and
    every downstream number computed from it -- is reproducible.
"""

import random
import sqlite3
from pathlib import Path

SEED = 42
DB_PATH = Path(__file__).resolve().parent.parent / "data" / "fuse.db"

MONTHS = list(range(1, 13))  # Jan..Dec of a single synthetic fiscal year

DEPARTMENTS = {
    "Sales": ["Travel & Entertainment", "Sales Commissions", "Software Licenses", "Client Events"],
    "Operations": ["Facilities", "Supplies & Equipment", "Logistics & Shipping", "Maintenance Contracts"],
    "Technology": ["Cloud Infrastructure", "Software Licenses", "Hardware", "Contractor Services"],
    "Marketing": ["Digital Advertising", "Events & Sponsorships", "Content Production", "Marketing Tools"],
}

# Base monthly budget (USD) per department/category before seasonality.
# Chosen to give departments distinct scale (Technology/Sales largest, matching
# a mid-size SaaS-like org), not derived from any real company's figures.
BASE_BUDGET = {
    "Sales": {"Travel & Entertainment": 42000, "Sales Commissions": 95000,
              "Software Licenses": 18000, "Client Events": 22000},
    "Operations": {"Facilities": 65000, "Supplies & Equipment": 21000,
                   "Logistics & Shipping": 38000, "Maintenance Contracts": 27000},
    "Technology": {"Cloud Infrastructure": 110000, "Software Licenses": 48000,
                   "Hardware": 32000, "Contractor Services": 70000},
    "Marketing": {"Digital Advertising": 88000, "Events & Sponsorships": 34000,
                  "Content Production": 26000, "Marketing Tools": 15000},
}

# Mild seasonal multipliers applied to every category's budget that month.
# e.g. Q4 (Oct-Dec) push in Marketing/Sales for a year-end campaign, a January
# dip org-wide after year-end spend, a July slowdown.
SEASONALITY = {
    1: 0.90, 2: 0.95, 3: 1.00, 4: 1.00, 5: 1.02, 6: 1.00,
    7: 0.92, 8: 0.95, 9: 1.03, 10: 1.08, 11: 1.10, 12: 1.12,
}

# (department, month) cells deliberately forced into anomalous variance so
# the z-score/IQR detector downstream has genuine signal, not noise it has
# to invent. Value is the target variance fraction applied on top of normal
# random variance (positive = overspend, negative = underspend).
INJECTED_ANOMALIES = {
    ("Technology", 7): 0.46,     # a one-off cloud cost spike in July
    ("Marketing", 11): 0.38,    # an unplanned Q4 ad-spend surge
    ("Operations", 3): -0.33,   # a vendor contract renegotiation underspend
    ("Sales", 9): 0.41,         # a one-time commission true-up
}

VENDORS_BY_CATEGORY = {
    "Travel & Entertainment": ["Delta Air Lines", "Marriott", "Uber for Business", "Concur Expense"],
    "Sales Commissions": ["Payroll Processing Co", "Commission Clearing LLC"],
    "Software Licenses": ["Salesforce", "Microsoft 365", "Atlassian", "DocuSign", "Zoom"],
    "Client Events": ["Eventbrite", "Local Catering Co", "Venue Partners LLC"],
    "Facilities": ["Metro Property Mgmt", "CleanCo Janitorial", "Pacific Utilities"],
    "Supplies & Equipment": ["Office Depot", "Staples Business", "Grainger"],
    "Logistics & Shipping": ["FedEx Freight", "UPS Supply Chain", "DHL Express"],
    "Maintenance Contracts": ["Johnson Controls", "ABM Facility Services"],
    "Cloud Infrastructure": ["AWS", "Google Cloud", "Microsoft Azure", "Cloudflare"],
    "Hardware": ["Dell Technologies", "CDW", "Apple Business"],
    "Contractor Services": ["Toptal", "Upwork Enterprise", "Robert Half Technology"],
    "Digital Advertising": ["Google Ads", "Meta Ads", "LinkedIn Marketing", "The Trade Desk"],
    "Events & Sponsorships": ["Eventbrite", "Industry Conf Group", "Venue Partners LLC"],
    "Content Production": ["Freelance Creative Collective", "Shutterstock", "Adobe Creative Cloud"],
    "Marketing Tools": ["HubSpot", "Semrush", "Canva for Teams"],
}

DESCRIPTION_TEMPLATES = [
    "{vendor} - monthly invoice",
    "{vendor} - service charge",
    "{vendor} - subscription renewal",
    "{vendor} - purchase order settlement",
    "{vendor} - usage-based billing",
    "{vendor} - contract payment",
]


def build_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        DROP TABLE IF EXISTS transactions;
        DROP TABLE IF EXISTS budget;

        CREATE TABLE budget (
            department TEXT NOT NULL,
            category   TEXT NOT NULL,
            month      INTEGER NOT NULL,
            budget_amount REAL NOT NULL,
            PRIMARY KEY (department, category, month)
        );

        CREATE TABLE transactions (
            transaction_id INTEGER PRIMARY KEY AUTOINCREMENT,
            department TEXT NOT NULL,
            category   TEXT NOT NULL,
            month      INTEGER NOT NULL,
            txn_day    INTEGER NOT NULL,
            vendor     TEXT NOT NULL,
            description TEXT NOT NULL,
            amount     REAL NOT NULL
        );

        CREATE INDEX idx_txn_dept_month ON transactions(department, month);
        CREATE INDEX idx_txn_dept_cat_month ON transactions(department, category, month);
        """
    )


def generate_budget_rows(rng: random.Random):
    rows = []
    for dept, cats in DEPARTMENTS.items():
        for cat in cats:
            base = BASE_BUDGET[dept][cat]
            for month in MONTHS:
                amt = round(base * SEASONALITY[month], 2)
                rows.append((dept, cat, month, amt))
    return rows


def generate_transactions(rng: random.Random, budget_rows):
    """
    For each (department, category, month) cell, decide a target *actual*
    total (budget +/- variance, with injected anomalies on specific cells),
    then split that total into a random number of individual transaction
    rows so the dataset has genuine transaction-level granularity that
    rolls up exactly to the department/category/month aggregate.
    """
    rows = []
    for dept, cat, month, budget_amount in budget_rows:
        # Normal variance: small random favorable/unfavorable noise.
        normal_variance = rng.gauss(0, 0.07)
        injected = INJECTED_ANOMALIES.get((dept, month), 0.0)
        # Injected anomaly only applies to one category per flagged dept/month
        # (the first category alphabetically) so it reads as a real cost
        # driver rather than every category moving in lockstep.
        if injected and cat == sorted(DEPARTMENTS[dept])[0]:
            variance = injected + normal_variance * 0.3
        else:
            variance = normal_variance

        target_actual = max(0.0, budget_amount * (1 + variance))

        # Split into N transactions this month for this cell. Range chosen so
        # 4 departments x 4 categories x 12 months (192 cells) comfortably
        # clears 50,000 total transaction rows.
        n_txns = rng.randint(240, 320)
        vendors = VENDORS_BY_CATEGORY[cat]

        # Dirichlet-like split: random positive weights summing to 1.
        weights = [rng.random() ** 1.5 + 0.05 for _ in range(n_txns)]
        total_w = sum(weights)
        remaining = target_actual
        for i in range(n_txns):
            vendor = rng.choice(vendors)
            template = rng.choice(DESCRIPTION_TEMPLATES)
            description = template.format(vendor=vendor)
            txn_day = rng.randint(1, 28)
            if i == n_txns - 1:
                amount = round(remaining, 2)
            else:
                amount = round(target_actual * (weights[i] / total_w), 2)
                remaining -= amount
            amount = max(0.0, amount)
            rows.append((dept, cat, month, txn_day, vendor, description, amount))
    return rows


def main():
    rng = random.Random(SEED)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()

    conn = sqlite3.connect(DB_PATH)
    build_schema(conn)

    budget_rows = generate_budget_rows(rng)
    conn.executemany(
        "INSERT INTO budget (department, category, month, budget_amount) VALUES (?, ?, ?, ?)",
        budget_rows,
    )

    txn_rows = generate_transactions(rng, budget_rows)
    conn.executemany(
        """INSERT INTO transactions
           (department, category, month, txn_day, vendor, description, amount)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        txn_rows,
    )
    conn.commit()

    n_txns = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    n_budget_rows = conn.execute("SELECT COUNT(*) FROM budget").fetchone()[0]
    total_actual = conn.execute("SELECT SUM(amount) FROM transactions").fetchone()[0]
    total_budget = conn.execute("SELECT SUM(budget_amount) FROM budget").fetchone()[0]
    conn.close()

    print(f"Wrote {DB_PATH}")
    print(f"  transactions: {n_txns:,} rows")
    print(f"  budget cells: {n_budget_rows} rows ({len(DEPARTMENTS)} departments)")
    print(f"  total budget: ${total_budget:,.2f}")
    print(f"  total actual: ${total_actual:,.2f}")


if __name__ == "__main__":
    main()
