from datetime import date
from unittest.mock import patch

from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.sgc_weekly_reports.models.figures import numbers_in, supported


class FakeAgent:
    def __init__(self, text):
        self.text = text

    def generate_response(self, prompt):
        return {"text": self.text}


@tagged("post_install", "-at_install")
class TestWeeklyDigests(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Digest = cls.env["digest.digest"]
        cls.finance = cls.env.ref("sgc_weekly_reports.digest_finance")
        cls.tips = cls.env.ref("sgc_weekly_reports.digest_tips_sales")
        cls.boss = new_test_user(cls.env, "wd_boss", groups="base.group_user", name="WD Boss", email="boss@example.com")
        cls.rm = new_test_user(cls.env, "wd_rm", groups="base.group_user", name="WD Rm", email="rm@example.com")
        cls.finance.user_ids = cls.boss
        cls.tips.user_ids = cls.rm
        server = cls.env["ir.mail_server"].create({"name": "t", "smtp_host": "localhost", "from_filter": "r@example.com"})
        cls.env["ir.config_parameter"].sudo().set_param("sgc_weekly_reports.mail_server_id", server.id)

    def writer(self, text):
        return patch.object(type(self.Digest), "_sgc_writer", lambda self_: FakeAgent(text))

    def test_figure_check(self):
        self.assertEqual(numbers_in("Collected AED 2.41M, 12 leads, 40% overdue on 3 Dec 2026"), [2410000.0, 12.0, 40.0])
        allowed = numbers_in("Collected=AED 2,407,576; New leads=12; Share=40%")
        self.assertTrue(supported("We collected AED 2.41M from 12 new leads", allowed))
        self.assertTrue(supported("Collections held steady this week", allowed))
        self.assertFalse(supported("We collected AED 3.1M", allowed), "a figure not in the data")
        self.assertFalse(supported("Thirteen new leads came in", allowed), "numbers in words are checked too")

    def test_window_is_last_monday_to_sunday_dubai(self):
        w = self.Digest._sgc_window(date(2026, 12, 2))  # a Wednesday
        self.assertEqual(str(w["D0"]), "2026-11-22 20:00:00")  # Mon 23 Nov 00:00 Dubai
        self.assertEqual(str(w["D1"]), "2026-11-29 20:00:00")
        self.assertEqual((w["week"], w["label"]), (48, "23 to 29 Nov 2026"))

    def test_render_keeps_only_checked_lines_and_no_product_branding(self):
        good = "Customer collections need a push this week."
        with self.writer('{"kpi_sgc_collected": "We collected AED 9.99M, a record.", "kpi_sgc_unmatched": "%s"}' % good):
            subject, body, tips = self.finance._sgc_render(self.boss)
        self.assertIn("Weekly Finance Digest", subject)
        self.assertNotIn("9.99M", body, "a figure not in the digest is dropped")
        self.assertIn(good, body)
        for label in ("Collected from customers", "Overdue receivables", "Cash in bank", "Unmatched bank lines"):
            self.assertIn(label, body)
        self.assertNotIn("odoo", body.lower(), "no product name or watermark in the email")
        self.assertEqual(len(tips), 1)
        with self.writer("not json"):
            __, body, __ = self.finance._sgc_render(self.boss)
        self.assertIn("figures only", body, "AI down: the email still renders, figures only")

    def test_tips_digest_has_tips_only_and_rotates(self):
        __, body, tips = self.tips._sgc_render(self.rm)
        self.assertEqual(len(tips), 3)
        self.assertTrue(all(t.sgc_department in ("sales", "all") for t in tips))
        self.assertNotIn("odoo", body.lower())
        tips.write({"user_ids": [(4, self.rm.id)]})
        self.assertFalse(tips & self.tips._sgc_tips(self.rm), "no tip twice in a row")

    def test_sending_is_gated(self):
        both = self.finance | self.tips
        with self.writer("{}"), patch.object(type(self.env["ir.mail_server"]), "send_email") as send:
            both.action_send_manual()
            self.assertFalse(send.called, "switched off: nothing goes out")
            self.env["ir.config_parameter"].sudo().set_param("sgc_weekly_reports.enabled", "True")
            both.action_send_manual()
            self.assertFalse(send.called, "never logged in: nothing goes out")
            self.env["res.users.log"].with_user(self.rm).sudo().create({})
            both.action_send_manual()
            self.assertEqual(send.call_count, 1, "only the onboarded user gets mail")
        self.assertEqual(self.tips.periodicity, "weekly", "never slowed down for inactive readers")
        self.assertEqual(self.env["mail.mail"].search_count([("subject", "ilike", "Weekly Finance Digest")]), 0,
                         "nothing goes through the mail queue")
