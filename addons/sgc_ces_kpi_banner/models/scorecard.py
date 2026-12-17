# -*- coding: utf-8 -*-
"""One scorecard per salesperson: monthly KPI targets, frozen monthly
results, and gates passed on consecutive months on target."""
import logging

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .salesperson_kpi import METRICS, METRIC_SELECTION, SNAPSHOT_METRICS, status_for

_logger = logging.getLogger(__name__)
SNAPSHOT_GRACE_DAYS = 7

MANAGER_GROUP = "sgc_ces_kpi_banner.group_ces_kpi_manager"
USER_GROUP = "sgc_ces_kpi_banner.group_ces_kpi_user"

# Starting values for a new scorecard. The manager sets the real numbers.
DEFAULT_TARGETS = {
    "first_contact_24h": 90,
    "meetings_held": 12,
    "site_visits": 6,
    "brokerage_presentations": 2,
    "brokers_onboarded": 2,
    "eoi_count": 3,
    "booking_count": 2,
    "spa_signed_count": 1,
    "broker_spa_count": 1,
    "referral_spa_count": 1,
    "weighted_pipeline": 5000000,
    "stale_leads": 5,
    "collections": 500000,
}
DEFAULT_GATES = [
    ("Gate 1 - First month on target", 1),
    ("Gate 2 - Three months on target", 3),
    ("Gate 3 - Six months on target", 6),
]
STATUS_SELECTION = [("met", "Met"), ("missed", "Missed"), ("na", "Nothing to measure")]


def month_bounds(day):
    start = day.replace(day=1)
    return start, start + relativedelta(months=1, days=-1)


def format_value(unit, value, currency):
    if value is None:
        return _("n/a")
    if unit == "percent":
        return "%d%%" % round(value)
    if unit == "currency":
        return "%s %s" % (currency.name, "{:,.0f}".format(value))
    return "{:,.0f}".format(value)


class SalespersonScorecard(models.Model):
    _name = "sgc.salesperson.scorecard"
    _description = "Salesperson KPI scorecard"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _rec_name = "user_id"
    _order = "user_id"

    user_id = fields.Many2one(
        "res.users", string="Salesperson", required=True, index=True, tracking=True,
        context={"active_test": False}, domain=[("share", "=", False)],
        help="The RM. KPIs count the CRM leads where this user is the Salesperson.")
    manager_user_id = fields.Many2one(
        "res.users", string="Manager", tracking=True,
        domain=lambda self: [("all_group_ids", "in", self.env.ref(MANAGER_GROUP).ids)],
        help="A Sales manager (Salesperson KPI). Reviews the gates and gets a To-Do when a gate is ready.")
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    start_date = fields.Date(
        default=fields.Date.context_today, required=True,
        help="Months that end before this date are not scored.")
    active = fields.Boolean(default=True)
    note = fields.Text(groups=MANAGER_GROUP)
    target_ids = fields.One2many("sgc.salesperson.kpi.target", "scorecard_id", string="Monthly targets")
    gate_ids = fields.One2many("sgc.salesperson.gate", "scorecard_id", string="Gates")
    result_ids = fields.One2many("sgc.salesperson.kpi.result", "scorecard_id", string="Monthly results")
    kpis_met_label = fields.Char(string="KPIs met this month", compute="_compute_kpis_met_label")
    months_on_target = fields.Integer(
        compute="_compute_months_on_target", store=True,
        help="Closed months in a row, up to the last closed month, with every KPI met.")
    gates_passed = fields.Integer(compute="_compute_gates_passed")

    _user_unique = models.Constraint("unique(user_id)", "This salesperson already has a scorecard.")

    @api.constrains("manager_user_id")
    def _check_manager_group(self):
        for card in self:
            if card.manager_user_id and not card.manager_user_id.has_group(MANAGER_GROUP):
                raise ValidationError(_(
                    "%s is not a Sales manager for Salesperson KPIs, so they could not review the gates.",
                    card.manager_user_id.name))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            # The form sends an empty list for an untouched x2many, so test the value, not the key.
            if not vals.get("target_ids"):
                vals["target_ids"] = [
                    (0, 0, {"metric_code": code, "target": target, "sequence": index})
                    for index, (code, target) in enumerate(DEFAULT_TARGETS.items())]
            if not vals.get("gate_ids"):
                vals["gate_ids"] = [
                    (0, 0, {"name": name, "months_required": months, "sequence": index})
                    for index, (name, months) in enumerate(DEFAULT_GATES)]
        return super().create(vals_list)

    def write(self, vals):
        result = super().write(vals)
        if vals.get("manager_user_id"):
            self.gate_ids._request_review()  # gates that got ready with no manager set
        return result

    def _compute_kpis_met_label(self):
        for card in self:
            measured = card.target_ids.filtered(lambda t: t.status != "na")
            met = measured.filtered(lambda t: t.status == "met")
            card.kpis_met_label = "%d / %d" % (len(met), len(measured))

    @api.depends("result_ids.status", "result_ids.month")
    def _compute_months_on_target(self):
        for card in self:
            statuses = {}
            for result in card.result_ids:
                statuses.setdefault(result.month, set()).add(result.status)
            # On target: nothing missed, and at least one KPI actually met.
            on_target = {month: "missed" not in s and "met" in s for month, s in statuses.items()}
            streak, month = 0, max(on_target) if on_target else None
            while month in on_target and on_target[month]:
                streak += 1
                month -= relativedelta(months=1)
            card.months_on_target = streak

    def _compute_gates_passed(self):
        for card in self:
            card.gates_passed = len(card.gate_ids.filtered(lambda g: g.state == "passed"))

    # -- month close ---------------------------------------------------------
    def _close_month(self, month_start):
        """Freeze one month's results. A month already closed is left as is.

        Pipeline and stale leads are today's state, so they are only taken
        while the month has just ended; a month closed late scores them 'na'.
        """
        start, end = month_bounds(month_start)
        late = fields.Date.context_today(self) > end + relativedelta(days=SNAPSHOT_GRACE_DAYS)
        KPI = self.env["sgc.salesperson.kpi"]
        Result = self.env["sgc.salesperson.kpi.result"].sudo()
        for card in self:
            if card.start_date > end or Result.search_count(
                    [("scorecard_id", "=", card.id), ("month", "=", start)]):
                continue
            vals = []
            for target in card.target_ids:
                actual = (None if late and target.metric_code in SNAPSHOT_METRICS
                          else KPI._measure(card.user_id, target.metric_code, start, end))
                vals.append({
                    "scorecard_id": card.id,
                    "month": start,
                    "metric_code": target.metric_code,
                    "sequence": target.sequence,
                    "target": target.target,
                    "actual": actual or 0.0,
                    "status": status_for(target.metric_code, target.target, actual),
                })
            Result.create(vals)
        self.gate_ids._request_review()

    def _close_finished_months(self):
        """Close every finished month not closed yet, from the start date on.

        A month is finished two days after it ends, so a lead given on the
        last evening still has its 24 hours for first contact. One scorecard
        failing does not stop the others.
        """
        last = (fields.Date.context_today(self) - relativedelta(days=2)).replace(day=1) - relativedelta(months=1)
        for card in self:
            month = card.start_date.replace(day=1)
            try:
                with self.env.cr.savepoint():
                    while month <= last:
                        card._close_month(month)
                        month += relativedelta(months=1)
            except Exception:
                _logger.exception("Salesperson KPI: closing %s failed for scorecard %s", month, card.id)

    @api.model
    def _cron_close_last_month(self):
        self.search([])._close_finished_months()

    def action_close_finished_months(self):
        self._check_manager()
        self._close_finished_months()

    def _check_manager(self):
        if not self.env.user.has_group(MANAGER_GROUP):
            raise AccessError(_("Only a Salesperson KPI manager can do this."))

    # -- banner --------------------------------------------------------------
    @api.model
    def get_my_banner(self):
        """Current month KPIs and gates of the logged-in salesperson, or {}."""
        enabled = self.env["ir.config_parameter"].sudo().get_param("sgc_ces_kpi_banner.banner_enabled")
        if enabled in (False, "False", "0") or not self.env.user.has_group(USER_GROUP):
            return {}
        card = self.search([("user_id", "=", self.env.uid)], limit=1)
        if not card:
            return {}
        return {
            "month": fields.Date.context_today(self).strftime("%B %Y"),
            "kpis_met": card.kpis_met_label,
            "months_on_target": card.months_on_target,
            "kpis": [{
                "id": target.id,
                "label": dict(METRIC_SELECTION)[target.metric_code],
                "actual": target.actual_display,
                "target": target.target_display,
                "status": target.status,
            } for target in card.target_ids],
            "gates": [{
                "id": gate.id,
                "name": gate.name,
                "months_required": gate.months_required,
                "months_on_target": min(card.months_on_target, gate.months_required),
                "state": gate.state,
                "ready": gate.ready,
            } for gate in card.gate_ids],
        }


class SalespersonKpiTarget(models.Model):
    _name = "sgc.salesperson.kpi.target"
    _description = "Salesperson monthly KPI target"
    _order = "scorecard_id, sequence, id"

    scorecard_id = fields.Many2one("sgc.salesperson.scorecard", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    metric_code = fields.Selection(METRIC_SELECTION, string="KPI", required=True)
    target = fields.Float(
        string="Monthly target", required=True, digits=(16, 2),
        help="At least this much each month; for Stale leads, at most this many.")
    target_display = fields.Char(string="Target", compute="_compute_live")
    actual_display = fields.Char(string="This month", compute="_compute_live")
    achievement = fields.Float(string="Achieved %", compute="_compute_live")
    status = fields.Selection(STATUS_SELECTION, compute="_compute_live")

    _scorecard_metric_unique = models.Constraint(
        "unique(scorecard_id, metric_code)", "Each KPI can have one target per scorecard.")

    def _compute_live(self):
        start, end = month_bounds(fields.Date.context_today(self))
        KPI = self.env["sgc.salesperson.kpi"]
        for target in self:
            unit, higher_is_better = METRICS[target.metric_code][1:] if target.metric_code else ("count", True)
            currency = target.scorecard_id.currency_id
            actual = (KPI._measure(target.scorecard_id.user_id, target.metric_code, start, end)
                      if target.metric_code and target.scorecard_id.user_id else None)
            target.target_display = format_value(unit, target.target, currency)
            target.actual_display = format_value(unit, actual, currency)
            target.status = status_for(target.metric_code, target.target, actual) if target.metric_code else "na"
            if actual is None:
                target.achievement = 0.0
            elif higher_is_better:
                target.achievement = 100.0 * actual / target.target if target.target else 100.0
            else:
                target.achievement = 100.0 if actual <= target.target else 100.0 * target.target / actual


class SalespersonKpiResult(models.Model):
    _name = "sgc.salesperson.kpi.result"
    _description = "Salesperson KPI result for a closed month"
    _order = "month desc, scorecard_id, sequence"

    scorecard_id = fields.Many2one("sgc.salesperson.scorecard", required=True, ondelete="cascade", index=True)
    user_id = fields.Many2one(related="scorecard_id.user_id", store=True, string="Salesperson")
    company_id = fields.Many2one(related="scorecard_id.company_id", store=True)
    month = fields.Date(required=True, index=True, help="First day of the month.")
    sequence = fields.Integer()
    metric_code = fields.Selection(METRIC_SELECTION, string="KPI", required=True)
    target = fields.Float(digits=(16, 2))
    actual = fields.Float(digits=(16, 2))
    status = fields.Selection(STATUS_SELECTION, required=True)

    _month_metric_unique = models.Constraint(
        "unique(scorecard_id, month, metric_code)", "A month is closed once per KPI.")


class SalespersonGate(models.Model):
    _name = "sgc.salesperson.gate"
    _description = "Salesperson gate"
    _order = "scorecard_id, sequence, id"

    scorecard_id = fields.Many2one("sgc.salesperson.scorecard", required=True, ondelete="cascade", index=True)
    user_id = fields.Many2one(related="scorecard_id.user_id", store=True, string="Salesperson")
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True)
    months_required = fields.Integer(
        default=1, required=True, help="Closed months in a row with every KPI met.")
    months_on_target = fields.Integer(related="scorecard_id.months_on_target")
    ready = fields.Boolean(
        compute="_compute_ready", store=True,
        help="Open, and the salesperson has been on target long enough.")
    state = fields.Selection(
        [("open", "Open"), ("passed", "Passed"), ("failed", "Failed")],
        default="open", required=True)
    review_requested = fields.Boolean(copy=False)
    review_activity_id = fields.Many2one("mail.activity", copy=False, readonly=True)
    decided_by_id = fields.Many2one("res.users", readonly=True, copy=False)
    decided_on = fields.Date(readonly=True, copy=False)
    note = fields.Text(string="Manager note", groups=MANAGER_GROUP)

    _months_positive = models.Constraint("CHECK(months_required > 0)", "A gate needs at least one month.")

    @api.depends("state", "months_required", "scorecard_id.months_on_target")
    def _compute_ready(self):
        for gate in self:
            gate.ready = gate.state == "open" and gate.months_on_target >= gate.months_required

    def _decide(self, state):
        self.scorecard_id._check_manager()
        self.write({"state": state, "decided_by_id": self.env.uid, "decided_on": fields.Date.context_today(self)})
        for gate in self.filtered("review_activity_id"):
            gate.review_activity_id.action_feedback(
                feedback=_("%(gate)s: %(state)s", gate=gate.name, state=state))

    def action_pass(self):
        self._decide("passed")

    def action_fail(self):
        self._decide("failed")

    def action_reopen(self):
        self.scorecard_id._check_manager()
        self.write({"state": "open", "decided_by_id": False, "decided_on": False, "review_requested": False})

    def _request_review(self):
        """A To-Do for the manager each time a gate becomes ready."""
        # A broken run makes the gate unready; it asks again when ready again.
        self.filtered(lambda g: not g.ready and g.review_requested).review_requested = False
        for gate in self.filtered(lambda g: g.ready and not g.review_requested):
            card = gate.scorecard_id
            if not card.manager_user_id:
                continue  # asked once a manager is set and the next month closes
            gate.review_activity_id = card.activity_schedule(
                "sgc_ces_kpi_banner.mail_activity_type_ces_gate_review",
                user_id=card.manager_user_id.id,
                summary=_("%(gate)s is ready for %(rm)s", gate=gate.name, rm=card.user_id.name))
            gate.review_requested = True
