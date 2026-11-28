# -*- coding: utf-8 -*-
"""Shared Statement-of-Account (SOA) calculation service.

Single source of truth for both the QWeb/PDF statement and the native Excel
workbook: every figure printed on either artefact traces back to a key of the
dict returned by :meth:`prepare`.

Accounting basis (company currency, per company):
- scope       posted move lines on receivable (customer statement) or payable
              (vendor statement) accounts, for every contact linked to the
              selected partner's commercial entity;
- opening     net ledger amount of scope documents dated <= date_from - 1;
- movements   scope documents dated within [date_from, date_to] (move.date);
- closing     opening + net movements;
- outstanding per-document residual at date_to derived from the explicit
              partial reconciliations whose counterpart move is dated
              <= date_to - never today's ``amount_residual``;
- ageing      buckets at date_to against the document's due date; open credit
              documents stay out of the overdue buckets and list separately;
- unit filter optional property filter through ``account.move.property_id``
              (field only exists when the property module is installed).
              Documents with no matching property are excluded and disclosed
              (count + net) instead of being misallocated.

Ledger sign conventions (statement direction - positive means the partner owes
the company for customers, the company owes the partner for vendors):
    customer: signed amount = debit - credit
    vendor  : signed amount = credit - debit
"""

import uuid
from collections import defaultdict

from odoo import _, api, fields, models

EPSILON = 0.005  # half-cent tolerance when comparing ledger to residuals

AGEING_KEYS = ("not_due", "b1_30", "b31_60", "b61_90", "b90plus", "credits")


def _signed(debit, credit, receivable):
    return (debit - credit) if receivable else (credit - debit)


class SoaService(models.AbstractModel):
    _name = "sgc.soa.service"
    _description = "Statement of Account calculation service"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    @api.model
    def prepare(self, partner, company, date_from, date_to, statement_type="customer",
                unit_ids=None):
        """Compute the full SOA dataset for one partner / company / period."""
        self._validate_inputs(partner, company, date_from, date_to, statement_type,
                              unit_ids=unit_ids)
        receivable = statement_type == "customer"
        currency = company.currency_id

        lines = self._scope_lines(partner, company, date_to, receivable)
        per_move = self._aggregate_by_move(lines)
        partial_map = self._partial_map(lines)
        payment_move_ids = self._payment_move_ids(per_move, partial_map)
        unit_applied, unit_names = self._unit_filter(unit_ids)

        rows, opening, mov_debit, mov_credit, excluded = self._ledger(
            per_move, date_from, receivable, unit_applied, unit_ids,
            payment_move_ids)

        docs_open, net_open, doc_debit_open, doc_credit_open = self._open_items(
            per_move, partial_map, date_to, receivable, unit_applied, unit_ids)

        ageing = self._ageing(docs_open)
        allocations, unapplied_rows = self._allocations(
            per_move, partial_map, date_from, date_to, receivable,
            payment_move_ids)
        unapplied_total = round(sum(r["unapplied"] for r in unapplied_rows), 2)

        closing = opening + (mov_debit - mov_credit) * (1 if receivable else -1)
        net_movements = (mov_debit - mov_credit) * (1 if receivable else -1)

        return {
            "reference": self._reference(partner),
            "statement_type": statement_type,
            "type_label": "Customer" if receivable else "Vendor",
            "partner": partner,
            "commercial_partner": partner.commercial_partner_id,
            "company": company,
            "currency": currency,
            "date_from": date_from,
            "date_to": date_to,
            "generated_on": fields.Datetime.now(),
            "rows": rows,
            "opening": opening,
            "closing": closing,
            "movements_debit": mov_debit,
            "movements_credit": mov_credit,
            "net_movements": net_movements,
            "moves_count": len(per_move),
            "period_empty": not rows,
            "docs_open": docs_open,
            "net_open": net_open,
            "doc_debit_open": doc_debit_open,
            "doc_credit_open": doc_credit_open,
            "ageing": ageing,
            "ageing_total": sum(v for k, v in ageing.items() if k != "credits"),
            "allocations": allocations,
            "unapplied_rows": unapplied_rows,
            "unapplied_total": unapplied_total,
            "unit_applied": unit_applied,
            "unit_names": unit_names,
            "unit_available": "property_id" in self.env["account.move"]._fields,
            "show_units": receivable and (
                unit_applied
                or any(r["unit"] for r in rows)
                or any(d["unit"] for d in docs_open)),
            "excluded_count": excluded["count"],
            "excluded_net": excluded["net"],
            "integrity_delta": (closing - net_open) if not unit_applied else 0.0,
            "partner_display": self._partner_display(partner),
            "company_display": self._company_display(company),
        }

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------
    def _validate_inputs(self, partner, company, date_from, date_to, statement_type,
                         unit_ids=None):
        if statement_type not in ("customer", "vendor"):
            raise ValueError(_("statement_type must be 'customer' or 'vendor'"))
        if not partner.exists() or not company.exists():
            raise ValueError(_("The statement partner and company must exist."))
        if not date_from or not date_to:
            raise ValueError(_("Both the period start and end dates are required."))
        if date_from > date_to:
            raise ValueError(_("The period start date must not be after the end date."))
        if unit_ids:
            props = self.env["property.details"].sudo().browse(unit_ids).exists()
            unknown = set(unit_ids) - set(props.ids)
            if unknown:
                raise ValueError(_("Unknown property filter entries: %s")
                                 % ", ".join(str(i) for i in sorted(unknown)))

    # ------------------------------------------------------------------
    # Scope
    # ------------------------------------------------------------------
    def _scope_lines(self, partner, company, date_to, receivable):
        account_types = ("asset_receivable",) if receivable else ("liability_payable",)
        commercial = partner.commercial_partner_id
        partner_ids = (commercial | commercial.child_ids).ids
        return self.env["account.move.line"].sudo().search([
            ("parent_state", "=", "posted"),
            ("account_type", "in", account_types),
            ("company_id", "=", company.id),
            ("date", "<=", date_to),
            ("partner_id", "in", partner_ids),
        ], order="date, move_id, id")

    # ------------------------------------------------------------------
    # Aggregation
    # ------------------------------------------------------------------
    def _aggregate_by_move(self, lines):
        per_move = {}
        for line in lines:
            slot = per_move.setdefault(line.move_id.id, {
                "move": line.move_id,
                "date": line.date,
                "due": line.date_maturity,
                "debit": 0.0,
                "credit": 0.0,
                "line_ids": [],
            })
            slot["debit"] += line.debit
            slot["credit"] += line.credit
            slot["due"] = slot["due"] or line.date_maturity
            slot["line_ids"].append(line.id)
        return per_move

    def _partial_map(self, lines):
        """{aml_id: [(partial, counterpart_line, applied_amount), ...]}"""
        partials = self.env["account.partial.reconcile"].sudo().search([
            "|",
            ("debit_move_id", "in", lines.ids),
            ("credit_move_id", "in", lines.ids),
        ])
        mapping = defaultdict(list)
        for p in partials:
            mapping[p.debit_move_id.id].append((p, p.credit_move_id, p.amount))
            mapping[p.credit_move_id.id].append((p, p.debit_move_id, p.amount))
        return mapping

    def _payment_move_ids(self, per_move, partial_map):
        """Ids of the moves generated by a payment (Odoo 19 has no
        ``account.move.payment_id``; the link is ``account.payment.move_id``)."""
        move_ids = set(per_move)
        for entries in partial_map.values():
            for _partial, counter_line, _amount in entries:
                move_ids.add(counter_line.move_id.id)
        if not move_ids:
            return set()
        payments = self.env["account.payment"].sudo().search([
            ("move_id", "in", list(move_ids))])
        return set(payments.mapped("move_id").ids)

    # ------------------------------------------------------------------
    # Unit filter
    # ------------------------------------------------------------------
    def _unit_filter(self, unit_ids):
        if not unit_ids or "property_id" not in self.env["account.move"]._fields:
            return False, []
        names = self.env["property.details"].sudo().browse(unit_ids).mapped("name")
        return True, list(names)

    def _move_matches_units(self, move, unit_ids):
        units = move.property_id if "property_id" in move._fields else None
        if not units:
            return False
        return any(u.id in unit_ids for u in units)

    # ------------------------------------------------------------------
    # Ledger rows
    # ------------------------------------------------------------------
    def _ledger(self, per_move, date_from, receivable, unit_applied, unit_ids,
                payment_move_ids=None):
        selected = {}
        excluded = {"count": 0, "net": 0.0}
        for move_id, slot in per_move.items():
            if unit_applied and not self._move_matches_units(slot["move"], unit_ids):
                excluded["count"] += 1
                excluded["net"] += _signed(slot["debit"], slot["credit"], receivable)
            else:
                selected[move_id] = slot

        rows, opening = [], 0.0
        mov_debit = mov_credit = 0.0
        running = 0.0
        for move_id in sorted(selected, key=lambda mid: (selected[mid]["date"], mid)):
            slot = selected[move_id]
            signed = _signed(slot["debit"], slot["credit"], receivable)
            if slot["date"] < date_from:
                opening += signed
                continue
            mov_debit += slot["debit"]
            mov_credit += slot["credit"]
            running += signed
            move = slot["move"]
            rows.append({
                "move": move,
                "date": slot["date"],
                "due": slot["due"] or move.invoice_date_due,
                "label": self._row_label(move, payment_move_ids),
                "doc_number": move.name,
                "ref": move.ref or "",
                "unit": move.property_id if "property_id" in move._fields else None,
                "doc_amount": move.amount_total,
                "doc_currency": move.currency_id,
                "debit": slot["debit"],
                "credit": slot["credit"],
                "balance": running,
            })
        return rows, round(opening, 2), mov_debit, mov_credit, excluded

    def _row_label(self, move, payment_move_ids=None):
        if payment_move_ids and move.id in payment_move_ids:
            return _("Payment")
        labels = {
            "out_invoice": _("Invoice"),
            "out_refund": _("Credit Note"),
            "in_invoice": _("Vendor Bill"),
            "in_refund": _("Vendor Credit"),
            "entry": _("Journal Entry"),
        }
        return labels.get(move.move_type, _("Journal Entry"))

    def _is_payment_like(self, move, payment_move_ids=None):
        if payment_move_ids and move.id in payment_move_ids:
            return True
        return move.move_type in ("out_refund", "in_refund", "entry")

    # ------------------------------------------------------------------
    # Residual at historical cutoff
    # ------------------------------------------------------------------
    def _line_residual_at(self, line, partial_map, date_to):
        """Remaining amount of one ARL/PRL line as of ``date_to``.

        Uses the explicit partial reconciliations and only counts those
        applied when the *counterpart* move is dated <= date_to.  Stay
        company-currency precise: ``partial.amount`` is always positive in
        the company currency; the matching reduces the residual magnitude of
        the debit line (subtract) and of the credit line (add back).
        """
        residual = line.balance
        for _partial, counter_line, amount in partial_map.get(line.id, ()):
            if counter_line.move_id.date <= date_to:
                residual = residual - amount if line.balance >= 0 else residual + amount
        return residual

    def _doc_residual_at(self, move_id, per_move, partial_map, date_to):
        slot = per_move.get(move_id)
        residual = 0.0
        for line in self.env["account.move.line"].sudo().browse(slot["line_ids"]):
            residual += self._line_residual_at(line, partial_map, date_to)
        return residual

    # ------------------------------------------------------------------
    # Open items (outstanding at cutoff)
    # ------------------------------------------------------------------
    def _open_items(self, per_move, partial_map, date_to, receivable,
                    unit_applied, unit_ids):
        docs, debits, credits, net = [], 0.0, 0.0, 0.0
        for move_id, slot in per_move.items():
            if unit_applied and not self._move_matches_units(slot["move"], unit_ids):
                continue
            signed = self._doc_residual_at(move_id, per_move, partial_map, date_to)
            signed = signed * (1 if receivable else -1)
            if abs(signed) < EPSILON:
                continue
            move = slot["move"]
            due = slot["due"] or move.invoice_date_due
            overdue_days = (date_to - due).days if due else 0
            docs.append({
                "move": move,
                "date": slot["date"],
                "due": due,
                "doc_number": move.name,
                "doc_amount": move.amount_total,
                "doc_currency": move.currency_id,
                "ref": move.ref or "",
                "unit": move.property_id if "property_id" in move._fields else None,
                "residual": signed,
                "overdue_days": max(overdue_days, 0),
                "bucket": self._bucket(signed, due, date_to),
            })
            if signed > 0:
                debits += signed
            else:
                credits += signed
            net += signed
        docs.sort(key=lambda d: (d["due"] or d["date"], d["move"].id))
        return docs, round(net, 2), round(debits, 2), round(credits, 2)

    def _bucket(self, signed_residual, due, date_to):
        if signed_residual < 0:
            return "credits"
        if not due:
            return "b90plus"
        days = (date_to - due).days
        if days <= 0:
            return "not_due"
        if days <= 30:
            return "b1_30"
        if days <= 60:
            return "b31_60"
        if days <= 90:
            return "b61_90"
        return "b90plus"

    def _ageing(self, docs_open):
        buckets = {key: 0.0 for key in AGEING_KEYS}
        for doc in docs_open:
            buckets[doc["bucket"]] += doc["residual"]
        return {key: round(value, 2) for key, value in buckets.items()}

    # ------------------------------------------------------------------
    # Payments & allocations
    # ------------------------------------------------------------------
    def _allocations(self, per_move, partial_map, date_from, date_to,
                     receivable, payment_move_ids=None):
        """Payment-application detail for the period.

        One row per partial reconciliation whose *max* move date falls inside
        the window: which payment / credit document was applied, to which
        document, for how much - plus the still-unapplied remainder of any
        payment document touched during the period.
        """
        allocations = []
        payment_doc_ids = set()

        seen_partials = set()
        for move_id, slot in per_move.items():
            slot_move = slot["move"]
            for line_id in slot["line_ids"]:
                for partial, counter_line, amount in partial_map.get(line_id, ()):
                    if partial.id in seen_partials:
                        continue
                    seen_partials.add(partial.id)
                    other_move = counter_line.move_id
                    if other_move.id == slot_move.id:
                        continue  # intra-document matching (e.g. exchange line)
                    date = max(slot["date"], other_move.date)
                    if not (date_from <= date <= date_to):
                        continue
                    doc_move, pay_move = (
                        (other_move, slot_move)
                        if self._is_payment_like(other_move, payment_move_ids) else
                        (slot_move, other_move)
                        if self._is_payment_like(slot_move, payment_move_ids) else
                        (other_move, slot_move))
                    payment_doc_ids.add(pay_move.id)
                    allocations.append({
                        "date": date,
                        "payment_move": pay_move,
                        "payment_ref": pay_move.name,
                        "payment_label": self._row_label(pay_move, payment_move_ids),
                        "applied_amount": amount,
                        "applied_to_doc": doc_move,
                        "applied_to": doc_move.name,
                        "applied_to_label": self._row_label(doc_move, payment_move_ids),
                    })
        allocations.sort(key=lambda a: (a["date"], a["payment_move"].id))
        return allocations, self._unapplied_rows(
            payment_doc_ids, per_move, partial_map, date_to, receivable,
            payment_move_ids)

    def _unapplied_rows(self, payment_doc_ids, per_move, partial_map, date_to,
                        receivable, payment_move_ids=None):
        """Remaining credit on payment documents touched during the period."""
        factor = 1 if receivable else -1
        rows = []
        for move_id in sorted(payment_doc_ids):
            if move_id not in per_move:
                continue
            signed = self._doc_residual_at(move_id, per_move, partial_map, date_to)
            signed = signed * factor
            if signed >= -EPSILON:
                continue
            move = per_move[move_id]["move"]
            rows.append({
                "move": move,
                "date": move.date,
                "ref": move.name,
                "label": self._row_label(move, payment_move_ids),
                "unapplied": round(-signed, 2),
            })
        return rows

    # ------------------------------------------------------------------
    # Presentation helpers
    # ------------------------------------------------------------------
    def _reference(self, partner):
        stamp = fields.Datetime.now().strftime("%Y%m%d")
        return "SOA-%s-%s-%s" % (partner.id, stamp, uuid.uuid4().hex[:6].upper())

    def _partner_display(self, partner):
        return {
            "name": partner.name,
            "ref": partner.ref or "",
            "vat": partner.vat or "",
            "email": partner.email or "",
            "phone": partner.phone or "",
            "street": partner.street or "",
            "street2": partner.street2 or "",
            "city": partner.city or "",
            "zip": partner.zip or "",
            "country": partner.country_id.name or "",
        }

    def _company_display(self, company):
        return {
            "name": company.name,
            "vat": company.vat or "",
            "street": company.street or "",
            "street2": company.street2 or "",
            "city": company.city or "",
            "zip": company.zip or "",
            "country": company.country_id.name or "",
            "email": company.email or "",
            "phone": company.phone or "",
        }
