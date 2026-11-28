# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    sgc_kpi_banner_enabled = fields.Boolean(
        string="Salesperson KPI banner",
        config_parameter="sgc_ces_kpi_banner.banner_enabled")
    sgc_kpi_stale_days = fields.Integer(
        string="Stale after (days)", default=14,
        config_parameter="sgc_ces_kpi_banner.stale_days")
