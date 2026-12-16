from collections import defaultdict
from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models

START_PARAM = "sgc_attendance_deduction.start_date"
GRACE_PARAM = "sgc_attendance_deduction.grace_minutes"


def _utc(dt):
    return dt.astimezone(pytz.utc).replace(tzinfo=None)


class AttendanceFlag(models.Model):
    _name = "sgc.attendance.flag"
    _description = "Attendance Flag"
    _order = "date desc, employee_id, flag_type"

    employee_id = fields.Many2one("hr.employee", required=True, index=True, ondelete="cascade")
    company_id = fields.Many2one(related="employee_id.company_id", store=True)
    date = fields.Date(required=True, index=True)
    flag_type = fields.Selection([
        ("late", "Late arrival"),
        ("early", "Early leave"),
        ("absent", "Absent"),
        ("no_checkout", "No check-out"),
    ], required=True)
    minutes = fields.Integer(help="Minutes late or early (all minutes count once past the grace period).")
    waived = fields.Boolean(help="Manual override: a waived flag is never deducted and survives recomputation.")
    note = fields.Char()

    _employee_date_type_uniq = models.Constraint(
        "unique(employee_id, date, flag_type)", "One flag per employee, day and type.")

    @api.model
    def _start_date(self):
        value = self.env["ir.config_parameter"].sudo().get_param(START_PARAM)
        return fields.Date.to_date(value) if value else None

    @api.model
    def _generate(self, employees, date_from, date_to):
        """Rebuild the flags of ``employees`` between two dates.

        A working day is the employee's schedule minus leaves (approved time
        off and public holidays), so a day covered by approved time off is
        never flagged. Days whose scheduled end is still ahead are skipped.
        Waived flags are kept as they are.
        """
        start = self._start_date()
        if start:
            date_from = max(date_from, start)
        if date_from > date_to:
            return self.browse()
        old = self.search([("employee_id", "in", employees.ids),
                           ("date", ">=", date_from), ("date", "<=", date_to)])
        waived = old.filtered("waived")
        (old - waived).unlink()
        kept = {(f.employee_id.id, f.date, f.flag_type) for f in waived}
        now = fields.Datetime.now()
        grace = int(self.env["ir.config_parameter"].sudo().get_param(GRACE_PARAM, 30))
        vals = []
        for emp in employees.filtered("resource_calendar_id"):
            cal = emp.resource_calendar_id
            tz = pytz.timezone(cal.tz or "Asia/Dubai")
            begin = tz.localize(datetime.combine(date_from, time.min))
            end = tz.localize(datetime.combine(date_to, time.max))
            work = defaultdict(list)
            for s, e, _meta in cal._work_intervals_batch(begin, end, resources=emp.resource_id, tz=tz)[emp.resource_id.id]:
                work[s.astimezone(tz).date()].append((_utc(s), _utc(e)))
            atts = defaultdict(list)
            for att in self.env["hr.attendance"].sudo().search([
                    ("employee_id", "=", emp.id),
                    ("check_in", ">=", _utc(begin) - timedelta(hours=12)), ("check_in", "<=", _utc(end))]):
                atts[pytz.utc.localize(att.check_in).astimezone(tz).date()].append(att)
            for day, spans in sorted(work.items()):
                exp_in, exp_out = min(s for s, _e in spans), max(e for _s, e in spans)
                if exp_out > now:
                    continue
                found = {}
                day_atts = atts.get(day)
                if not day_atts:
                    pending = self.env["hr.leave"].sudo().search([
                        ("employee_id", "=", emp.id), ("state", "in", ("confirm", "validate1")),
                        ("date_from", "<", exp_out), ("date_to", ">", exp_in)], limit=1)
                    found["absent"] = (0, pending and "Time off request pending: %s" % pending.display_name or False)
                else:
                    late = int((min(a.check_in for a in day_atts) - exp_in).total_seconds() // 60)
                    if late > grace:
                        found["late"] = (late, False)
                    if any(not a.check_out for a in day_atts):
                        found["no_checkout"] = (0, "Checked in but never checked out")
                    else:
                        early = int((exp_out - max(a.check_out for a in day_atts)).total_seconds() // 60)
                        if early > grace:
                            found["early"] = (early, False)
                for flag_type, (minutes, note) in found.items():
                    if (emp.id, day, flag_type) not in kept:
                        vals.append({"employee_id": emp.id, "date": day, "flag_type": flag_type,
                                     "minutes": minutes, "note": note})
        return self.create(vals)

    @api.model
    def _cron_generate(self):
        """Daily: rebuild the last 7 days so late approvals and corrected attendances are picked up."""
        today = fields.Date.context_today(self)
        employees = self.env["hr.employee"].search([])
        return self._generate(employees, today - timedelta(days=7), today)

    def action_waive(self):
        self.waived = True

    def action_unwaive(self):
        self.waived = False
