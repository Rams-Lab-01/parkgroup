# Park Residency — PDF inventory vs Odoo 19 (`sgc_mt_parkgroup`)

Source PDF: `PR Inventory - Original Do NOT Use (3).pdf` (footer date 10/26/2026), 98 unit rows, sum of the *Amount* column **AED 79,830,278.33**.

Odoo: `property.details` where `project_id = 139` (Park Residency) — **98 units**, list-price total **AED 80,946,113.72**.

The PDF's own footer total, **AED 24,592,205.18**, is the sum of its *Sold Price* column (39 rows), not the sum of *Amount* (AED 79,830,278.33). It also sweeps in unit 510, which the PDF lists as *Available* but still prices at 572,704.06, so the PDF total counts an unsold unit as sold value.

## Verdict

- **6 status mismatches** — the two sides disagree on sold vs available.
- **13 list-price differences**, of which 12 are material (> AED 1).
- **8 sold-price differences** on units the PDF marks SOLD.
- **1 area difference** (tolerance 0.01 sq ft).
- **6 units flagged sold in Odoo carry no sale contract** (311, 317, 318, 416, 502, 505). Units 502 and 505 even carry the PDF's sold price in `sale_price`, so the PDF figures reached Odoo without a contract ever being raised.
- **0 units in the PDF are missing from Odoo; 0 Odoo units are missing from the PDF** (PDF covers 98/98 of the Odoo inventory).

## Detail — status mismatches

| Unit | PDF | Odoo | PDF sold price | Odoo sale price | Contract | Payment |
|---|---|---|---|---|---|---|
| 401 | Available | sold | — | 980974.48 | SC/2026/00438 | overdue |
| 501 | Available | sold | — | 910000.00 | SC/2026/00450 | on_track |
| 506 | SOLD | available | — | 930000.00 | — | — |
| 509 | Available | sold | — | 584014.77 | SC/2026/00453 | on_track |
| 510 | Available | sold | 572704.06 | 572704.06 | SC/2026/00454 | overdue |
| 518 | Available | sold | — | 573500.59 | SC/2026/00460 | on_track |

## Detail — list price (PDF Amount vs Odoo price)

| Unit | PDF Amount | Odoo price | Diff | Sold price PDF | Sold price Odoo | Sold diff |
|---|---|---|---|---|---|---|
| 106 | 1011462.16 | 1011462.20 | -0.04 | — | 1011462.20 | — |
| 213 | 569991.56 | 524382.24 | 45609.32 | — | 524382.24 | — |
| 310 | 567950.73 | 562271.23 | 5679.50 | 567950.73 | 562271.23 | 5679.50 |
| 315 | 1100000.00 | 1290508.73 | -190508.73 | — | 1290508.73 | — |
| 316 | 572704.06 | 578165.67 | -5461.61 | 572704.06 | 572704.06 | 0.00 |
| 403 | 980000.00 | 1088273.35 | -108273.35 | — | 1088273.35 | — |
| 405 | 980000.00 | 1116550.11 | -136550.11 | — | 1116550.11 | — |
| 414 | 980000.00 | 1176160.59 | -196160.59 | — | 1176160.59 | — |
| 415 | 980000.00 | 1299661.27 | -319661.27 | — | 1299661.27 | — |
| 419 | 980000.00 | 1089648.97 | -109648.97 | — | 1089648.97 | — |
| 421 | 920000.00 | 1016740.77 | -96740.77 | — | 1016740.77 | — |
| 510 | 575730.87 | 572704.06 | 3026.81 | 572704.06 | 572704.06 | 0.00 |
| 511 | 587200.88 | 594346.48 | -7145.60 | 594346.48 | 594346.48 | 0.00 |

## Detail — sold price differences

| Unit | PDF sold price | Odoo sale price | Diff | Contract |
|---|---|---|---|---|
| 304 | 535106.75 | 535105.76 | 0.99 | SC/2026/00431 |
| 310 | 567950.73 | 562271.23 | 5679.50 | SC/2026/00434 |
| 313 | 573923.00 | 573922.54 | 0.46 | SC/2026/00436 |
| 409 | 551065.25 | 551065.29 | -0.04 | SC/2026/00444 |
| 412 | 540248.72 | 540392.72 | -144.00 | SC/2026/00447 |
| 513 | 581784.00 | 581784.49 | -0.49 | SC/2026/00457 |
| 516 | 586086.00 | 586085.74 | 0.26 | SC/2026/00458 |
| 517 | 574208.00 | 574207.91 | 0.09 | SC/2026/00459 |

## Detail — other flags

**In Odoo but not in the PDF** (0): none

**In the PDF but not in Odoo** (0): none

**Marked sold/booked in Odoo with no contract** (6): 311, 317, 318, 416, 502, 505

**Only a cancelled contract** (0): none

**More than one contract** (1): 213

**Type mismatch** (0): none

**Area mismatch** (1): 102

## PDF notes carried in the source file

- Unit 213: Pending for KYC and Booking report. Detail of client is not yet shared
- Unit 217: Need to check Booking Report is not Existed

## Files

- `01_raw_pdf_inventory.csv` — every row parsed out of the PDF
- `02_odoo_inventory.csv` — the Odoo side, with contract linkage
- `03_comparison.csv` — unit-by-unit match with flags
- `05_dashboard.html` — visual summary
