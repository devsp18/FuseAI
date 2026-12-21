# Synthetic data

**Everything in this dataset is invented.** It is produced by `fuse/datagen/generator.py` from the specification in `fuse/datagen/spec.py`. No record, name, amount or pattern was taken from a real company, employer, vendor or person.

## Reproducibility

- Default seed: `20240101` (`DEFAULT_SEED` in `spec.py`). All randomness flows from a single `numpy.random.default_rng(seed)`.
- The same seed reproduces identical tables; `tests/test_datagen.py` hashes every table from two runs and compares them.
- `fuse build --seed N` generates a different but equally valid dataset. `--scale` shrinks transaction counts (not dollar amounts) for fast tests.

## What is generated (default seed)

| Table | Rows | Contents |
|---|---|---|
| `departments` | 4 | Engineering, Sales, Marketing, Operations |
| `categories` | 14 | Generic cost categories (Payroll, Cloud Infrastructure, Paid Media, Facilities, ...) |
| `budget` | 480 | One planned amount per department x category x month, Jan 2024 to Dec 2025 |
| `transactions` | 62,824 | Individual spend records: date, department, category, payee, description, amount |
| `ledger_entries` | 62,761 | General-ledger postings of those transactions, with injected discrepancies |
| `label_anomalies` | 126 | Ground truth: which transactions were made into outliers |
| `label_reconciliation` | 1,256 | Ground truth: which references were given which discrepancy |

Transactions by department: Engineering 19,875, Sales 17,676, Marketing 12,835, Operations 12,438. Amounts range from $5.13 to $77,203.60; total spend is $69.5M over two years against a $66.6M plan.

## How each piece is generated

### Departments, categories and payees

Each department has five categories with a monthly first-year plan, an expected monthly transaction count, a transaction-size spread and a vendor pool (`spec.py`). Payees are numbered placeholders so nothing can be mistaken for a real business: `Cloud Vendor 03`, `Travel Vendor 12`, and for payroll and commissions employee ids such as `EMP-ENG-0042`.

### Budget

`plan = monthly_budget x seasonality[month] x 1.10^(year - 2024)`, rounded to the nearest $100.

- **Seasonality** is a 12-month multiplier per category: commissions spike at quarter ends, events peak in March and September to October, paid media ramps up through Q4, travel dips in July, August and December, insurance renews in January, hardware refreshes in January and July.
- **Growth.** The second-year plan is 10% above the first.

### Actuals

For every department x category x month:

```
target_actual = plan x (1 + department_bias + Normal(0, category_noise)) x shock
```

- `department_bias` gives each department a persistent tendency (Marketing +3%, Engineering +2%, Operations 0%, Sales -1%).
- `category_noise` is the month-to-month standard deviation around plan: 1.5% for payroll, 4 to 12% elsewhere.
- **Shocks** are four documented scenario events, so the variance analysis has real stories to find:

| Department | Category | Months | Multiplier | Story |
|---|---|---|---|---|
| Marketing | Paid Media | Oct to Dec 2025 | 1.35 | Q4 campaign overspend against a flat plan |
| Engineering | Cloud Infrastructure | Apr to Dec 2025 | 1.22 | Cloud usage running ahead of plan |
| Sales | Travel & Entertainment | Apr to Jun 2025 | 0.68 | Q2 travel freeze |
| Operations | Facilities | Jul 2025 | 1.65 | One-off office relocation |

### Transactions

- **Count.** Payroll posts one entry per employee on the 15th and on the last day of the month. Other categories draw a Poisson count around their monthly mean, nudged by seasonality.
- **Amounts.** Each transaction gets a lognormal weight (sigma 0.22 for payroll up to 0.60 for travel and office supplies). The cell's target actual is split in proportion to those weights and rounded to cents. This gives the right-skewed size distribution real spend has: many small items, a few large ones.
- **Vendors.** Drawn with Zipf-like weights (1/rank^1.1), so a few vendors take most of the spend, as in real accounts payable.
- **Dates.** Uniform within the month (payroll on fixed dates).

### Injected anomalies

0.2% of transactions (126) are multiplied by a random factor between 6x and 20x after generation. This mimics keying errors, duplicated bonuses or mis-coded invoices. The affected ids go to `label_anomalies`, which only the tests read.

### General ledger and reconciliation breaks

Every transaction is posted to the ledger 0 to 3 days after its date. Then disjoint sets of transactions are altered, at these rates:

| Discrepancy | Rate | Count | How |
|---|---|---|---|
| `missing_in_ledger` | 0.6% | 377 | posting removed |
| `amount_mismatch` | 0.6% | 377 | posted amount off by 1% to 15% |
| `duplicate_in_ledger` | 0.3% | 188 | posted twice |
| `timing_difference` | 0.3% | 188 | posted 8 to 20 days late (can cross month end) |
| `unmatched_ledger_entry` | 0.2% | 126 | ledger entries (`JE-xxxxxx`) with no source transaction |

The references and types go to `label_reconciliation`.

## What "realistic" means here, and what it does not

Realistic here means the data has the statistical shape finance data usually has: skewed transaction sizes, concentrated vendors, payroll cadence, seasonality, plan growth, persistent departmental drift, occasional one-off events, keying errors and posting breaks. It is not realistic in that:

- Every pattern was put there on purpose and is documented above, so the analysis is finding known signal.
- There are no accruals, reversals, credit notes, currencies, tax, intercompany flows or headcount changes.
- Categories are independent; nothing models how, say, hiring drives payroll, software and hardware together.
