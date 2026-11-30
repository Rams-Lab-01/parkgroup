# Sales CRM retirement — one sales system, one source of truth (21 Nov 2026)

Management decision pack: add the Sales CRM's features to **PGRE (pgre.odoo.com)**, the group's
production system, and retire the Sales CRM (crm.parkgroup.ae) after a signed parity gate in April 2027.

## Which artefact answers which question

| # | Artefact | Answers |
|---|----------|---------|
| 00 | `deliverables/00_Decision_Pack_One_System (3 pages).pdf` | **The management copy:** decision, ground truth, options, cost, gate, risks, decisions requested, plus Annex A (23 features vs PGRE) and Annex B (freelancer vs UAE partner) |
| 01 | `deliverables/01_Management_Decision_One_System.pdf` (2 pages) | The same decision paper without the annexes |
| 02 | `deliverables/02_Feature_Gap_and_Build_Plan.pdf` | **Superseded.** Working note written against an earlier build target, kept for the record |
| — | `evidence/`, `scripts/` | Read-only survey evidence and the SELECT-only SQL behind it |
| — | `deliverables/src/` | HTML sources (`01_management_decision.html` + `annex_pgre.html` → `00_decision_pack.html`); render with Edge headless `--print-to-pdf` |

## Key numbers

| Item | Value |
|------|-------|
| CRM features in PGRE: built / partial / missing | 5 / 9 / 9 (of 23) |
| Build | 508 h (484 lead developer incl. 44 h contingency, 24 independent review), 13 weeks, 4 Jan – 2 Apr 2027 |
| One-time cost | AED 118,020 (holds at a developer rate of AED 180/h or less) |
| Yearly cost | AED 61,000–80,000 (PGRE licences for up to 15 added sales users AED 21k–40k, support AED 15k, security retest AED 20k, AI AED 5k) |
| 3-year total | AED 301k–358k, against AED 645k–1.17M for keeping the CRM and integrating it |
| ROI (3 years, vs keeping + integrating the CRM) | net saving AED 287k / 578k / 869k = 2.4× / 4.9× / 7.4× on AED 118k; payback immediate |
| vs status quo (cash only) | −AED 10k to +AED 56k a year; upside (1 extra unit/yr ≈ AED 233k margin at an assumed 20%) not counted |

## Inputs and superseded papers

- `CRM Assesst/Park Group — Sales & Operations Systems Assessment.pdf` and `What PGRE (Odoo) Is Missing Compared to the Sales CRM.pdf` (21 Nov 2026), superseded by 00/01.
- `CRM Assesst/Park Group - Sales CRM Decision (Management Summary).pdf`, an interim version, superseded by 00/01.

## Method and caveats

- PGRE and CRM figures come from the 21 Nov read-only inspection. Hours assume the in-house modules are adapted to PGRE's Odoo 18, with Enterprise apps (Frontdesk, spreadsheet dashboards) used where they fit.
- Hourly rates are approximate UAE market ranges, not quotes. Licence prices: odoo.com/pricing, to be confirmed against the PGRE contract. Penetration test: Kolonell Dubai 2026 guide.
- Condition: access to PGRE's Odoo.sh repository and staging branch for the build team.
