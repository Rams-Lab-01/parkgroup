# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestLeadRules(TransactionCase):
    """Stage rules, the public-owner fix and the first-contact monitor."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Lead = cls.env["crm.lead"]
        stage = cls.Lead._journey_stage
        cls.new, cls.contacted, cls.qualified = stage("New Lead"), stage("Contacted"), stage("Qualified")
        groups = "sales_team.group_sale_salesman"
        cls.rm1 = new_test_user(cls.env, login="rule_rm1", groups=groups)
        cls.rm2 = new_test_user(cls.env, login="rule_rm2", groups=groups)
        cls.leader = new_test_user(cls.env, login="rule_leader", groups="sales_team.group_sale_manager")
        cls.team = cls.env["crm.team"].create({"name": "Rule Team", "user_id": cls.leader.id})
        for u in (cls.rm1, cls.rm2):
            cls.env["crm.team.member"].create({"crm_team_id": cls.team.id, "user_id": u.id})
        cls.unit = cls.env["property.details"].search([], limit=1)

    def setUp(self):
        super().setUp()
        if not (self.new and self.contacted and self.qualified):
            self.skipTest("Tenant stages New Lead / Contacted / Qualified not found.")

    def _lead(self, user=None, **vals):
        return self.Lead.create({"name": "Rule lead", "type": "opportunity", "stage_id": self.new.id,
                                 "team_id": self.team.id, "user_id": (user or self.rm1).id, **vals})

    def test_leaving_new_lead_needs_logged_contact(self):
        lead = self._lead().with_user(self.rm1)
        with self.assertRaises(UserError):
            lead.write({"stage_id": self.contacted.id})
        lead.message_post(body="Called, interested in a 1-bed.", message_type="comment",
                          subtype_xmlid="mail.mt_note")
        lead.write({"stage_id": self.contacted.id})
        self.assertEqual(lead.stage_id, self.contacted)
        lead.write({"stage_id": self.new.id})   # moving back is always allowed
        self.assertEqual(lead.stage_id, self.new)

    def test_done_call_counts_as_contact(self):
        lead = self._lead().with_user(self.rm1)
        act = lead.activity_schedule("mail.mail_activity_data_call", user_id=self.rm1.id)
        act.with_user(self.rm1).action_feedback(feedback="Spoke to the client.")
        lead.write({"stage_id": self.contacted.id})
        self.assertEqual(lead.stage_id, self.contacted)

    def test_qualified_needs_the_unit(self):
        lead = self._lead().with_user(self.rm1)
        lead.message_post(body="Called.", message_type="comment", subtype_xmlid="mail.mt_note")
        with self.assertRaises(UserError):
            lead.write({"stage_id": self.qualified.id})
        if self.unit:
            lead.write({"property_id": self.unit.id, "stage_id": self.qualified.id})
            self.assertEqual(lead.stage_id, self.qualified)

    def test_public_user_is_never_the_owner(self):
        public = self.env.ref("base.public_user")
        lead = self.Lead.with_user(public).sudo().create({"name": "Website inquiry"})
        self.assertFalse(lead.user_id)
        lead2 = self.Lead.create({"name": "Imported", "user_id": public.id})
        self.assertFalse(lead2.user_id)

    def _age(self, lead, hours):
        lead.flush_recordset()
        self.env.cr.execute("UPDATE crm_lead SET date_open = %s WHERE id = %s",
                            (fields.Datetime.now() - timedelta(hours=hours), lead.id))
        lead.invalidate_recordset(["date_open"])

    def test_first_contact_24h_todo_then_48h_reassign(self):
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param("sgc_lead_journey.first_contact_since", fields.Datetime.to_string(
            fields.Datetime.now() - timedelta(days=5)))
        lead = self._lead()
        self._age(lead, 25)
        self.Lead._cron_first_contact()
        todos = lead.activity_ids.filtered(lambda a: a.summary.startswith("First contact overdue"))
        self.assertEqual(set(todos.user_id.ids), {self.rm1.id, self.leader.id})
        self.Lead._cron_first_contact()   # no duplicate to-dos
        self.assertEqual(len(lead.activity_ids.filtered(lambda a: a.summary.startswith("First contact overdue"))), 2)
        self._age(lead, 49)
        self.Lead._cron_first_contact()
        self.assertEqual(lead.user_id, self.rm2)
        self.assertEqual(lead.sla_reassign_count, 1)
        self.assertFalse(lead.activity_ids.filtered(lambda a: a.summary.startswith("First contact overdue")))
        self._age(lead, 49)   # every member has had it -> team leader
        self.Lead._cron_first_contact()
        self.assertEqual(lead.user_id, self.leader)

    def test_contacted_or_old_leads_are_left_alone(self):
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param("sgc_lead_journey.first_contact_since", fields.Datetime.to_string(
            fields.Datetime.now() - timedelta(hours=60)))
        old, called = self._lead(), self._lead()
        self._age(old, 100)   # assigned before go-live
        self._age(called, 49)
        called.message_post(body="Called.", message_type="comment", subtype_xmlid="mail.mt_note",
                            author_id=self.rm1.partner_id.id)
        self.Lead._cron_first_contact()
        self.assertEqual((old.user_id, called.user_id), (self.rm1, self.rm1))
        self.assertFalse((old | called).activity_ids)
