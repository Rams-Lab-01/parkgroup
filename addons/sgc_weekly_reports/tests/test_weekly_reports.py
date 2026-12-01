from datetime import date
from unittest.mock import patch

from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.sgc_weekly_reports.models.weekly_report import numbers_in, supported

WEEK = date(2026, 11, 23)


@tagged("post_install", "-at_install")
class TestWeeklyReports(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Report = cls.env["sgc.weekly.report"]
        cls.boss_user = new_test_user(cls.env, "wr_boss", groups="base.group_user", name="WR Boss")
        cls.rm_user = new_test_user(cls.env, "wr_rm", groups="sales_team.group_sale_salesman", name="WR RM")
        sales = cls.env["hr.department"].create({"name": "Sales"})
        cls.boss = cls.env["hr.employee"].create({"name": "WR Boss", "user_id": cls.boss_user.id,
                                                  "work_email": "boss@example.com", "job_title": "CFO",
                                                  "sgc_report_scope": "finance"})
        cls.rm = cls.env["hr.employee"].create({"name": "WR RM", "user_id": cls.rm_user.id,
                                                "work_email": "rm@example.com", "department_id": sales.id})
        # only our two people receive anything in these tests
        cls.env["hr.employee"].search([("id", "not in", (cls.boss | cls.rm).ids)]).write({"work_email": False})

    def ai(self, payload):
        return patch.object(type(self.Report), "_ask", lambda self_, prompt: payload)

    def test_figure_check(self):
        self.assertEqual(numbers_in("Collected AED 2.41M, 12 leads, 40% overdue on 3 Dec 2026"), [2410000.0, 12.0, 40.0])
        allowed = numbers_in("Collected=AED 2,407,576; New leads=12; Share=40%")
        self.assertTrue(supported("We collected AED 2.41M from 12 new leads", allowed))
        self.assertTrue(supported("Collections held steady this week", allowed))
        self.assertFalse(supported("We collected AED 3.1M", allowed), "a figure not in the data")
        self.assertFalse(supported("13 new leads came in", allowed))
        self.assertFalse(supported("Thirteen new leads came in", allowed), "numbers in words are checked too")
        self.assertTrue(supported("Twelve new leads came in", allowed))

    def test_build_keeps_only_checked_ai_sentences_and_sends_nothing(self):
        payload = {"headline": "Week 48 needs a closer look at collections", "highlights": ["Invented AED 9.99M came in"],
                   "watch": ["Nothing was collected"], "actions": []}
        with self.ai(payload):
            recs = self.Report.build_week(WEEK)
        rep = recs.filtered(lambda r: r.kind == "report")
        tips = recs.filtered(lambda r: r.kind == "digest")
        self.assertEqual((len(rep), len(tips)), (1, 1))
        self.assertEqual(rep.scope, "finance")
        self.assertEqual(tips.scope, "sales")
        self.assertEqual(rep.ai_status, "partial")
        self.assertIn("9.99M", rep.ai_dropped)
        self.assertNotIn("9.99M", rep.body_html)
        self.assertIn("Nothing was collected", rep.body_html)
        self.assertIn("Weekly Finance report", rep.body_html)
        self.assertEqual(len(tips.tip_ids), 3)
        self.assertTrue(all(t.sgc_department in ("sales", "all") for t in tips.tip_ids))
        self.assertTrue(all(r.state == "ready" for r in recs), "building never sends")

    def test_switched_off_and_not_onboarded_are_held(self):
        with self.ai(None):
            recs = self.Report.build_week(WEEK)
        self.assertEqual(recs[0].ai_status, "off")
        with patch.object(type(self.env["ir.mail_server"]), "send_email") as send:
            recs._send()
            self.assertFalse(send.called)
            self.assertTrue(all(r.state == "held" and "switched off" in r.note for r in recs))
            # switched on: still held while the person has never logged in
            self.env["ir.config_parameter"].sudo().set_param("sgc_weekly_reports.enabled", "True")
            server = self.env["ir.mail_server"].create({"name": "t", "smtp_host": "localhost", "from_filter": "r@example.com"})
            self.env["ir.config_parameter"].sudo().set_param("sgc_weekly_reports.mail_server_id", server.id)
            recs.write({"state": "ready"})
            recs._send()
            self.assertFalse(send.called)
            self.assertTrue(all("not onboarded" in r.note for r in recs))
            # onboarded (has logged in): sent, and the tips count as seen
            self.env["res.users.log"].with_user(self.rm_user).sudo().create({})
            recs.write({"state": "ready"})
            recs._send()
            rm_rec = recs.filtered(lambda r: r.user_id == self.rm_user)
            self.assertEqual(rm_rec.state, "sent", rm_rec.note)
            self.assertEqual(send.call_count, 1)
            self.assertTrue(all(self.rm_user in t.user_ids for t in rm_rec.tip_ids))
            self.assertEqual(recs.filtered(lambda r: r.user_id == self.boss_user).state, "held")

    def test_tips_rotate(self):
        first = self.Report._tips_for(self.rm_user, "sales")
        first.write({"user_ids": [(4, self.rm_user.id)]})
        second = self.Report._tips_for(self.rm_user, "sales")
        self.assertFalse(first & second, "no tip twice in a row")

    def test_cron_does_nothing_while_off(self):
        before = self.Report.search_count([])
        self.Report._cron_weekly()
        self.assertEqual(self.Report.search_count([]), before)
