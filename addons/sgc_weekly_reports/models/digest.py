"""Park Group weekly digests: the native digest.digest, with Park Group KPIs, a branded email with a small week-on-week comparison per KPI.

Each digest record (Settings > Technical > Digest Emails, or Employees > Weekly Digests) picks its KPIs with the
native checkboxes and its recipients with the native Recipients field. Park Group digests (sgc_kind set) render
their own template, compare last week (Monday to Sunday, Dubai time) with the week before, and send through the
configured mail server directly, only when the master switch is on and only to users who have logged in.
"""
import logging
import re
from datetime import datetime, time, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


_logger = logging.getLogger(__name__)

PARAM_ENABLED = "sgc_weekly_reports.enabled"
PARAM_SERVER = "sgc_weekly_reports.mail_server_id"
DUBAI = timedelta(hours=4)
DEPARTMENTS = [("all", "Everyone"), ("sales", "Sales"), ("finance", "Finance"), ("marketing", "Marketing"),
               ("hr", "HR"), ("admin", "Admin and reception"), ("management", "Management")]

# Areas in the order the email shows them.
AREAS = [("money", "Money position"), ("sales", "Sales pipeline"), ("finance", "Money in and out last week"),
         ("marketing", "Marketing and front desk"), ("people", "People")]
# field -> (area, money, snapshot, up_is_good). Snapshot KPIs are a position today (no week-on-week change).
# up_is_good None: the move is neither good nor bad, the indicator stays neutral.
# Balances (ready cash, escrow) are not snapshots: the value is the balance at the end of last week, compared with
# the balance a week earlier.
KPIS = {
    "kpi_sgc_ready_cash": ("money", True, False, True),
    "kpi_sgc_escrow": ("money", True, False, True),
    "kpi_sgc_commitments": ("money", True, True, False),
    "kpi_sgc_forecast": ("money", True, True, True),
    "kpi_sgc_new_leads": ("sales", False, False, True),
    "kpi_sgc_negotiation": ("sales", False, True, True),
    "kpi_sgc_negotiation_value": ("sales", True, True, True),
    "kpi_sgc_spa_signed": ("sales", False, False, True),
    "kpi_sgc_spa_value": ("sales", True, False, True),
    "kpi_sgc_leads_lost": ("sales", False, False, False),
    "kpi_sgc_eois": ("sales", False, False, True),
    "kpi_sgc_bookings": ("sales", False, False, True),
    "kpi_sgc_leads_waiting": ("sales", False, True, False),
    "kpi_sgc_followups_overdue": ("sales", False, True, False),
    "kpi_sgc_pipeline": ("sales", False, True, True),
    "kpi_sgc_units_available": ("sales", False, True, None),
    "kpi_sgc_web_inquiries": ("marketing", False, False, True),
    "kpi_sgc_visitors": ("marketing", False, False, True),
    "kpi_sgc_walkin_leads": ("marketing", False, False, True),
    "kpi_sgc_leads_no_source": ("marketing", False, False, False),
    "kpi_sgc_collected": ("finance", True, False, True),
    "kpi_sgc_invoiced": ("finance", True, False, True),
    "kpi_sgc_paid_out": ("finance", True, False, None),
    "kpi_sgc_cheques_bounced": ("finance", True, False, False),
    "kpi_sgc_overdue": ("finance", True, True, False),
    "kpi_sgc_cash": ("finance", True, True, True),
    "kpi_sgc_bills_due": ("finance", True, True, False),
    "kpi_sgc_cheques_due": ("finance", True, True, True),
    "kpi_sgc_unallocated": ("finance", True, True, False),
    "kpi_sgc_drafts": ("finance", False, True, False),
    "kpi_sgc_unmatched": ("finance", False, True, False),
    "kpi_sgc_joiners": ("people", False, False, True),
    "kpi_sgc_leavers": ("people", False, False, False),
    "kpi_sgc_on_leave": ("people", False, False, None),
    "kpi_sgc_active_users": ("people", False, False, True),
    "kpi_sgc_headcount": ("people", False, True, True),
    "kpi_sgc_leave_pending": ("people", False, True, False),
    "kpi_sgc_expiring": ("people", False, True, False),
}
# Positions today shown as scorecards (with their note) instead of in the Current position list.
CARD_SNAPSHOTS = {"kpi_sgc_commitments", "kpi_sgc_forecast", "kpi_sgc_negotiation", "kpi_sgc_negotiation_value"}
ESCROW = re.compile(r"escrow|retention", re.I)  # bank journals holding restricted (escrow) money
HERO = ["kpi_sgc_collected", "kpi_sgc_spa_value", "kpi_sgc_new_leads", "kpi_sgc_web_inquiries", "kpi_sgc_joiners"]
NOTES = {  # the small line under a position-today KPI
    "kpi_sgc_commitments": "issued cheques not yet cleared and supplier bills due in 30 days",
    "kpi_sgc_forecast": "customer instalments due in the next 30 days",
    "kpi_sgc_negotiation": "deals at EOI, booked or SPA issued, not yet signed",
    "kpi_sgc_negotiation_value": "sale value of the deals in negotiation",
    "kpi_sgc_leads_waiting": "new leads not called after 24 hours",
    "kpi_sgc_followups_overdue": "follow-ups past their date",
    "kpi_sgc_pipeline": "opportunities still open",
    "kpi_sgc_units_available": "units on the market",
    "kpi_sgc_overdue": "customer invoices past due",
    "kpi_sgc_cash": "bank accounts with statements loaded",
    "kpi_sgc_bills_due": "supplier bills due in the next 7 days",
    "kpi_sgc_cheques_due": "customer cheques maturing in the next 7 days",
    "kpi_sgc_unallocated": "customer receipts not matched to an invoice",
    "kpi_sgc_drafts": "invoices and bills still in draft",
    "kpi_sgc_unmatched": "bank statement lines not yet matched",
    "kpi_sgc_headcount": "employees today",
    "kpi_sgc_leave_pending": "leave requests waiting for approval",
    "kpi_sgc_expiring": "visas, permits and contracts ending within 60 days",
}


def short(v, money):
    """AED 2.41M / AED 950k / 1,234."""
    if not money:
        return "{:,.0f}".format(v)
    a = abs(v)
    s = "%.2fM" % (a / 1e6) if a >= 1e6 else "%.0fk" % (a / 1e3) if a >= 1e4 else "{:,.0f}".format(a)
    return ("-" if v < 0 else "") + "AED " + s


class DigestDigest(models.Model):
    _inherit = "digest.digest"

    sgc_kind = fields.Selection([("report", "Management digest"), ("tips", "Tips only")], string="Park Group digest",
                                help="Set: rendered with the Park Group email, weekly figures and tips. "
                                     "Empty: the standard digest.")
    sgc_department = fields.Selection(DEPARTMENTS, string="Tips for", default="all",
                                      help="Which department's tips go in this digest (plus the tips for everyone).")
    sgc_tips_count = fields.Integer("Tips per email", default=1)
    sgc_preview = fields.Html("Preview", sanitize=False, readonly=True, copy=False)

    kpi_sgc_new_leads = fields.Boolean("New leads")
    kpi_sgc_new_leads_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_eois = fields.Boolean("EOIs")
    kpi_sgc_eois_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_bookings = fields.Boolean("Bookings")
    kpi_sgc_bookings_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_spa_signed = fields.Boolean("Deals closed (SPA signed)")
    kpi_sgc_spa_signed_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_spa_value = fields.Boolean("Value closed")
    kpi_sgc_spa_value_value = fields.Monetary(compute="_compute_sgc_values")
    kpi_sgc_leads_waiting = fields.Boolean("Leads waiting for a first call")
    kpi_sgc_leads_waiting_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_followups_overdue = fields.Boolean("Overdue follow-ups")
    kpi_sgc_followups_overdue_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_visitors = fields.Boolean("Front desk visitors")
    kpi_sgc_visitors_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_leads_no_source = fields.Boolean("New leads with no source")
    kpi_sgc_leads_no_source_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_web_inquiries = fields.Boolean("Website inquiries")
    kpi_sgc_web_inquiries_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_leads_lost = fields.Boolean("Leads lost")
    kpi_sgc_leads_lost_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_pipeline = fields.Boolean("Open opportunities")
    kpi_sgc_pipeline_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_units_available = fields.Boolean("Units available")
    kpi_sgc_units_available_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_walkin_leads = fields.Boolean("Walk-in leads")
    kpi_sgc_walkin_leads_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_paid_out = fields.Boolean("Paid to suppliers")
    kpi_sgc_paid_out_value = fields.Monetary(compute="_compute_sgc_values")
    kpi_sgc_cheques_bounced = fields.Boolean("Cheques bounced")
    kpi_sgc_cheques_bounced_value = fields.Monetary(compute="_compute_sgc_values")
    kpi_sgc_unallocated = fields.Boolean("Receipts not allocated")
    kpi_sgc_unallocated_value = fields.Monetary(compute="_compute_sgc_values")
    kpi_sgc_drafts = fields.Boolean("Drafts waiting")
    kpi_sgc_drafts_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_leavers = fields.Boolean("Leavers")
    kpi_sgc_leavers_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_leave_pending = fields.Boolean("Leave to approve")
    kpi_sgc_leave_pending_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_ready_cash = fields.Boolean("Ready cash")
    kpi_sgc_ready_cash_value = fields.Monetary(compute="_compute_sgc_values")
    kpi_sgc_escrow = fields.Boolean("Held in escrow")
    kpi_sgc_escrow_value = fields.Monetary(compute="_compute_sgc_values")
    kpi_sgc_commitments = fields.Boolean("Bank commitments")
    kpi_sgc_commitments_value = fields.Monetary(compute="_compute_sgc_values")
    kpi_sgc_forecast = fields.Boolean("Forecast receivable")
    kpi_sgc_forecast_value = fields.Monetary(compute="_compute_sgc_values")
    kpi_sgc_negotiation = fields.Boolean("Deals in negotiation")
    kpi_sgc_negotiation_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_negotiation_value = fields.Boolean("Value in negotiation")
    kpi_sgc_negotiation_value_value = fields.Monetary(compute="_compute_sgc_values")
    kpi_sgc_collected = fields.Boolean("Collected from customers")
    kpi_sgc_collected_value = fields.Monetary(compute="_compute_sgc_values")
    kpi_sgc_invoiced = fields.Boolean("Invoiced to customers")
    kpi_sgc_invoiced_value = fields.Monetary(compute="_compute_sgc_values")
    kpi_sgc_overdue = fields.Boolean("Overdue receivables")
    kpi_sgc_overdue_value = fields.Monetary(compute="_compute_sgc_values")
    kpi_sgc_cash = fields.Boolean("Cash in bank")
    kpi_sgc_cash_value = fields.Monetary(compute="_compute_sgc_values")
    kpi_sgc_bills_due = fields.Boolean("Supplier bills due")
    kpi_sgc_bills_due_value = fields.Monetary(compute="_compute_sgc_values")
    kpi_sgc_cheques_due = fields.Boolean("Cheques maturing")
    kpi_sgc_cheques_due_value = fields.Monetary(compute="_compute_sgc_values")
    kpi_sgc_unmatched = fields.Boolean("Unmatched bank lines")
    kpi_sgc_unmatched_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_headcount = fields.Boolean("Headcount")
    kpi_sgc_headcount_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_joiners = fields.Boolean("New joiners")
    kpi_sgc_joiners_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_on_leave = fields.Boolean("People on leave")
    kpi_sgc_on_leave_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_expiring = fields.Boolean("Documents expiring")
    kpi_sgc_expiring_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_active_users = fields.Boolean("People using the system")
    kpi_sgc_active_users_value = fields.Integer(compute="_compute_sgc_values")

    # ------------------------------------------------------------------ figures
    def _compute_sgc_values(self):
        """Native path (a Park Group KPI ticked on a standard digest): the window comes from the context."""
        start, end = self.env.context.get("start_datetime"), self.env.context.get("end_datetime")
        vals = self._sgc_values(start, end) if start and end else {}
        for digest in self:
            for f in KPIS:
                digest[f + "_value"] = vals.get(f, 0)

    @api.model
    def _sgc_companies(self):
        return self.env["res.company"].sudo().search([("name", "not ilike", "SUPERSEDED")])

    @api.model
    def _sgc_values(self, D0, D1, only=None):
        """Every Park Group KPI for [D0, D1) (UTC datetimes); snapshot KPIs are measured now.
        `only` limits the work to the KPIs a digest shows."""
        only = set(only or KPIS)
        env = self.env(su=True)
        cids = self._sgc_companies().ids
        d0, d1 = (D0 + DUBAI).date(), (D1 + DUBAI).date()
        now, today = fields.Datetime.now(), fields.Date.context_today(self)
        Lead = env["crm.lead"].with_context(active_test=False)
        Contract = env["sale.contract"]
        Move = env["account.move"]
        out = {}

        def want(*keys):
            return only.intersection(keys)

        if want("kpi_sgc_new_leads", "kpi_sgc_leads_no_source"):
            new = Lead.search([("create_date", ">=", D0), ("create_date", "<", D1)])
            out["kpi_sgc_new_leads"] = len(new)
            out["kpi_sgc_leads_no_source"] = len(new.filtered(lambda l: not l.source_id))
        for key, field in (("kpi_sgc_eois", "eoi_date"), ("kpi_sgc_bookings", "booking_date")):
            if want(key):
                out[key] = Contract.search_count([(field, ">=", d0), (field, "<", d1), ("state", "!=", "cancelled")])
        if want("kpi_sgc_spa_signed", "kpi_sgc_spa_value"):
            spa = Contract.search([("spa_signed_date", ">=", d0), ("spa_signed_date", "<", d1), ("state", "!=", "cancelled")])
            out["kpi_sgc_spa_signed"], out["kpi_sgc_spa_value"] = len(spa), sum(spa.mapped("sale_price"))
        if want("kpi_sgc_leads_waiting"):
            new_stage = Lead._journey_stage("New Lead")
            out["kpi_sgc_leads_waiting"] = len(Lead.search([
                ("active", "=", True), ("stage_id", "=", new_stage.id), ("user_id", "!=", False),
                ("date_open", "<=", now - timedelta(hours=24))]).filtered(lambda l: not l._journey_has_contact_log()))
        if want("kpi_sgc_followups_overdue"):
            out["kpi_sgc_followups_overdue"] = env["mail.activity"].search_count(
                [("res_model", "=", "crm.lead"), ("date_deadline", "<", today)])
        if want("kpi_sgc_visitors"):
            out["kpi_sgc_visitors"] = env["reception.visit"].search_count([("check_in", ">=", D0), ("check_in", "<", D1)])
        if want("kpi_sgc_web_inquiries") and "property.website.inquiry" in env:
            out["kpi_sgc_web_inquiries"] = env["property.website.inquiry"].search_count(
                [("create_date", ">=", D0), ("create_date", "<", D1)])
        if want("kpi_sgc_leads_lost"):
            out["kpi_sgc_leads_lost"] = Lead.search_count([("active", "=", False), ("probability", "=", 0),
                                                           ("date_closed", ">=", D0), ("date_closed", "<", D1)])
        if want("kpi_sgc_pipeline"):
            out["kpi_sgc_pipeline"] = Lead.search_count([("active", "=", True), ("type", "=", "opportunity"),
                                                         ("stage_id.is_won", "=", False)])
        if want("kpi_sgc_units_available"):
            out["kpi_sgc_units_available"] = env["property.details"].search_count([("state", "=", "available")])
        if want("kpi_sgc_walkin_leads"):
            out["kpi_sgc_walkin_leads"] = env["reception.visit"].search_count(
                [("lead_id", "!=", False), ("check_in", ">=", D0), ("check_in", "<", D1)])
        if want("kpi_sgc_paid_out"):
            out["kpi_sgc_paid_out"] = sum(env["account.payment"].search([
                ("payment_type", "=", "outbound"), ("partner_type", "=", "supplier"), ("state", "in", ("in_process", "paid")),
                ("company_id", "in", cids), ("date", ">=", d0), ("date", "<", d1)]).mapped("amount"))
        if want("kpi_sgc_cheques_bounced"):
            out["kpi_sgc_cheques_bounced"] = sum(env["sgc.pdc.cheque"].search([
                ("direction", "=", "inbound"), ("state", "=", "bounced"), ("company_id", "in", cids),
                ("bounce_date", ">=", d0), ("bounce_date", "<", d1)]).mapped("amount"))
        if want("kpi_sgc_unallocated"):
            out["kpi_sgc_unallocated"] = sum(env["account.payment"].search([
                ("payment_type", "=", "inbound"), ("partner_type", "=", "customer"), ("state", "in", ("in_process", "paid")),
                ("company_id", "in", cids), ("is_reconciled", "=", False)]).mapped("amount"))
        if want("kpi_sgc_drafts"):
            out["kpi_sgc_drafts"] = Move.search_count([("move_type", "in", ("out_invoice", "in_invoice")),
                                                       ("state", "=", "draft"), ("company_id", "in", cids)])
        if want("kpi_sgc_leavers"):
            out["kpi_sgc_leavers"] = env["hr.employee"].with_context(active_test=False).search_count(
                [("departure_date", ">=", d0), ("departure_date", "<", d1)])
        if want("kpi_sgc_leave_pending"):
            out["kpi_sgc_leave_pending"] = env["hr.leave"].search_count([("state", "in", ("confirm", "validate1"))])
        if want("kpi_sgc_ready_cash", "kpi_sgc_escrow"):
            # Balance at the end of the window, bank accounts with statements loaded, split by escrow or not.
            AML, ready, escrow = env["account.move.line"], 0.0, 0.0
            for journal, __ in env["account.bank.statement.line"]._read_group(
                    [("company_id", "in", cids)], ["journal_id"], ["date:max"]):
                bal = sum(AML.search([("account_id", "=", journal.default_account_id.id), ("parent_state", "=", "posted"),
                                      ("company_id", "=", journal.company_id.id), ("date", "<", d1)]).mapped("balance"))
                if ESCROW.search(journal.name or ""):
                    escrow += bal
                else:
                    ready += bal
            out["kpi_sgc_ready_cash"], out["kpi_sgc_escrow"] = ready, escrow
        if want("kpi_sgc_commitments"):
            out["kpi_sgc_commitments"] = sum(env["sgc.pdc.cheque"].search([
                ("direction", "=", "outbound"), ("state", "in", ("registered", "deposited")),
                ("company_id", "in", cids)]).mapped("amount")) + sum(Move.search([
                    ("move_type", "=", "in_invoice"), ("state", "=", "posted"), ("amount_residual", ">", 0),
                    ("company_id", "in", cids), ("invoice_date_due", ">=", today),
                    ("invoice_date_due", "<", today + timedelta(days=30))]).mapped("amount_residual"))
        if want("kpi_sgc_forecast"):
            inst = env["sale.contract.installment"].search([
                ("due_date", ">=", today), ("due_date", "<", today + timedelta(days=30)),
                ("state", "not in", ("paid", "cancelled")), ("contract_id.state", "not in", ("cancelled", "refunded"))])
            out["kpi_sgc_forecast"] = sum(i.invoice_id.amount_residual if i.invoice_id else i.amount for i in inst)
        if want("kpi_sgc_negotiation", "kpi_sgc_negotiation_value"):
            deals = Contract.search([("state", "in", ("eoi", "booked", "confirmed", "spa_issued"))])
            out["kpi_sgc_negotiation"], out["kpi_sgc_negotiation_value"] = len(deals), sum(deals.mapped("sale_price"))
        if want("kpi_sgc_collected"):
            out["kpi_sgc_collected"] = sum(env["account.payment"].search([
                ("payment_type", "=", "inbound"), ("partner_type", "=", "customer"), ("state", "in", ("in_process", "paid")),
                ("company_id", "in", cids), ("date", ">=", d0), ("date", "<", d1)]).mapped("amount"))
        if want("kpi_sgc_invoiced"):
            out["kpi_sgc_invoiced"] = sum(Move.search([
                ("move_type", "=", "out_invoice"), ("state", "=", "posted"), ("company_id", "in", cids),
                ("invoice_date", ">=", d0), ("invoice_date", "<", d1)]).mapped("amount_total_signed"))
        if want("kpi_sgc_overdue"):
            out["kpi_sgc_overdue"] = sum(Move.search([
                ("move_type", "=", "out_invoice"), ("state", "=", "posted"), ("amount_residual", ">", 0),
                ("company_id", "in", cids), ("invoice_date_due", "<", today)]).mapped("amount_residual_signed"))
        if want("kpi_sgc_bills_due"):
            out["kpi_sgc_bills_due"] = sum(Move.search([
                ("move_type", "=", "in_invoice"), ("state", "=", "posted"), ("amount_residual", ">", 0),
                ("company_id", "in", cids), ("invoice_date_due", ">=", today),
                ("invoice_date_due", "<", today + timedelta(days=7))]).mapped("amount_residual"))
        if want("kpi_sgc_cheques_due"):
            out["kpi_sgc_cheques_due"] = sum(env["sgc.pdc.cheque"].search([
                ("direction", "=", "inbound"), ("state", "=", "registered"), ("company_id", "in", cids),
                ("cheque_date", ">=", today), ("cheque_date", "<", today + timedelta(days=7))]).mapped("amount"))
        if want("kpi_sgc_cash"):
            # Only bank accounts whose statements are loaded (checked against the bank); payable, cheque and
            # card clearing ledgers would mislead.
            AML, cash = env["account.move.line"], 0.0
            for journal, __ in env["account.bank.statement.line"]._read_group(
                    [("company_id", "in", cids)], ["journal_id"], ["date:max"]):
                cash += sum(AML.search([("account_id", "=", journal.default_account_id.id), ("parent_state", "=", "posted"),
                                        ("company_id", "=", journal.company_id.id)]).mapped("balance"))
            out["kpi_sgc_cash"] = cash
        if want("kpi_sgc_unmatched"):
            out["kpi_sgc_unmatched"] = env["account.bank.statement.line"].search_count(
                [("is_reconciled", "=", False), ("company_id", "in", cids)])
        if want("kpi_sgc_headcount", "kpi_sgc_expiring"):
            emps = env["hr.employee"].search([])
            out["kpi_sgc_headcount"] = len(emps)
            limit = today + timedelta(days=60)
            out["kpi_sgc_expiring"] = sum(
                1 for e in emps for f in ("visa_expire", "work_permit_expiration_date", "contract_date_end")
                if f in e._fields and e[f] and e[f] <= limit)
        if want("kpi_sgc_joiners"):
            out["kpi_sgc_joiners"] = env["hr.employee"].search_count([("create_date", ">=", D0), ("create_date", "<", D1)])
        if want("kpi_sgc_on_leave"):
            out["kpi_sgc_on_leave"] = len(env["hr.leave"].search([
                ("state", "=", "validate"), ("date_from", "<", D1), ("date_to", ">=", D0)]).employee_id)
        if want("kpi_sgc_active_users"):
            out["kpi_sgc_active_users"] = len(env["res.users.log"].search([
                ("create_date", ">=", D0), ("create_date", "<", D1), ("create_uid.share", "=", False)]).create_uid)
        return out

    @api.model
    def _sgc_window(self, today=None):
        """Last week, Monday to Sunday in Dubai, as UTC datetimes: (D0, D1, P0) and the label."""
        today = today or fields.Date.context_today(self)
        d0 = today - timedelta(days=today.weekday() + 7)
        D0 = datetime.combine(d0, time.min) - DUBAI
        D1, P0 = D0 + timedelta(days=7), D0 - timedelta(days=7)
        d1 = d0 + timedelta(days=6)
        label = "%s to %s" % (d0.strftime("%-d %b") if d0.month != d1.month else d0.day, d1.strftime("%-d %b %Y"))
        p0, p1 = d0 - timedelta(days=7), d0 - timedelta(days=1)
        prev_label = "%s to %s" % (p0.strftime("%-d %b") if p0.month != p1.month else p0.day, p1.strftime("%-d %b"))
        return {"D0": D0, "D1": D1, "P0": P0, "week": d0.isocalendar()[1], "label": label,
                "prev_week": p0.isocalendar()[1], "prev_label": prev_label, "today": today.strftime("%-d %b %Y")}

    def _sgc_kpis(self, w):
        """[{name, label, value, prev, change, good, note}] for the KPIs ticked on this digest."""
        self.ensure_one()
        fields_on = [f for f in KPIS if self[f]]
        cur = self._sgc_values(w["D0"], w["D1"], fields_on)
        flows = [f for f in fields_on if not KPIS[f][2]]
        prev = self._sgc_values(w["P0"], w["D0"], flows) if flows else {}
        out = []
        for f in fields_on:
            area, money, snapshot, up_good = KPIS[f]
            v = cur.get(f, 0)
            row = {"name": f, "area": area, "label": self._fields[f].string, "value": short(v, money), "raw": v,
                   "note": NOTES.get(f, ""), "change": "", "good": None, "snapshot": snapshot,
                   "badge": "", "arrow": "", "card": not snapshot or f in CARD_SNAPSHOTS, "up_good": up_good, "attention": snapshot and up_good is False and v > 0, "prev": "", "w_cur": 0, "w_prev": 0}
            if not snapshot:
                p = prev.get(f, 0)
                row["prev"] = short(p, money)
                top = max(abs(v), abs(p)) or 1
                row["w_cur"], row["w_prev"] = (max(round(100 * abs(x) / top), 2 if x else 0) for x in (v, p))
                if v == p:
                    row["change"], row["badge"] = "same as last week", "No change"
                else:
                    pct = " (%+.0f%%)" % ((v - p) / p * 100) if p else ""
                    row["change"] = "%s from %s last week%s" % ("up" if v > p else "down", short(p, money), pct)
                    row["arrow"] = "▲" if v > p else "▼"
                    pc = abs((v - p) / p * 100) if p else 0
                    row["badge"] = ("%.0f%%" if pc >= 10 else "%.1f%%") % pc if p else "+" + short(v, money)
                    row["good"] = None if up_good is None else (v > p) == up_good
            out.append(row)
        return out

    def _sgc_tips(self, user):
        """Next tips for this user: this digest's department plus the tips for everyone; nobody sees a tip twice
        until they have seen them all, then the cycle restarts."""
        n = self.sgc_tips_count
        if n <= 0:
            return self.env["digest.tip"]
        pool = self.env["digest.tip"].sudo().search([("sgc_department", "in", (self.sgc_department or "all", "all"))],
                                                    order="sequence, id")
        fresh = pool.filtered(lambda t: user not in t.user_ids)
        if len(fresh) < n:
            fresh = pool
        return fresh[:n]

    # ------------------------------------------------------------------ render and send
    def _sgc_render(self, user, w=None):
        self.ensure_one()
        w = w or self._sgc_window()
        kpis = self._sgc_kpis(w) if self.sgc_kind == "report" else []
        flows = [k for k in kpis if not k["snapshot"]]
        # The headline figure: the first of HERO this digest shows, else its first weekly KPI.
        hero = next((k for f in HERO for k in flows if k["name"] == f), flows[0] if flows else None)
        sections = [{"title": title, "cards": [k for k in kpis if k["card"] and k["area"] == area and k is not hero]}
                    for area, title in AREAS]
        sections = [sc for sc in sections if sc["cards"]]
        # Position today: what needs attention first, then the rest, each in area order.
        positions = sorted((k for k in kpis if not k["card"]), key=lambda k: not k["attention"])
        tips = self._sgc_tips(user)
        subject = "%s · week %s (%s)" % (self.name, w["week"], w["label"])
        body = self.env["ir.qweb"]._render("sgc_weekly_reports.digest_email", {
            "digest": self, "user": user, "w": w, "kpis": kpis, "hero": hero, "sections": sections, "positions": positions, "tips": tips, "subject": subject,
            "base_url": self.get_base_url()})
        return subject, str(body), tips

    @api.model
    def _sgc_onboarded(self, user):
        """Sending gate: an active internal user who has logged in at least once."""
        return bool(user and user.active and not user.share and
                    self.env["res.users.log"].sudo().search_count([("create_uid", "=", user.id)], limit=1))

    def _action_send(self, update_periodicity=True):
        sgc = self.filtered("sgc_kind")
        if self - sgc:
            super(DigestDigest, self - sgc)._action_send(update_periodicity)
        if not sgc:
            return
        ICP = self.env["ir.config_parameter"].sudo()
        if ICP.get_param(PARAM_ENABLED, "False") != "True":
            _logger.info("Weekly digests: switched off (%s), nothing sent", PARAM_ENABLED)
            return
        # Never slow a Park Group digest down for inactive readers: the onboarding gate already skips them.
        super(DigestDigest, sgc)._action_send(update_periodicity=False)

    def _action_send_to_user(self, user, tips_count=1, consume_tips=True):
        if not self.sgc_kind:
            return super()._action_send_to_user(user, tips_count=tips_count, consume_tips=consume_tips)
        if self.env["ir.config_parameter"].sudo().get_param(PARAM_ENABLED, "False") != "True":
            return False
        if not self._sgc_onboarded(user):
            _logger.info("Weekly digest %s: %s not onboarded yet, skipped", self.id, user.login)
            return False
        Mail = self.env["ir.mail_server"].sudo()
        server = Mail.browse(int(self.env["ir.config_parameter"].sudo().get_param(PARAM_SERVER, "0") or 0)).exists()
        if not server or not user.email:
            _logger.warning("Weekly digest %s: no mail server or no email for %s", self.id, user.login)
            return False
        subject, body, tips = self._sgc_render(user)
        msg = Mail._build_email__(email_from="Park Group Reports <%s>" % (server.from_filter or server.smtp_user),
                                  email_to=[user.email], subject=subject, body=body, subtype="html")
        Mail.send_email(msg, mail_server_id=server.id)
        if consume_tips:
            tips.write({"user_ids": [(4, user.id)]})
        return True

    def action_sgc_preview(self):
        """Build the email for the first recipient (or me) into the Preview tab. Sends nothing."""
        if not self.env.user.has_group("base.group_system"):
            raise UserError(_("Only administrators can build a preview."))
        for digest in self:
            __, body, __ = digest._sgc_render(digest.user_ids[:1] or self.env.user)
            digest.sgc_preview = body
