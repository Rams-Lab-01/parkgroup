from odoo import models

INPUTS = {
    "ATT_LATE_MIN": "Late arrival / early leave (minutes)",
    "ATT_ABSENT_DAYS": "Absent days (no check-in, no time off)",
}


class HrPayslip(models.Model):
    _inherit = "hr.payslip"

    def _attendance_totals(self):
        self.ensure_one()
        flags = self.env["sgc.attendance.flag"].search([
            ("employee_id", "=", self.employee_id.id), ("waived", "=", False),
            ("date", ">=", self.date_from), ("date", "<=", self.date_to)])
        return {
            "ATT_LATE_MIN": sum(f.minutes for f in flags if f.flag_type in ("late", "early")),
            "ATT_ABSENT_DAYS": len(flags.filtered(lambda f: f.flag_type == "absent")),
        }

    def action_compute_sheet(self):
        """Refresh the attendance flags and put their totals into the payslip inputs.

        The inputs are rewritten on every compute: the override is waiving a
        flag (or fixing the attendance), not editing the input.
        """
        Flag = self.env["sgc.attendance.flag"]
        for slip in self.filtered("contract_id"):
            Flag._generate(slip.employee_id, slip.date_from, slip.date_to)
            cmds = []
            for code, amount in slip._attendance_totals().items():
                line = slip.input_line_ids.filtered(lambda l, c=code: l.code == c)[:1]
                if line:
                    cmds.append((1, line.id, {"amount": amount}))
                else:
                    cmds.append((0, 0, {"name": INPUTS[code], "code": code, "amount": amount,
                                        "contract_id": slip.contract_id.id,
                                        "date_from": slip.date_from, "date_to": slip.date_to}))
            slip.write({"input_line_ids": cmds})
        return super().action_compute_sheet()

    def action_view_attendance_flags(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("sgc_attendance_deduction.action_attendance_flag")
        action["domain"] = [("employee_id", "=", self.employee_id.id),
                            ("date", ">=", self.date_from), ("date", "<=", self.date_to)]
        return action
