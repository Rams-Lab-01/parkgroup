# -*- coding: utf-8 -*-
"""Export the SPA schedule + exact reconciliation graph from production pgre.odoo.com.

Read-only. Writes one JSON per OC ref (or one combined file) to migration_out/spa_graph.

Per OC ref:
  lead           crm.lead (SPA stage) identity + payment_plan_id
  term           account.payment.term + lines (percent + delay)
  invoices       materialised OC invoices: name, date, amount, residual, state, journal, company
  payments       account.payment inbound touching those invoices
  partials       account.partial.reconcile rows: exact amount + both move names + date
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from dotenv import load_dotenv  # noqa: E402
load_dotenv(HERE / ".env")
from pgre_client import OdooClient  # noqa: E402

OC_RE = re.compile(r"OC/\d{4}/\d+")
OUT = Path(r"C:\Parkgroup Data\migration_out\spa_graph")


def oc_of_lines(client, move_ids):
    rows = client.search_read(
        "account.move.line",
        [("move_id", "in", move_ids), ("display_type", "=", "product")],
        ["move_id", "name"], limit=0)
    per = defaultdict(set)
    for r in rows:
        refs = OC_RE.findall(r.get("name") or "")
        for ref in refs:
            per[ref].add(r["move_id"][0])
    return per


def installment_label(name, ref):
    for txt in (name or "", ref or ""):
        m = re.search(r"OC/\d{4}/\d+\s*-\s*(.+)$", txt)
        if m:
            return m.group(1).strip()
    return None


def export_ref(client, oc):
    invs = client.search_read(
        "account.move",
        [("move_type", "=", "out_invoice"), ("invoice_line_ids.name", "ilike", oc)],
        ["id", "name", "ref", "state", "amount_total", "amount_residual", "payment_state",
         "invoice_date", "date", "journal_id", "currency_id", "company_id", "partner_id"],
        limit=0, order="invoice_date asc")
    inv_ids = [m["id"] for m in invs]
    partner_ids = sorted({(m["partner_id"] or [None])[0] for m in invs if m.get("partner_id")})

    # receivable lines of these invoices -> partials
    ml = client.search_read(
        "account.move.line",
        [("move_id", "in", inv_ids), ("account_id.account_type", "=", "asset_receivable")],
        ["id", "move_id", "debit", "credit", "amount_residual"], limit=0)
    line_by_move = {r["id"]: r["move_id"][0] for r in ml}
    line_ids = list(line_by_move)
    partials = client.search_read(
        "account.partial.reconcile",
        ["|", ("debit_move_id", "in", line_ids), ("credit_move_id", "in", line_ids)],
        ["id", "amount", "debit_move_id", "credit_move_id", "max_date"], limit=0)

    # resolve the counterpart move names
    other_line_ids = set()
    for p in partials:
        for k in ("debit_move_id", "credit_move_id"):
            lid = (p[k] or [None])[0]
            if lid and lid not in line_by_move:
                other_line_ids.add(lid)
    other = {}
    if other_line_ids:
        for r in client.search_read("account.move.line", [("id", "in", list(other_line_ids))],
                                    ["id", "move_id", "name"], limit=0):
            other[r["id"]] = {"move": r["move_id"][1] if r["move_id"] else None,
                              "name": r.get("name")}
    # move id -> name for all sides
    all_move_ids = set()
    for p in partials:
        for k in ("debit_move_id", "credit_move_id"):
            lid = (p[k] or [None])[0]
            if lid and lid in line_by_move:
                all_move_ids.add(line_by_move[lid])
    move_name = {}
    if all_move_ids:
        for r in client.search_read("account.move", [("id", "in", list(all_move_ids))],
                                    ["id", "name"], limit=0):
            move_name[r["id"]] = r["name"]

    def side_name(lid):
        if lid in line_by_move:
            return move_name.get(line_by_move[lid], str(lid))
        return (other.get(lid) or {}).get("move")

    partial_rows = []
    for p in partials:
        dl = (p["debit_move_id"] or [None])[0]
        cl = (p["credit_move_id"] or [None])[0]
        partial_rows.append({
            "amount": p["amount"], "date": p["max_date"],
            "debit": side_name(dl), "credit": side_name(cl),
        })

    # account.payment records for the partners
    payments = []
    if partner_ids:
        pays = client.search_read(
            "account.payment",
            [("partner_id", "in", partner_ids), ("payment_type", "=", "inbound")],
            ["id", "name", "date", "amount", "journal_id", "state", "reconciled_invoice_ids"],
            limit=0, order="date asc")
        inv_name = {m["id"]: m["name"] for m in invs}
        for p in pays:
            ri = [inv_name.get(i) for i in (p.get("reconciled_invoice_ids") or []) if i in inv_name]
            payments.append({
                "id": p["id"], "name": p["name"], "date": p["date"], "amount": p["amount"],
                "journal": p["journal_id"][1] if p["journal_id"] else None,
                "state": p["state"], "reconciled_invoices": ri,
            })

    # lead + term
    lead = client.search_read(
        "crm.lead", [("partner_id", "in", partner_ids)],
        ["id", "name", "partner_id", "stage_id", "property_id", "payment_plan_id",
         "date_payment", "amount_total", "pg_spa_signed"], limit=1) if partner_ids else []
    lead = lead[0] if lead else None
    term = None
    if lead and lead.get("payment_plan_id"):
        tid = lead["payment_plan_id"][0]
        lines = client.search_read("account.payment.term.line", [("payment_id", "=", tid)],
                                   ["id", "value", "value_amount", "delay_type", "nb_days"], limit=0, order="id asc")
        term = {"id": tid, "name": lead["payment_plan_id"][1],
                "lines": [{"pct": l["value_amount"], "delay": l["nb_days"], "type": l["delay_type"]} for l in lines]}

    return {
        "oc_ref": oc,
        "lead": lead,
        "term": term,
        "invoices": [{
            "id": m["id"], "name": m["name"], "ref": m.get("ref"), "state": m["state"],
            "amount_total": m["amount_total"], "amount_residual": m["amount_residual"],
            "payment_state": m["payment_state"], "date": m["invoice_date"] or m["date"],
            "journal": m["journal_id"][1] if m["journal_id"] else None,
            "company": m["company_id"][1] if m["company_id"] else None,
            "currency": m["currency_id"][1] if m["currency_id"] else None,
            "installment": installment_label(m["name"], m.get("ref")),
        } for m in invs],
        "payments": payments,
        "partials": partial_rows,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--oc", nargs="*", help="OC refs to export (default: --all)")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    client = OdooClient()
    OUT.mkdir(parents=True, exist_ok=True)

    if args.all or not args.oc:
        ids = client.search_ids("account.move",
                                [("move_type", "=", "out_invoice"), ("invoice_line_ids.name", "ilike", "OC/")], limit=0)
        print(f"resolving OC refs across {len(ids)} invoices ...")
        per = oc_of_lines(client, ids)
        refs = sorted(per)
    else:
        refs = args.oc

    combined = {}
    for i, oc in enumerate(refs, 1):
        try:
            data = export_ref(client, oc)
        except Exception as exc:  # keep going
            print(f"  !! {oc}: {exc}")
            continue
        combined[oc] = data
        print(f"[{i}/{len(refs)}] {oc}: {len(data['invoices'])} inv, "
              f"{len(data['payments'])} pay, {len(data['partials'])} partials")
        if args.oc:
            (OUT / f"{oc.replace('/', '_')}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")

    if args.all:
        (OUT / "spa_graph_all.json").write_text(json.dumps(combined, indent=1), encoding="utf-8")
    print(f"\nwrote to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
