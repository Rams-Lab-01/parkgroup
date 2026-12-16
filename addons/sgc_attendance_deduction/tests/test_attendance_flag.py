from datetime import date, datetime

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestAttendanceFlag(TransactionCase):
    """10:00-19:00 Asia/Dubai, Mon-Fri. 30-minute grace, then every minute counts."""

    def test_flags(self):
        self.env["ir.config_parameter"].sudo().set_param("sgc_attendance_deduction.start_date", "2026-01-01")
        self.env["ir.config_parameter"].sudo().set_param("sgc_attendance_deduction.grace_minutes", "30")
        cal = self.env["resource.calendar"].create({
            "name": "10-19", "tz": "Asia/Dubai", "hours_per_day": 9,
            "attendance_ids": [(0, 0, {"name": str(d), "dayofweek": str(d), "hour_from": 10, "hour_to": 19,
                                       "day_period": "morning"}) for d in range(5)],
        })
        emp = self.env["hr.employee"].create({"name": "Flag Test", "resource_calendar_id": cal.id, "tz": "Asia/Dubai"})
        Att = self.env["hr.attendance"]
        # Mon 7 Dec 2026: 10:30-18:30 local (06:30-14:30 UTC) -> exactly 30 late / 30 early, inside grace, no flag
        Att.create({"employee_id": emp.id, "check_in": datetime(2026, 12, 7, 6, 30), "check_out": datetime(2026, 12, 7, 14, 30)})
        # Tue 8 Dec: 10:40-18:25 -> late 40, early 35
        Att.create({"employee_id": emp.id, "check_in": datetime(2026, 12, 8, 6, 40), "check_out": datetime(2026, 12, 8, 14, 25)})
        # Wed 9 Dec: nothing -> absent; Thu 10 Dec: approved-style leave via resource leave -> no flag
        self.env["resource.calendar.leaves"].create({
            "name": "Time off", "calendar_id": cal.id, "resource_id": emp.resource_id.id,
            "date_from": datetime(2026, 12, 10, 0, 0), "date_to": datetime(2026, 12, 10, 20, 0)})
        # Fri 11 Dec: in, never out -> no_checkout only
        Att.create({"employee_id": emp.id, "check_in": datetime(2026, 12, 11, 6, 0)})

        Flag = self.env["sgc.attendance.flag"]
        Flag._generate(emp, date(2026, 12, 7), date(2026, 12, 11))
        got = {(f.date.day, f.flag_type, f.minutes) for f in Flag.search([("employee_id", "=", emp.id)])}
        self.assertEqual(got, {(8, "late", 40), (8, "early", 35), (9, "absent", 0), (11, "no_checkout", 0)})

        # Waived flags survive a rebuild and are not recreated twice.
        Flag.search([("employee_id", "=", emp.id), ("flag_type", "=", "absent")]).action_waive()
        Flag._generate(emp, date(2026, 12, 7), date(2026, 12, 11))
        absent = Flag.search([("employee_id", "=", emp.id), ("flag_type", "=", "absent")])
        self.assertEqual(len(absent), 1)
        self.assertTrue(absent.waived)
