"""Tie-out checks for the pgre vs sgc reconciliation."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

EV = Path(__file__).resolve().parent.parent / "evidence"
XLSX = Path(__file__).resolve().parent.parent / "deliverables" / "PGRE_vs_SGC_Customer_Vendor_Reconciliation_2026-11-23.xlsx"

checks = []


def check(name, got, want, tol=0.02):
    ok = abs(got - want) <= tol
    checks.append((name, got, want, ok))
    return ok


def main() -> None:
    sysdf = pd.read_csv(EV / "system_summary.csv").set_index("system")
    ps = pd.read_csv(EV / "partner_statement_comparison.csv")
    docs = pd.read_csv(EV / "recon_documents.csv")
    ics = pd.read_csv(EV / "intercompany_summary.csv")

    for c in ("ar_pgre", "ar_sgc", "ap_pgre", "ap_sgc", "open_ar_pgre", "open_ar_sgc",
              "open_ap_pgre", "open_ap_sgc", "unapplied_ar_pgre", "unapplied_ar_sgc",
              "unapplied_ap_pgre", "unapplied_ap_sgc"):
        ps[c] = pd.to_numeric(ps[c], errors="coerce").fillna(0)
    for c in ("residual_pgre", "residual_sgc"):
        docs[c] = pd.to_numeric(docs[c], errors="coerce").fillna(0)

    check("PGRE AR ties to partner statements", float(sysdf.loc["pgre", "ar_partnered"]), float(ps["ar_pgre"].sum()))
    check("PGRE AP ties to partner statements", float(sysdf.loc["pgre", "ap_partnered"]), float(ps["ap_pgre"].sum()))
    check("SGC AR ties to partner statements", float(sysdf.loc["sgc", "ar_partnered"]), float(ps["ar_sgc"].sum()))
    check("SGC AP ties to partner statements", float(sysdf.loc["sgc", "ap_partnered"]), float(ps["ap_sgc"].sum()))

    check("PGRE AR identity (open invoices less unapplied receipts)",
          float(ps["open_ar_pgre"].sum() - ps["unapplied_ar_pgre"].sum()), float(ps["ar_pgre"].sum()))
    check("PGRE AP identity (unapplied vendor cash less open bills)",
          float(ps["unapplied_ap_pgre"].sum() - ps["open_ap_pgre"].sum()), float(ps["ap_pgre"].sum()))
    check("SGC AR identity (open invoices less unapplied receipts)",
          float(ps["open_ar_sgc"].sum() - ps["unapplied_ar_sgc"].sum()), float(ps["ar_sgc"].sum()))
    check("SGC AP identity (unapplied vendor cash less open bills)",
          float(ps["unapplied_ap_sgc"].sum() - ps["open_ap_sgc"].sum()), float(ps["ap_sgc"].sum()))

    check("PGRE document residual ties to open invoices plus bills",
          float(docs["residual_pgre"].sum()), float(ps["open_ar_pgre"].sum() + ps["open_ap_pgre"].sum()))
    check("SGC document residual ties to open invoices plus bills",
          float(docs["residual_sgc"].sum()), float(ps["open_ar_sgc"].sum() + ps["open_ap_sgc"].sum()))

    check("PGRE GL net = partnered plus unallocated",
          float(sysdf.loc["pgre", "net_total"]),
          float(sysdf.loc["pgre", "net_partnered"] + sysdf.loc["pgre", "net_unallocated"]))
    check("SGC GL net = partnered plus unallocated",
          float(sysdf.loc["sgc", "net_total"]),
          float(sysdf.loc["sgc", "net_partnered"] + sysdf.loc["sgc", "net_unallocated"]))

    check("PGRE intercompany absolute gap", float(ics["pgre_mirror_gap"].abs().sum()), 1269641.73)
    check("SGC intercompany absolute gap", float(ics["sgc_mirror_gap"].abs().sum()), 3428018.88)

    check("Record count 6,730", float(len(docs)), 6730.0, tol=0.001)
    check("Matched pairs 6,346", float((docs.status != "ONLY_PGRE").sum() - (docs.status == "ONLY_SGC").sum()), 6346.0, tol=0.001)

    print(f"{'CHECK':72s} {'GOT':>16s} {'WANT':>16s}  OK")
    for name, got, want, ok in checks:
        print(f"{name:72s} {got:>16,.2f} {want:>16,.2f}  {'PASS' if ok else 'FAIL'}")
    print("\nALL PASS" if all(c[3] for c in checks) else "\nFAILURES PRESENT")
    return 0 if all(c[3] for c in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
