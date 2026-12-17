# -*- coding: utf-8 -*-
"""How each salesperson KPI is measured.

Every KPI is counted on the CRM leads where the RM is the Salesperson
(crm.lead.user_id), whoever keyed the entry. Contract KPIs and collections
follow sale.contract.lead_id; they read 0 when the property modules that add
those fields are not installed.
"""
from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models

# code: (label, unit, higher_is_better)
METRICS = {
    "first_contact_24h": ("First contact within 24h", "percent", True),
    "meetings_held": ("Meetings held", "count", True),
    "site_visits": ("Site visits", "count", True),
    "brokerage_presentations": ("Presentations to the brokerage", "count", True),
    "brokers_onboarded": ("Brokers onboarded", "count", True),
    "eoi_count": ("EOIs", "count", True),
    "booking_count": ("Reservations (bookings)", "count", True),
    "spa_signed_count": ("SPAs signed", "count", True),
    "broker_spa_count": ("SPAs signed through brokers", "count", True),
    "referral_spa_count": ("SPAs signed from referrals", "count", True),
    "weighted_pipeline": ("Weighted pipeline", "currency", True),
    "stale_leads": ("Stale leads", "count", False),
    "collections": ("Collections", "currency", True),
}
METRIC_SELECTION = [(code, spec[0]) for code, spec in METRICS.items()]
# The state on the day measured, not activity inside the month.
SNAPSHOT_METRICS = ("weighted_pipeline", "stale_leads")

ACTIVITY_TYPES = {
    "meetings_held": "mail.mail_activity_data_meeting",
    "site_visits": "sgc_ces_kpi_banner.activity_type_site_visit",
    "brokerage_presentations": "sgc_ces_kpi_banner.activity_type_brokerage_presentation",
}
# eoi_date defaults to the day a contract is created, so an EOI also needs
# an EOI amount. A refunded EOI still counts as an EOI taken.
CONTRACT_KPIS = {
    "eoi_count": ("eoi_date", [("eoi_amount", ">", 0), ("state", "!=", "cancelled")]),
    "booking_count": ("booking_date", [("state", "not in", ("cancelled", "refunded"))]),
    "spa_signed_count": ("spa_signed_date", [("state", "not in", ("cancelled", "refunded"))]),
}
# Signed SPAs split by where the deal came from: an outside broker on the
# contract's commission lines, or a lead marked as a referral.
DEAL_ORIGIN_KPIS = {"broker_spa_count": "broker", "referral_spa_count": "referral"}
REFERRAL_SOURCE = "referral"   # matched in the lead's Source name
# A logged touch: a done activity, or a message sent from the chatter.
TOUCH_SQL = """(m.mail_activity_type_id IS NOT NULL
                OR (m.message_type = 'comment' AND m.subtype_id = %(comment)s))"""


def status_for(metric_code, target, actual):
    """'met' or 'missed', or 'na' when there was nothing to measure."""
    if actual is None:
        return "na"
    higher_is_better = METRICS[metric_code][2]
    return "met" if (actual >= target if higher_is_better else actual <= target) else "missed"


class SalespersonKpi(models.AbstractModel):
    _name = "sgc.salesperson.kpi"
    _description = "Salesperson KPI measurement"

    @api.model
    def _measure(self, user, metric_code, date_from, date_to):
        """Value of one KPI for ``user`` between two dates, both included,
        in the RM's time zone.

        None means there was nothing to measure (first contact with no new
        lead in the period).
        """
        if metric_code not in METRICS:
            raise ValueError("Unknown salesperson KPI %r" % metric_code)
        if metric_code in CONTRACT_KPIS:
            return self._contracts(user, metric_code, date_from, date_to)
        if metric_code in DEAL_ORIGIN_KPIS:
            return self._won_deals(user, DEAL_ORIGIN_KPIS[metric_code], date_from, date_to)
        if metric_code == "brokers_onboarded":
            return self._kpi_brokers_onboarded(user, date_from, date_to)
        if metric_code == "collections":
            return self._kpi_collections(user, date_from, date_to)
        start, end = self._utc_bounds(user, date_from, date_to)
        if metric_code in ACTIVITY_TYPES:
            return self._done_activities(user, ACTIVITY_TYPES[metric_code], start, end)
        return getattr(self, "_kpi_" + metric_code)(user, start, end)

    # -- helpers -------------------------------------------------------------
    def _utc_bounds(self, user, date_from, date_to):
        tz = pytz.timezone(user.tz or self.env.company.partner_id.tz or "UTC")

        def to_utc(day):
            return tz.localize(datetime.combine(day, time.min)).astimezone(pytz.utc).replace(tzinfo=None)
        return to_utc(date_from), to_utc(date_to + timedelta(days=1))

    def _lead_ids(self, user):
        return self.env["crm.lead"].sudo().with_context(active_test=False).search(
            [("user_id", "=", user.id)]).ids

    def _open_leads(self, user):
        return self.env["crm.lead"].sudo().search([
            ("user_id", "=", user.id),
            ("stage_id.is_won", "=", False),
        ])

    def _contract_model(self, *needed):
        Contract = self.env.get("sale.contract")
        if Contract is None or not all(name in Contract._fields for name in ("lead_id", *needed)):
            return None
        return Contract.sudo()

    def _done_activities(self, user, xmlid, start, end):
        activity_type = self.env.ref(xmlid, raise_if_not_found=False)
        lead_ids = self._lead_ids(user)
        if not activity_type or not lead_ids:
            return 0
        # Marking an activity done posts a chatter message carrying its type.
        return self.env["mail.message"].sudo().search_count([
            ("model", "=", "crm.lead"),
            ("res_id", "in", lead_ids),
            ("mail_activity_type_id", "=", activity_type.id),
            ("date", ">=", start),
            ("date", "<", end),
        ])

    def _contracts(self, user, metric_code, date_from, date_to):
        date_field, extra = CONTRACT_KPIS[metric_code]
        Contract = self._contract_model(date_field, *(term[0] for term in extra))
        if Contract is None:
            return 0
        return Contract.search_count([
            ("lead_id.user_id", "=", user.id),
            (date_field, ">=", date_from),
            (date_field, "<=", date_to),
        ] + extra)

    def _won_deals(self, user, origin, date_from, date_to):
        """Won CRM deals (Won = SPA signed) of this RM closed in the period
        with the given Deal source; read from the deal, so a deal counts
        even when no contract is linked to it."""
        start, end = self._utc_bounds(user, date_from, date_to)
        return self.env["crm.lead"].sudo().search_count([
            ("user_id", "=", user.id),
            ("stage_id.is_won", "=", True),
            ("deal_origin", "=", origin),
            ("date_closed", ">=", start),
            ("date_closed", "<", end),
        ])

    # -- KPIs ----------------------------------------------------------------
    def _kpi_brokers_onboarded(self, user, date_from, date_to):
        """Brokers registered in the period with this RM as their onboarding
        salesperson (the agreement starts on the day of approval)."""
        App = self.env.get("sgc.broker.application")
        if App is None or not all(f in App._fields for f in ("onboarding_user_id", "agreement_start")):
            return 0
        return App.sudo().search_count([
            ("onboarding_user_id", "=", user.id),
            ("state", "=", "approved"),
            ("agreement_start", ">=", date_from),
            ("agreement_start", "<=", date_to),
        ])

    def _kpi_first_contact_24h(self, user, start, end):
        """Share of the leads given to the RM in the period (assignment date,
        else creation) that got a logged touch within 24 hours of that."""
        self.env.cr.execute("""
            SELECT count(*),
                   count(*) FILTER (WHERE EXISTS (
                       SELECT 1 FROM mail_message m
                        WHERE m.model = 'crm.lead' AND m.res_id = l.id
                          AND m.date <= COALESCE(l.date_open, l.create_date) + interval '24 hours'
                          AND """ + TOUCH_SQL + """))
              FROM crm_lead l
             WHERE l.user_id = %(user)s
               AND COALESCE(l.date_open, l.create_date) >= %(start)s
               AND COALESCE(l.date_open, l.create_date) < %(end)s
        """, {"user": user.id, "start": start, "end": end,
              "comment": self.env.ref("mail.mt_comment").id})
        total, touched = self.env.cr.fetchone()
        return 100.0 * touched / total if total else None

    def _kpi_weighted_pipeline(self, user, start, end):
        leads = self._open_leads(user).filtered(lambda lead: lead.type == "opportunity")
        return sum(lead.expected_revenue * lead.probability / 100.0 for lead in leads)

    def _kpi_stale_leads(self, user, start, end):
        """Open leads with no stage move and no logged touch in the last N days
        (setting ``sgc_ces_kpi_banner.stale_days``, default 14)."""
        leads = self._open_leads(user)
        if not leads:
            return 0
        days = max(1, int(self.env["ir.config_parameter"].sudo().get_param(
            "sgc_ces_kpi_banner.stale_days") or 14))
        cutoff = fields.Datetime.now() - timedelta(days=days)
        self.env.cr.execute("""
            SELECT count(*) FROM crm_lead l
             WHERE l.id IN %(ids)s
               AND COALESCE(l.date_last_stage_update, l.create_date) < %(cutoff)s
               AND NOT EXISTS (SELECT 1 FROM mail_message m
                                WHERE m.model = 'crm.lead' AND m.res_id = l.id
                                  AND m.date >= %(cutoff)s
                                  AND """ + TOUCH_SQL + ")",
                            {"ids": tuple(leads.ids), "cutoff": cutoff,
                             "comment": self.env.ref("mail.mt_comment").id})
        return self.env.cr.fetchone()[0]

    def _kpi_collections(self, user, date_from, date_to):
        """Money received in the period on the price invoices of the RM's
        contracts: settled by a payment or a bank statement line. Fee
        invoices (DLD, Oqood, admin) are left out."""
        Contract = self._contract_model("invoice_ids")
        if Contract is None:
            return 0
        contracts = Contract.search([("lead_id.user_id", "=", user.id)])
        invoices = contracts.invoice_ids.filtered(lambda move: move.move_type == "out_invoice")
        if hasattr(Contract, "_sgc_is_fee_move"):
            invoices = invoices.filtered(lambda move: not Contract._sgc_is_fee_move(move))
        if not invoices:
            return 0
        self.env.cr.execute("""
            SELECT COALESCE(SUM(p.amount), 0)
              FROM account_partial_reconcile p
              JOIN account_move_line dl ON dl.id = p.debit_move_id
              JOIN account_move_line cl ON cl.id = p.credit_move_id
              JOIN account_move pay ON pay.id = cl.move_id
             WHERE dl.move_id IN %s
               AND pay.state = 'posted'
               AND (pay.origin_payment_id IS NOT NULL OR pay.statement_line_id IS NOT NULL)
               AND p.max_date >= %s AND p.max_date <= %s
        """, (tuple(invoices.ids), date_from, date_to))
        return float(self.env.cr.fetchone()[0])
