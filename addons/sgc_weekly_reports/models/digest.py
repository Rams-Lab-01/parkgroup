"""Park Group weekly digests: the native digest.digest, with Park Group KPIs, a branded email and an AI line per KPI.

Each digest record (Settings > Technical > Digest Emails, or Employees > Weekly Digests) picks its KPIs with the
native checkboxes and its recipients with the native Recipients field. Park Group digests (sgc_kind set) render
their own template, compare last week (Monday to Sunday, Dubai time) with the week before, and send through the
configured mail server directly, only when the master switch is on and only to users who have logged in.
"""
import json
import logging
import re
from datetime import datetime, time, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .figures import numbers_in, supported

_logger = logging.getLogger(__name__)

PARAM_ENABLED = "sgc_weekly_reports.enabled"
PARAM_SERVER = "sgc_weekly_reports.mail_server_id"
AGENT_NAME = "PARK Weekly Report Writer"
DUBAI = timedelta(hours=4)
DEPARTMENTS = [("all", "Everyone"), ("sales", "Sales"), ("finance", "Finance"), ("marketing", "Marketing"),
               ("hr", "HR"), ("admin", "Admin and reception"), ("management", "Management")]

# field -> (money, snapshot, up_is_good). Snapshot KPIs are a position today (no week-on-week change).
KPIS = {
    "kpi_sgc_new_leads": (False, False, True),
    "kpi_sgc_eois": (False, False, True),
    "kpi_sgc_bookings": (False, False, True),
    "kpi_sgc_spa_signed": (False, False, True),
    "kpi_sgc_spa_value": (True, False, True),
    "kpi_sgc_leads_waiting": (False, True, False),
    "kpi_sgc_followups_overdue": (False, True, False),
    "kpi_sgc_visitors": (False, False, True),
    "kpi_sgc_leads_no_source": (False, False, False),
    "kpi_sgc_web_inquiries": (False, False, True),
    "kpi_sgc_collected": (True, False, True),
    "kpi_sgc_invoiced": (True, False, True),
    "kpi_sgc_overdue": (True, True, False),
    "kpi_sgc_cash": (True, True, True),
    "kpi_sgc_bills_due": (True, True, False),
    "kpi_sgc_cheques_due": (True, True, True),
    "kpi_sgc_unmatched": (False, True, False),
    "kpi_sgc_headcount": (False, True, True),
    "kpi_sgc_joiners": (False, False, True),
    "kpi_sgc_on_leave": (False, False, False),
    "kpi_sgc_expiring": (False, True, False),
    "kpi_sgc_active_users": (False, False, True),
}
NOTES = {  # the small line under a snapshot KPI
    "kpi_sgc_leads_waiting": "new leads not called after 24 hours",
    "kpi_sgc_followups_overdue": "follow-ups past their date",
    "kpi_sgc_overdue": "customer invoices past due",
    "kpi_sgc_cash": "bank accounts with statements loaded",
    "kpi_sgc_bills_due": "supplier bills due in the next 7 days",
    "kpi_sgc_cheques_due": "customer cheques maturing in the next 7 days",
    "kpi_sgc_unmatched": "bank statement lines not yet matched",
    "kpi_sgc_headcount": "employees today",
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
                                help="Set: rendered with the Park Group email, weekly figures and AI lines. "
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
    kpi_sgc_spa_signed = fields.Boolean("SPAs signed")
    kpi_sgc_spa_signed_value = fields.Integer(compute="_compute_sgc_values")
    kpi_sgc_spa_value = fields.Boolean("SPA value")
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
        return {"D0": D0, "D1": D1, "P0": P0, "week": d0.isocalendar()[1], "label": label}

    def _sgc_kpis(self, w):
        """[{name, label, value, prev, change, good, note}] for the KPIs ticked on this digest."""
        self.ensure_one()
        fields_on = [f for f in KPIS if self[f]]
        cur = self._sgc_values(w["D0"], w["D1"], fields_on)
        flows = [f for f in fields_on if not KPIS[f][1]]
        prev = self._sgc_values(w["P0"], w["D0"], flows) if flows else {}
        out = []
        for f in fields_on:
            money, snapshot, up_good = KPIS[f]
            v = cur.get(f, 0)
            row = {"name": f, "label": self._fields[f].string, "value": short(v, money), "raw": v,
                   "note": NOTES.get(f, ""), "change": "", "good": None, "summary": ""}
            if not snapshot:
                p = prev.get(f, 0)
                row["prev"] = short(p, money)
                if v == p:
                    row["change"] = "same as last week"
                else:
                    pct = " (%+.0f%%)" % ((v - p) / p * 100) if p else ""
                    row["change"] = "%s from %s last week%s" % ("up" if v > p else "down", short(p, money), pct)
                    row["good"] = (v > p) == up_good
            out.append(row)
        return out

    # ------------------------------------------------------------------ AI
    @api.model
    def _sgc_writer(self):
        Agent = self.env["eh.ai.agent"].sudo().with_context(active_test=False)
        agent = Agent.search([("name", "=", AGENT_NAME)], limit=1)
        if agent:
            return agent if agent.active else None
        model = Agent.search([("name", "=", "PARK Reports & KPIs")], limit=1).chat_model_id or \
            self.env["eh.ai.model"].sudo().search([("kind", "=", "chat")], limit=1)
        if not model:
            return None
        return Agent.create({
            "name": AGENT_NAME, "chat_model_id": model.id, "response_style": "precise", "max_output_tokens": 1500,
            "subtitle": "Writes the one-line KPI summaries of the weekly digests",
            "system_prompt": "You write one-line summaries of business KPIs for Park Group's weekly digests. Use only "
                             "the figures given, copied exactly with the same unit, in digits. Never calculate, "
                             "estimate or invent a figure, a name or a date. Short plain sentences, no jargon, no "
                             "emojis, no exclamation marks. Reply with JSON only."})

    def _sgc_summaries(self, kpis, w):
        """One checked sentence per KPI: {name: sentence}. A sentence with a figure not in the KPI lines is dropped."""
        agent = self._sgc_writer()
        if not agent or not kpis:
            return {}
        lines = ["%s: %s" % (k["label"], ", ".join(x for x in (k["value"], k["change"], k["note"]) if x)) for k in kpis]
        allowed = set(numbers_in("\n".join(lines))) | {float(w["week"])}
        for k in kpis:
            allowed.add(float(k["raw"]))
        prompt = ("Weekly digest for Park Group, a Dubai real estate developer, week %s (%s). For each KPI below write "
                  "one sentence of at most 16 words saying what it means for the business this week and, where it "
                  "helps, what to do next. 'up/down from X last week' means X was last week's figure. Reply as JSON "
                  "{\"<key>\": \"sentence\"} using these keys: %s.\n\n%s"
                  % (w["week"], w["label"], ", ".join(k["name"] for k in kpis),
                     "\n".join("%s = %s" % (k["name"], line) for k, line in zip(kpis, lines))))
        for attempt in (1, 2):
            try:
                data = json.loads(re.search(r"\{.*\}", agent.generate_response(prompt)["text"], re.S).group(0))
                break
            except Exception:  # after a retry the digest goes out with the figures only
                _logger.warning("Weekly digest: AI summary failed (attempt %s)", attempt, exc_info=True)
        else:
            return {}
        return {k: str(s).strip() for k, s in data.items() if s and supported(str(s), allowed)}

    # ------------------------------------------------------------------ tips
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
        ai = self._sgc_summaries(kpis, w) if kpis else {}
        for k in kpis:
            k["summary"] = ai.get(k["name"], "")
        tips = self._sgc_tips(user)
        subject = "%s · week %s (%s)" % (self.name, w["week"], w["label"])
        body = self.env["ir.qweb"]._render("sgc_weekly_reports.digest_email", {
            "digest": self, "user": user, "w": w, "kpis": kpis, "tips": tips, "subject": subject,
            "ai_used": bool(ai), "base_url": self.get_base_url()})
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
