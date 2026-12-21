"""Static specification of the synthetic company used by the generator.

Every number here is invented. The department and category names are generic
cost-centre labels, and vendors are generated as numbered placeholders
("Cloud Vendor 03"), so nothing in the dataset refers to a real organisation.
See DATA.md for the reasoning behind each choice.
"""

from __future__ import annotations

from dataclasses import dataclass, field

FLAT = (1.0,) * 12


@dataclass(frozen=True)
class CategorySpec:
    name: str
    vendor_label: str
    monthly_budget: float  # plan for a typical month in the first year, USD
    monthly_txn_count: float  # mean transactions per month (Poisson)
    amount_sigma: float  # lognormal sigma of individual transaction sizes
    n_vendors: int
    seasonality: tuple[float, ...] = FLAT  # Jan..Dec multipliers applied to plan and actuals
    noise: float = 0.05  # std-dev of month-level actual vs plan noise
    payroll: bool = False  # posted on the 15th and last day, payees are employee ids


@dataclass(frozen=True)
class DepartmentSpec:
    name: str
    code: str
    bias: float  # systematic actual-vs-plan drift for the department
    categories: tuple[CategorySpec, ...] = field(default_factory=tuple)


# Month multipliers, January first.
Q_END_SPIKE = (0.8, 0.8, 1.6, 0.8, 0.8, 1.6, 0.8, 0.8, 1.6, 0.8, 0.8, 1.6)
EVENT_SEASON = (0.4, 0.9, 1.6, 1.0, 1.1, 0.7, 0.5, 0.6, 1.7, 1.6, 1.0, 0.4)
TRAVEL_SEASON = (0.9, 1.0, 1.1, 1.1, 1.1, 1.0, 0.8, 0.8, 1.1, 1.1, 1.1, 0.6)
MEDIA_SEASON = (0.8, 0.85, 0.95, 0.95, 1.0, 0.95, 0.9, 0.95, 1.05, 1.15, 1.3, 1.25)
INSURANCE_SEASON = (3.4, 0.8, 0.8, 0.8, 0.8, 0.8, 0.8, 0.8, 0.8, 0.8, 0.8, 0.8)
HARDWARE_SEASON = (1.4, 0.8, 0.9, 1.0, 0.9, 0.9, 1.3, 0.9, 1.0, 0.9, 0.9, 1.1)

DEPARTMENTS: tuple[DepartmentSpec, ...] = (
    DepartmentSpec(
        name="Engineering",
        code="ENG",
        bias=0.02,
        categories=(
            CategorySpec("Payroll", "Employee", 620_000, 300, 0.22, 150, payroll=True, noise=0.015),
            CategorySpec("Cloud Infrastructure", "Cloud Vendor", 140_000, 330, 0.55, 6),
            CategorySpec("Software Licenses", "Software Vendor", 45_000, 90, 0.50, 18),
            CategorySpec("Contractors", "Contractor", 90_000, 60, 0.40, 14, noise=0.08),
            CategorySpec(
                "Hardware", "Hardware Vendor", 30_000, 45, 0.55, 5, HARDWARE_SEASON, noise=0.10
            ),
        ),
    ),
    DepartmentSpec(
        name="Sales",
        code="SAL",
        bias=-0.01,
        categories=(
            CategorySpec("Payroll", "Employee", 410_000, 200, 0.22, 100, payroll=True, noise=0.015),
            CategorySpec(
                "Travel & Entertainment", "Travel Vendor", 60_000, 380, 0.60, 25, TRAVEL_SEASON
            ),
            CategorySpec("Commissions", "Employee", 120_000, 90, 0.40, 60, Q_END_SPIKE, noise=0.07),
            CategorySpec("Software Licenses", "Software Vendor", 25_000, 45, 0.50, 10),
            CategorySpec("Events", "Event Vendor", 35_000, 25, 0.45, 8, EVENT_SEASON, noise=0.12),
        ),
    ),
    DepartmentSpec(
        name="Marketing",
        code="MKT",
        bias=0.03,
        categories=(
            CategorySpec("Payroll", "Employee", 210_000, 100, 0.22, 50, payroll=True, noise=0.015),
            CategorySpec("Paid Media", "Media Vendor", 180_000, 340, 0.55, 12, MEDIA_SEASON),
            CategorySpec("Events", "Event Vendor", 70_000, 40, 0.45, 10, EVENT_SEASON, noise=0.12),
            CategorySpec("Agencies", "Agency", 55_000, 25, 0.35, 6, noise=0.08),
            CategorySpec("Software Licenses", "Software Vendor", 20_000, 40, 0.50, 10),
        ),
    ),
    DepartmentSpec(
        name="Operations",
        code="OPS",
        bias=0.0,
        categories=(
            CategorySpec("Payroll", "Employee", 260_000, 130, 0.22, 65, payroll=True, noise=0.015),
            CategorySpec("Facilities", "Facilities Vendor", 150_000, 60, 0.45, 8, noise=0.04),
            CategorySpec("Professional Services", "Services Firm", 65_000, 30, 0.40, 9, noise=0.09),
            CategorySpec("Insurance", "Insurer", 40_000, 6, 0.30, 3, INSURANCE_SEASON, 0.03),
            CategorySpec("Office Supplies", "Supplies Vendor", 12_000, 290, 0.60, 15, noise=0.08),
        ),
    ),
)


@dataclass(frozen=True)
class Shock:
    """A deliberate, documented deviation from plan so the analysis has real drivers to find."""

    department: str
    category: str
    periods: tuple[str, ...]
    multiplier: float
    note: str


SHOCKS: tuple[Shock, ...] = (
    Shock(
        "Marketing",
        "Paid Media",
        ("2025-10", "2025-11", "2025-12"),
        1.35,
        "Q4 2025 campaign overspend against a flat plan",
    ),
    Shock(
        "Engineering",
        "Cloud Infrastructure",
        tuple(f"2025-{m:02d}" for m in range(4, 13)),
        1.22,
        "Cloud usage running ahead of plan from April 2025",
    ),
    Shock(
        "Sales",
        "Travel & Entertainment",
        ("2025-04", "2025-05", "2025-06"),
        0.68,
        "Q2 2025 travel freeze, spend well under plan",
    ),
    Shock(
        "Operations",
        "Facilities",
        ("2025-07",),
        1.65,
        "One-off office relocation cost in July 2025",
    ),
)

START_YEAR = 2024
N_MONTHS = 24
YEAR2_PLAN_GROWTH = 1.10  # second-year budget is 10% above the first year
DEFAULT_SEED = 20240101
ANOMALY_RATE = 0.002  # share of transactions turned into large outliers
ANOMALY_MULTIPLIER = (6.0, 20.0)

# Reconciliation discrepancy rates, as a share of transactions.
RECON_RATES = {
    "missing_in_ledger": 0.006,
    "amount_mismatch": 0.006,
    "duplicate_in_ledger": 0.003,
    "timing_difference": 0.003,
    "unmatched_ledger_entry": 0.002,
}
POSTING_LAG_DAYS = (0, 3)  # normal ledger posting lag, inclusive
TIMING_LAG_DAYS = (8, 20)  # lag used for injected timing differences
