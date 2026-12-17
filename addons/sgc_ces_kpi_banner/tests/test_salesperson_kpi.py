# -*- coding: utf-8 -*-
from datetime import date, timedelta

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from ..models.salesperson_kpi import METRICS, status_for
from ..models.scorecard import DEFAULT_GATES, DEFAULT_TARGETS, month_bounds

USER = "base.group_user,sgc_ces_kpi_banner.group_ces_kpi_user"
MANAGER = "base.group_user,sales_team.group_sale_salesman_all_leads,sgc_ces_kpi_banner.group_ces_kpi_manager"


@tagged("post_install", "-at_install")
class TestSalespersonKpi(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.rm = new_test_user(cls.env, login="kpi_rm", groups=USER, tz="UTC")
        cls.other_rm = new_test_user(cls.env, login="kpi_rm2", groups=USER, tz="UTC")
        cls.manager = new_test_user(cls.env, login="kpi_manager", groups=MANAGER)
        cls.lead = cls.env["crm.lead"].create({
            "name": "KPI test lead", "type": "opportunity", "user_id": cls.rm.id,
            "expected_revenue": 1000000, "probability": 50,
        })
        cls.KPI = cls.env["sgc.salesperson.kpi"]
        cls.Card = cls.env["sgc.salesperson.scorecard"]
        cls.start, cls.end = month_bounds(fields.Date.today())

    def measure(self, code, user=None):
        return self.KPI._measure(user or self.rm, code, self.start, self.end)

    def test_new_scorecard_has_every_kpi_and_three_gates(self):
        card = self.Card.create({"user_id": self.rm.id})
        self.assertEqual(set(card.target_ids.mapped("metric_code")), set(DEFAULT_TARGETS))
        self.assertEqual(len(card.gate_ids), len(DEFAULT_GATES))

    def test_every_kpi_has_a_default_target(self):
        self.assertEqual(list(DEFAULT_TARGETS), list(METRICS))

    def test_origin_kpis_count_nothing_without_deals(self):
        for code in ("brokers_onboarded", "broker_spa_count", "referral_spa_count"):
            self.assertEqual(self.measure(code), 0, code)

    def test_won_deals_count_by_deal_source(self):
        won = self.env["crm.stage"].search([("is_won", "=", True)], limit=1)
        broker = self.env["res.partner"].create({"name": "KPI test brokerage", "is_company": True})
        Lead = self.env["crm.lead"]
        deals = Lead.create([
            {"name": "via broker", "type": "opportunity", "user_id": self.rm.id, "broker_partner_id": broker.id},
            {"name": "via referral", "type": "opportunity", "user_id": self.rm.id, "referred": "A buyer"},
            {"name": "direct", "type": "opportunity", "user_id": self.rm.id},
        ])
        self.assertEqual(deals.mapped("deal_origin"), ["broker", "referral", "direct"])
        self.assertEqual(self.measure("broker_spa_count"), 0)   # not won yet
        deals.write({"stage_id": won.id})
        self.assertEqual(self.measure("broker_spa_count"), 1)
        self.assertEqual(self.measure("referral_spa_count"), 1)
        self.assertEqual(self.measure("broker_spa_count", self.other_rm), 0)

    def test_referred_by_follows_the_broker(self):
        Partner = self.env["res.partner"]
        first, second = Partner.create([{"name": "Broker One", "is_company": True},
                                        {"name": "Broker Two", "is_company": True}])
        deal = self.env["crm.lead"].create({"name": "d", "type": "opportunity", "broker_partner_id": first.id})
        self.assertEqual(deal.referred, "Broker One")
        deal.broker_partner_id = second
        self.assertEqual(deal.referred, "Broker Two", "an untouched Referred By follows the broker")
        deal.referred = "A friend"
        deal.broker_partner_id = first
        self.assertEqual(deal.referred, "A friend", "a typed name is kept")

    def test_scorecard_from_the_form_gets_the_defaults(self):
        # The web client sends empty x2many lists for an untouched one2many.
        card = self.Card.create({"user_id": self.rm.id, "target_ids": [], "gate_ids": []})
        self.assertEqual(len(card.target_ids), len(DEFAULT_TARGETS))
        self.assertEqual(len(card.gate_ids), len(DEFAULT_GATES))

    def test_done_activity_counts_for_the_lead_salesperson(self):
        # Keyed by someone else (the manager), credited to the RM on the lead.
        activity = self.lead.with_user(self.manager).activity_schedule(
            "sgc_ces_kpi_banner.activity_type_site_visit", user_id=self.manager.id)
        self.assertEqual(self.measure("site_visits"), 0, "an open activity is not a visit")
        activity.with_user(self.manager).action_feedback(feedback="Visited the show unit")
        self.assertEqual(self.measure("site_visits"), 1)
        self.assertEqual(self.measure("meetings_held"), 0)
        self.assertEqual(self.measure("site_visits", self.other_rm), 0)

    def test_first_contact_within_24h(self):
        untouched = self.env["crm.lead"].create({"name": "No touch", "user_id": self.rm.id})
        self.assertEqual(self.measure("first_contact_24h"), 0)
        self.lead.message_post(body="Called the client", message_type="comment",
                               subtype_xmlid="mail.mt_comment")
        self.assertEqual(self.measure("first_contact_24h"), 50)
        untouched.message_post(body="Internal note only", subtype_xmlid="mail.mt_note")
        self.assertEqual(self.measure("first_contact_24h"), 50, "a note is not a contact")
        self.assertIsNone(self.measure("first_contact_24h", self.other_rm), "no lead, nothing to measure")

    def test_first_contact_clock_starts_at_assignment(self):
        lead = self.env["crm.lead"].create({"name": "Assigned late", "user_id": self.rm.id})
        long_ago = fields.Datetime.now() - timedelta(days=40)
        self.env.cr.execute("UPDATE crm_lead SET create_date = %s WHERE id = %s", (long_ago, lead.id))
        lead.message_post(body="Called", message_type="comment", subtype_xmlid="mail.mt_comment")
        self.lead.message_post(body="Called", message_type="comment", subtype_xmlid="mail.mt_comment")
        self.assertEqual(self.measure("first_contact_24h"), 100, "assigned this month, touched in time")

    def test_weighted_pipeline(self):
        self.assertEqual(self.measure("weighted_pipeline"), 500000)

    def test_stale_leads(self):
        self.assertEqual(self.measure("stale_leads"), 0)
        old = fields.Datetime.now() - timedelta(days=30)
        self.env.cr.execute("UPDATE crm_lead SET date_last_stage_update = %s, create_date = %s WHERE id = %s",
                            (old, old, self.lead.id))
        self.assertEqual(self.measure("stale_leads"), 1)
        self.env["ir.config_parameter"].sudo().set_param("sgc_ces_kpi_banner.stale_days", "0")
        self.assertEqual(self.measure("stale_leads"), 1, "0 days is read as 1, not 'everything is stale now'")
        self.lead.message_post(body="Follow-up call", message_type="comment", subtype_xmlid="mail.mt_comment")
        self.assertEqual(self.measure("stale_leads"), 0)

    def test_status_direction(self):
        self.assertEqual(status_for("site_visits", 6, 6), "met")
        self.assertEqual(status_for("site_visits", 6, 5), "missed")
        self.assertEqual(status_for("stale_leads", 5, 5), "met")
        self.assertEqual(status_for("stale_leads", 5, 6), "missed")
        self.assertEqual(status_for("first_contact_24h", 90, None), "na")

    @freeze_time("2026-11-15")
    def test_finished_months_close_once_and_gate_review(self):
        card = self.Card.create({
            "user_id": self.rm.id, "manager_user_id": self.manager.id,
            "start_date": date(2026, 9, 1),
            "target_ids": [(0, 0, {"metric_code": "site_visits", "target": 0}),
                           (0, 0, {"metric_code": "stale_leads", "target": 5})],
            "gate_ids": [(0, 0, {"name": "Two months", "months_required": 2})],
        })
        card.with_user(self.manager).action_close_finished_months()
        card.with_user(self.manager).action_close_finished_months()
        self.assertEqual(sorted(set(card.result_ids.mapped("month"))), [date(2026, 9, 1), date(2026, 10, 1)],
                         "September and October closed once each, November still open")
        stale = card.result_ids.filtered(lambda r: r.metric_code == "stale_leads")
        self.assertEqual(set(stale.mapped("status")), {"na"}, "today's state is not scored for a month closed late")
        self.assertEqual(card.months_on_target, 2)
        gate = card.gate_ids
        self.assertTrue(gate.ready)
        self.assertTrue(gate.review_activity_id, "the manager got a To-Do")

        gate.with_user(self.manager).action_pass()
        self.assertEqual(gate.state, "passed")
        self.assertFalse(card.activity_ids, "the To-Do is closed by the decision")

        # A missed month breaks the run.
        card.result_ids.filtered(lambda r: r.month == date(2026, 10, 1) and r.metric_code == "site_visits").status = "missed"
        self.assertEqual(card.months_on_target, 0)

    @freeze_time("2026-12-01")
    def test_month_not_finished_until_two_days_after(self):
        card = self.Card.create({"user_id": self.rm.id, "start_date": date(2026, 11, 1)})
        card._close_finished_months()
        self.assertFalse(card.result_ids, "November waits until 2 December for late first contacts")

    def test_manager_must_be_a_kpi_manager(self):
        with self.assertRaises(ValidationError):
            self.Card.create({"user_id": self.rm.id, "manager_user_id": self.other_rm.id})

    def test_rm_sees_only_own_scorecard_and_cannot_decide(self):
        own = self.Card.create({"user_id": self.rm.id})
        other = self.Card.create({"user_id": self.other_rm.id})
        self.assertEqual(self.Card.with_user(self.rm).search([]), own)
        with self.assertRaises(AccessError):
            own.gate_ids[0].with_user(self.rm).action_pass()
        own.gate_ids[0].with_user(self.manager).action_pass()
        self.assertEqual(own.gate_ids[0].state, "passed")
        # Only the two cards made here: the database may hold real scorecards.
        both = own | other
        self.assertEqual(self.Card.with_user(self.manager).search([("id", "in", both.ids)]), both)

    def test_banner(self):
        self.Card.create({"user_id": self.rm.id})
        data = self.Card.with_user(self.rm).get_my_banner()
        self.assertEqual(len(data["kpis"]), len(DEFAULT_TARGETS))
        self.assertEqual(len(data["gates"]), len(DEFAULT_GATES))
        self.assertEqual(self.Card.with_user(self.other_rm).get_my_banner(), {})
