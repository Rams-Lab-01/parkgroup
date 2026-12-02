from odoo import fields, models

from .digest import DEPARTMENTS


class DigestTip(models.Model):
    _inherit = "digest.tip"

    sgc_department = fields.Selection(
        DEPARTMENTS, string="Park Group department",
        help="Set: used by the Park Group weekly digests. Empty: a standard digest tip.")
