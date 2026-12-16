from datetime import date
from unittest.mock import patch

from odoo.tests import TransactionCase, new_test_user, tagged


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

    def test_window_is_last_monday_to_sunday_dubai(self):
        w = self.Digest._sgc_window(date(2026, 12, 2))  # a Wednesday
        self.assertEqual(str(w["D0"]), "2026-11-22 20:00:00")  # Mon 23 Nov 00:00 Dubai
        self.assertEqual(str(w["D1"]), "2026-11-29 20:00:00")
        self.assertEqual((w["week"], w["label"]), (48, "23 to 29 Nov 2026"))

    def test_render_shows_ticked_kpis_with_indicators_and_no_product_branding(self):
        subject, body, tips = self.finance._sgc_render(self.boss)
        self.assertIn("Weekly Finance Digest", subject)
        for label in ("Collected from customers", "Overdue receivables", "Ready cash", "Held in escrow", "Bank commitments", "Forecast receivable"):
            self.assertIn(label, body)
        self.assertNotIn("Leads waiting for a first call", body, "a KPI not ticked on this digest is not shown")
        self.assertIn("Week before", body, "weekly KPIs carry the comparison")
        self.assertNotIn("odoo", body.lower(), "no product name or watermark in the email")
        self.assertEqual(len(tips), 1)

    def test_indicator_follows_direction_and_meaning(self):
        w = self.Digest._sgc_window(date(2026, 12, 2))
        values = {w["D0"]: {"kpi_sgc_collected": 300, "kpi_sgc_overdue": 5}, w["P0"]: {"kpi_sgc_collected": 200}}
        with patch.object(type(self.Digest), "_sgc_values", lambda self_, d0, d1, only: values.get(d0, {})):
            rows = {k["name"]: k for k in self.finance._sgc_kpis(w)}
        up = rows["kpi_sgc_collected"]
        self.assertEqual((up["arrow"], up["badge"], up["good"], up["w_cur"], up["w_prev"]), ("▲", "50%", True, 100, 67))
        self.assertEqual(rows["kpi_sgc_overdue"]["arrow"], "", "a position today has no week-on-week indicator")

    def test_every_kpi_computes_and_the_email_is_grouped_by_area(self):
        from odoo.addons.sgc_weekly_reports.models.digest import KPIS
        self.finance.write({f: True for f in KPIS})
        subject, body, tips = self.finance._sgc_render(self.boss)
        heads = [body.index(">%s</td>" % t) for t in ("MONEY POSITION", "SALES PIPELINE", "MONEY IN AND OUT LAST WEEK", "MARKETING AND FRONT DESK", "PEOPLE")]
        self.assertEqual(heads, sorted(heads), "areas in a fixed order")
        self.assertIn("Current position", body)
        self.assertNotIn("odoo", body.lower())

    def test_tips_digest_has_tips_only_and_rotates(self):
        __, body, tips = self.tips._sgc_render(self.rm)
        self.assertEqual(len(tips), 3)
        self.assertTrue(all(t.sgc_department in ("sales", "all") for t in tips))
        self.assertNotIn("odoo", body.lower())
        tips.write({"user_ids": [(4, self.rm.id)]})
        self.assertFalse(tips & self.tips._sgc_tips(self.rm), "no tip twice in a row")

    def test_sending_is_gated(self):
        both = self.finance | self.tips
        with patch.object(type(self.env["ir.mail_server"]), "send_email") as send:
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
