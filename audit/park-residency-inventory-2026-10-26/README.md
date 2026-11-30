# Park Residency — PDF inventory vs Odoo reconciliation (2026-10-26)

Compares the PDF inventory file `PR Inventory - Original Do NOT Use (3).pdf` (footer date 10/26/2026)
against the Park Residency units held in Odoo 19, database **`sgc_mt_parkgroup`**.

## Which artefact answers which question

| Artefact | Answers |
|---|---|
| `deliverables/01_raw_pdf_inventory.csv` | What exactly does the PDF say, row by row? (98 units, Amount, sq ft, status, sold price, notes) |
| `deliverables/02_odoo_inventory.csv` | What does Odoo hold for the same 98 units? (price, sale price, state, contract linkage) |
| `deliverables/03_comparison.csv` | Which units disagree, and how? One row per unit with flags, price/sold-price/area deltas |
| `deliverables/04_summary.md` | The written verdict with every conflicting unit in tables |
| `deliverables/05_dashboard.html` | Visual summary — KPI tiles, diverging price-difference chart, sold-per-floor chart, full flag table |
| `deliverables/summary_stats.json` | Machine-readable headline counts |

## Headline

Both sides cover the **same 98 units**, so every difference is a data conflict rather than a scope gap.

- **6 units disagree on sold status** — 401, 501, 506, 509, 510, 518.
- **13 units differ on list price**, 12 of them material (> AED 1); gross AED 1,224,467.
- **8 units differ on sold price** on units the PDF marks SOLD.
- **6 units are flagged sold in Odoo with no sale contract** — 311, 317, 318, 416, 502, 505.
- **1 area difference** — unit 102 (0.11 sq ft); Odoo stores 786.41 where its sibling units hold 786.30.
- Unit type matches on every unit.

## Caveats on the source PDF

- The PDF's footer total **AED 24,592,205.18** is the sum of its *Sold Price* column, **not** the sum of its
  *Amount* column (AED 79,830,278.33).
- That footer total sweeps in unit 510, which the PDF lists as *Available* but still prices at 572,704.06.
- The PDF marks 46 units SOLD but leaves the *Sold Price* cell blank on 8 of them:
  209, 211, 213, 217, 218, 309, 506, 519.
- The file is stamped *DISCLAIMER: UNIT AVAILABILITY VARIES ON TIME OF BOOKING* and its name carries
  "Original Do NOT Use".

## Reproducing

```bash
# 1. pull the Odoo side (read-only)
ssh vps-root "docker exec -i sgc_rent_mt_db psql -U odoo_mt -d sgc_mt_parkgroup -tA -F'|' -c \"<SQL>\""
#    the three .psv transcripts under evidence/ are the raw output of exactly those queries

# 2. rebuild every CSV and the summary
python scripts/compare_inventory.py

# 3. rebuild the dashboard from those CSVs
python scripts/make_dashboard.py
```

## Evidence

| File | Content |
|---|---|
| `evidence/odoo_units_raw.psv` | `property_details` for `project_id = 139` (Park Residency) |
| `evidence/odoo_contracts.psv` | `sale_contract` rows joined to those units |
| `evidence/odoo_eoi_fields.psv` | EOI / booking / payment-monitor fields per contract |
| `evidence/no_contract_check.psv` | confirmation that 311, 317, 318, 416, 502, 505 have zero contracts |
