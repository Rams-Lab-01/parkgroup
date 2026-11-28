# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
"""Deal Tracker tab on the opportunity: the salesperson follows the customer's
progress, the brokers' commission and the customer's invoices without leaving CRM.

Read-only. Built with sudo so a salesperson sees the money of their own deal
(record rules on crm.lead still decide which deals he can open) without being
given rights on contracts, invoices or commission bills.
"""
from markupsafe import Markup, escape

from odoo import _, fields, models
from odoo.tools import format_amount, format_date

STEPS = [
    ("eoi", "EOI"), ("booked", "Booked"), ("confirmed", "Confirmed"),
    ("spa_issued", "SPA Issued"), ("spa_signed", "SPA Signed"),
    ("certificate_issued", "Certificate"), ("in_progress", "In Progress"),
    ("handover", "Handover"),
]
LEGACY_STEP = {"draft": "eoi", "signed": "spa_signed", "completed": "handover"}
BADGE = {
    "paid": "success", "in_payment": "info", "partial": "warning", "not_paid": "danger",
    "reversed": "secondary", "approved": "info", "draft": "secondary", "cancelled": "secondary",
    "on_track": "success", "settled": "success", "advance": "success",
    "underpaid": "warning", "overdue": "danger", "no_plan": "secondary",
}


def _badge(label, key):
    return Markup('<span class="badge rounded-pill text-bg-%s">%s</span>') % (BADGE.get(key, "secondary"), label)


def _table(head, rows, foot=None):
    out = Markup('<table class="table table-sm table-hover mb-3"><thead><tr>')
    out += Markup("").join(Markup('<th class="%s">%s</th>') % ("text-end" if h.startswith(" ") else "", h.strip())
                           for h in head)
    out += Markup("</tr></thead><tbody>")
    for row in rows:
        out += Markup("<tr>") + Markup("").join(Markup("<td>%s</td>") % c if not isinstance(c, tuple)
                                                else Markup('<td class="text-end">%s</td>') % c[0] for c in row)
        out += Markup("</tr>")
    if foot:
        out += Markup('<tr class="fw-bold">') + Markup("").join(
            Markup('<td class="text-end">%s</td>') % c[0] if isinstance(c, tuple) else Markup("<td>%s</td>") % c
            for c in foot) + Markup("</tr>")
    return out + Markup("</tbody></table>")


class CrmLead(models.Model):
    _inherit = "crm.lead"

    deal_tracker_html = fields.Html(
        string="Deal Tracker", compute="_compute_deal_tracker_html", sanitize=False)

    def _deal_contracts(self):
        """The contracts behind this deal: linked to the lead, else the customer's."""
        self.ensure_one()
        Contract = self.env["sale.contract"].sudo()
        lead_id = self._origin.id
        contracts = Contract.search([("lead_id", "=", lead_id)]) if lead_id else Contract
        if not contracts and self.partner_id:
            contracts = Contract.search([
                ("buyer_id", "child_of", self.partner_id.commercial_partner_id.id),
                ("state", "not in", ("cancelled", "refunded")),
            ])
        return contracts.sorted(lambda c: (c.property_id != self.property_id, c.id))

    def _compute_deal_tracker_html(self):
        for lead in self:
            contracts = lead._deal_contracts()
            if not contracts:
                lead.deal_tracker_html = Markup('<p class="text-muted">%s</p>') % _(
                    "No sale contract yet. Once an EOI or booking is registered for this "
                    "customer, its progress, payments and commission show here.")
                continue
            lead.deal_tracker_html = Markup("").join(lead._deal_block(c) for c in contracts)

    def _deal_block(self, contract):
        env, cur = self.env, contract.currency_id
        amt = lambda v: format_amount(env, v or 0.0, cur)
        label = lambda rec, f: dict(rec._fields[f]._description_selection(env)).get(rec[f], rec[f] or "")

        # 1. progress
        step = LEGACY_STEP.get(contract.state, contract.state)
        keys = [k for k, _l in STEPS]
        if step in keys:
            reached = keys.index(step)
            bar = Markup("").join(
                Markup('<span class="badge rounded-pill me-1 %s">%s</span>') % (
                    "text-bg-primary" if i == reached else "text-bg-success" if i < reached else "text-bg-light border",
                    name)
                for i, (_k, name) in enumerate(STEPS))
        else:
            bar = _badge(label(contract, "state"), "not_paid")
        html = Markup('<div class="mb-4 p-3 border rounded"><h4 class="mb-2">%s · %s</h4><div class="mb-3">%s</div>') % (
            contract.name, contract.property_id.display_name or "", bar)

        # 2. customer payments
        invoices = contract._sgc_unit_invoices().sorted(lambda m: (m.invoice_date_due or m.invoice_date or fields.Date.today(), m.id))
        nxt = contract.installment_ids.filtered(lambda i: i.state in ("pending", "invoiced", "partial", "overdue")).sorted(
            lambda i: (i.due_date or fields.Date.today(), i.sequence))[:1]
        kpi = [
            (_("Sale price"), amt(contract.sale_price)),
            (_("Collected"), amt(contract.total_paid)),
            (_("Balance due"), amt(contract.balance_due)),
            (_("Collection"), "%.1f %%" % (contract.collection_pct or 0.0)),
            (_("Plan"), _badge(label(contract, "payment_monitor_status"), contract.payment_monitor_status)),
            (_("Overdue"), "%s (%d)" % (amt(contract.plan_overdue_amount), contract.plan_overdue_count or 0)),
        ]
        html += Markup('<div class="d-flex flex-wrap gap-4 mb-3">') + Markup("").join(
            Markup('<div><div class="text-muted small">%s</div><div class="fw-bold">%s</div></div>') % k for k in kpi)
        if nxt:
            html += Markup('<div><div class="text-muted small">%s</div><div class="fw-bold">%s · %s · %s</div></div>') % (
                _("Next instalment"), nxt.name, format_date(env, nxt.due_date), amt(nxt.amount))
        html += Markup("</div>")

        html += Markup('<h5>%s</h5>') % _("Customer invoices")
        if invoices:
            rows = [[m.name, format_date(env, m.invoice_date), format_date(env, m.invoice_date_due),
                     (amt(m.amount_total),), (amt(m.amount_total - m.amount_residual),), (amt(m.amount_residual),),
                     _badge(label(m, "payment_state"), m.payment_state)] for m in invoices]
            total = sum(invoices.mapped("amount_total"))
            due = sum(invoices.mapped("amount_residual"))
            html += _table([_("Invoice"), _("Date"), _("Due"), " " + _("Amount"), " " + _("Paid"), " " + _("Balance"), _("Status")],
                           rows, [_("Total"), "", "", (amt(total),), (amt(total - due),), (amt(due),), ""])
        else:
            html += Markup('<p class="text-muted">%s</p>') % _("No posted invoice yet.")

        # 3. commission: brokers and internal splits, and whether each was paid out
        lines = contract.commission_line_ids.sorted(lambda l: (l.category != "external", l.sequence))
        html += Markup('<h5>%s</h5>') % _("Commission")
        if contract.is_commission_eligible:
            html += Markup('<p>%s</p>') % _badge(_("Eligible for payout"), "paid")
        else:
            html += Markup('<p>%s %s</p>') % (_badge(_("Not yet eligible"), "partial"),
                                              contract.commission_ineligible_reason or "")
        if lines:
            me = self.user_id.partner_id
            rows, paid_total = [], 0.0
            for l in lines:
                bill = l.bill_id if l.bill_id.state == "posted" else env["account.move"]
                paid = (bill.amount_total - bill.amount_residual) if bill else 0.0
                paid_total += paid
                who = escape(l.partner_id.display_name or "")
                if me and l.partner_id == me:
                    who += Markup(' <span class="text-muted">(%s)</span>') % _("you")
                rows.append([who, l.get_role_label(), label(l, "category"), (amt(l.amount_total),),
                             _badge(label(l, "state"), l.state), l.bill_id.name or _("no bill"),
                             (amt(paid),), _badge(label(l, "payment_state"), l.payment_state)])
            total = sum(lines.mapped("amount_total"))
            html += _table([_("Beneficiary"), _("Role"), _("Type"), " " + _("Commission"), _("Process"), _("Bill"),
                            " " + _("Received"), _("Payment")],
                           rows, [_("Total"), "", "", (amt(total),), "", "", (amt(paid_total),), amt(total - paid_total)])
        else:
            html += Markup('<p class="text-muted">%s</p>') % _("No commission lines on this contract.")
        return html + Markup("</div>")
