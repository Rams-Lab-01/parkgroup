from odoo import fields, models

SCOPES = [("group", "Group overview (CEO)"), ("finance", "Finance"), ("sales", "Sales"),
          ("marketing", "Marketing"), ("hr", "HR and people")]


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    sgc_report_scope = fields.Selection(
        SCOPES, string="Weekly management report", groups="hr.group_hr_user",
        help="Which weekly management report this person receives. Empty: department Odoo tips only.")


class DigestTip(models.Model):
    _inherit = "digest.tip"

    sgc_department = fields.Selection(
        [("all", "Everyone"), ("sales", "Sales"), ("finance", "Finance"), ("marketing", "Marketing"),
         ("hr", "HR"), ("admin", "Admin and reception"), ("management", "Management")],
        string="Park Group department", help="Set: used by the weekly department tips. Empty: Odoo's own digest tips.")
