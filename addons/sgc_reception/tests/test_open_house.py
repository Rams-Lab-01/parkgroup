from datetime import timedelta
from urllib.parse import unquote

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestOpenHouse(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.desk = new_test_user(cls.env, "oh_desk", groups="sgc_reception.group_reception_user", name="OH Desk")
        cls.project = cls.env["property.project"].search([], limit=1)
        cls.rm = new_test_user(cls.env, "oh_rm", groups="sales_team.group_sale_salesman", name="OH RM")
        cls.lead = cls.env["crm.lead"].create({"name": "OH lead", "contact_name": "Lead Guest",
                                               "email_from": "lead.guest@example.com", "phone": "+971 50 222 3344",
                                               "user_id": cls.rm.id})
        start = fields.Datetime.now() + timedelta(days=3)
        cls.event = cls.env["event.event"].with_user(cls.desk).create({
            "name": "OH Test Open House", "date_begin": start, "date_end": start + timedelta(hours=3),
            "project_id": cls.project.id})
        cls.event.action_publish_rsvp()

    def wizard(self, **vals):
        return self.env["reception.invite.wizard"].with_user(self.desk).create(dict({"event_id": self.event.id}, **vals))

    def test_invite_from_contacts_no_duplicates_no_opt_out(self):
        a = self.env["res.partner"].create({"name": "Contact A", "email": "contact.a@example.com"})
        b = self.env["res.partner"].create({"name": "Contact B", "email": "contact.b@example.com"})
        c = self.env["res.partner"].create({"name": "Contact C"})  # nothing to send to
        self.env["mail.blacklist"].create({"email": "contact.b@example.com"})
        wizard = self.wizard(use_leads=False, partner_ids=[(6, 0, (a | b | c).ids)])
        self.assertEqual(wizard.recipient_count, 1)
        wizard.action_create()
        self.assertEqual(self.event.invite_ids.mapped("name"), ["Contact A"])
        again = self.wizard(use_leads=False, partner_ids=[(6, 0, a.ids)])
        self.assertEqual(again.recipient_count, 0, "already invited")

    def test_lead_invite_rsvp_attend_goes_on_the_same_lead(self):
        tag = self.env["crm.tag"].create({"name": "OH tag"})
        self.lead.tag_ids = tag
        wizard = self.wizard(use_leads=True, lead_tag_ids=[(6, 0, tag.ids)])  # the desk can pick tags
        self.assertEqual(wizard.recipient_count, 1)
        wizard.action_create()
        invite = self.event.invite_ids.filtered(lambda i: i.lead_id == self.lead)
        self.assertTrue(invite)
        self.assertEqual(invite.lead_user_id, self.rm, "desk sees who the sales manager is")
        # WhatsApp: number in E.164 digits, message carries the RSVP link
        url = invite.with_user(self.desk).action_whatsapp()["url"]
        self.assertTrue(url.startswith("https://wa.me/971502223344?text="))
        self.assertIn(self.event.event_share_url, unquote(url))
        self.assertEqual(invite.sent_by, "whatsapp")
        # RSVP from the website (public user, sudo in the controller)
        reg = self.env["event.registration"].sudo().create({"event_id": self.event.id, "name": "Lead Guest",
                                                            "email": "Lead.Guest@example.com"})
        self.assertEqual(invite.registration_id, reg)
        self.assertEqual(invite.state, "registered")
        leads_before = self.env["crm.lead"].search_count([])
        reg.with_user(self.desk).action_set_done()
        self.assertEqual(invite.state, "attended")
        self.assertEqual(reg.lead_id, self.lead, "no new lead for a known guest")
        self.assertEqual(self.env["crm.lead"].search_count([]), leads_before)
        note = self.lead.message_ids.filtered(lambda m: "attended an open house" in (m.body or ""))
        self.assertIn(self.rm.partner_id, note.partner_ids)
        self.assertEqual((self.event.invite_count >= 1, self.event.rsvp_count, self.event.oh_lead_count), (True, 1, 1))

    def test_walk_in_at_the_door_becomes_a_lead(self):
        reg = self.env["event.registration"].with_user(self.desk).create({
            "event_id": self.event.id, "name": "Door Walker", "phone": "056 777 8899"})
        reg.action_set_done()
        self.assertTrue(reg.lead_id)
        self.assertEqual(reg.lead_id.source_id.name, "Open House")
        self.assertFalse(reg.lead_id.user_id, "left for the auto-assignment")
        self.assertEqual(reg.lead_id.create_uid, self.desk)

    def test_unpublished_event_cannot_be_invited_to(self):
        self.event.with_user(self.desk).action_unpublish_rsvp()
        with self.assertRaises(UserError):
            self.event.with_user(self.desk).action_invite()
        self.event.with_user(self.desk).action_publish_rsvp()
        self.assertTrue(self.event.is_published)

    def test_email_invite_is_queued(self):
        partner = self.env["res.partner"].create({"name": "Mail Guest", "email": "mail.guest@example.com"})
        self.wizard(use_leads=False, partner_ids=[(6, 0, partner.ids)]).action_create()
        invite = self.event.invite_ids
        invite.with_user(self.desk).action_send_email()
        mail = self.env["mail.mail"].sudo().search([("model", "=", "reception.invite"), ("res_id", "=", invite.id)])
        self.assertTrue(mail)
        self.assertIn(self.event.event_share_url, mail.body_html)
        self.assertEqual(invite.sent_by, "email")
