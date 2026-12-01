from datetime import datetime, timedelta

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestReception(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.desk = new_test_user(cls.env, "recep_test", groups="sgc_reception.group_reception_user",
                                 name="Front Desk Test")
        host_user = new_test_user(cls.env, "recep_host", groups="base.group_user", name="Host Test")
        cls.host = cls.env["hr.employee"].create({"name": "Host Test", "user_id": host_user.id})
        cls.room = cls.env["reception.room"].create({"name": "Test Room A", "floor": "3", "capacity": 8})

    def as_desk(self, model):
        return self.env[model].with_user(self.desk)

    def wizard(self, **vals):
        return self.as_desk("reception.lead.wizard").create(dict({"name": "Walk Tester"}, **vals)).action_confirm()

    def test_check_in_out_and_host_told(self):
        visit = self.as_desk("reception.visit").create({"name": "Guest Tester", "visitor_type": "guest",
                                                        "host_id": self.host.id})
        self.assertEqual(visit.state, "expected")
        visit.action_check_in()
        self.assertEqual(visit.state, "checked_in")
        self.assertTrue(visit.check_in)
        told = self.env["mail.message"].search([("model", "=", "reception.visit"), ("res_id", "=", visit.id),
                                                ("partner_ids", "in", self.host.user_id.partner_id.ids)])
        self.assertTrue(told, "host is notified on arrival")
        visit.action_check_out()
        self.assertEqual(visit.state, "checked_out")

    def test_walk_in_lead_then_no_duplicate(self):
        self.wizard(phone="050 765 4321", email="walk.tester@example.com")
        lead = self.env["crm.lead"].search([("contact_name", "=", "Walk Tester")])
        self.assertEqual(len(lead), 1)
        self.assertEqual(lead.create_uid, self.desk)
        self.assertFalse(lead.user_id, "left for the auto-assignment")
        self.assertEqual(lead.team_id, self.env.ref("sales_team.team_sales_department"))
        self.assertEqual(lead.source_id.name, "Walk-in")
        self.assertEqual(self.as_desk("crm.lead").search([("id", "=", lead.id)]).name, lead.name, "desk sees own capture")
        # same person, phone written another way, no email: the visit goes on the open lead
        self.wizard(name="Walk Tester again", phone="+971 50 765 4321")
        self.assertEqual(self.env["crm.lead"].search_count([("phone_sanitized", "=", "+971507654321")]), 1)
        visits = self.env["reception.visit"].search([("lead_id", "=", lead.id)])
        self.assertEqual(len(visits), 2)
        self.assertEqual(set(visits.mapped("state")), {"checked_in"})

    def test_desk_cannot_open_others_leads_but_sees_rm(self):
        rm = new_test_user(self.env, "recep_rm", groups="sales_team.group_sale_salesman", name="RM Tester")
        lead = self.env["crm.lead"].create({"name": "Existing", "phone": "+971 55 111 2233", "user_id": rm.id})
        self.assertFalse(self.as_desk("crm.lead").search([("id", "=", lead.id)]))
        with self.assertRaises(AccessError):
            lead.with_user(self.desk).read(["name"])
        visit = self.as_desk("reception.visit").create({"name": "Known Buyer", "phone": "055 111 2233",
                                                        "state": "checked_in"})
        self.assertEqual(visit.lead_id, lead)
        self.assertEqual(visit.lead_user_id, rm)
        note = lead.message_ids.filtered(lambda m: "visited reception" in (m.body or ""))
        self.assertIn(rm.partner_id, note.partner_ids, "the sales manager is told the buyer is here")

    def test_phone_call_lead(self):
        self.wizard(channel="phone", name="Caller Tester", phone="052 999 8877")
        lead = self.env["crm.lead"].search([("contact_name", "=", "Caller Tester")])
        self.assertEqual(lead.source_id.name, "Call")
        self.assertFalse(self.env["reception.visit"].search([("name", "=", "Caller Tester")]))

    def test_room_cannot_be_double_booked(self):
        start = datetime(2031, 1, 6, 10, 0)
        Event = self.env["calendar.event"].with_user(self.desk)
        Event.create({"name": "A", "room_id": self.room.id, "start": start, "stop": start + timedelta(hours=1)})
        with self.assertRaises(ValidationError):
            Event.create({"name": "B", "room_id": self.room.id, "start": start + timedelta(minutes=30),
                          "stop": start + timedelta(hours=2)})
        Event.create({"name": "C", "room_id": self.room.id, "start": start + timedelta(hours=1),
                      "stop": start + timedelta(hours=2)})  # back to back is fine

    def test_today_board(self):
        Visit = self.as_desk("reception.visit")
        Visit.create({"name": "On Floor Tester", "visitor_type": "supplier", "state": "checked_in"})
        Visit.create({"name": "Later Tester", "visitor_type": "guest",
                      "expected_at": fields.Datetime.now() + timedelta(minutes=5)})
        board = self.as_desk("reception.today").create({})
        self.assertIn("On Floor Tester", board.on_floor_ids.mapped("name"))
        self.assertIn(self.room, board.room_ids)
        self.assertEqual(self.room.status, "free")

    def test_cron_closes_yesterday(self):
        yesterday = fields.Datetime.now() - timedelta(days=1, hours=1)
        Visit = self.env["reception.visit"]
        stayed = Visit.create({"name": "Stayed Tester", "visitor_type": "guest", "state": "checked_in"})
        stayed.check_in = yesterday
        missed = Visit.create({"name": "Missed Tester", "visitor_type": "guest", "expected_at": yesterday})
        Visit._cron_close_day()
        self.assertEqual((stayed.state, missed.state), ("checked_out", "no_show"))
        self.assertLess(stayed.check_out, fields.Datetime.now())
