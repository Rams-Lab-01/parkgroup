# -*- coding: utf-8 -*-
"""Give existing scorecards the KPIs added in 19.0.2.1.0 (brokers onboarded,
SPAs signed through brokers and from referrals), with their default targets."""
from odoo import SUPERUSER_ID, api

from odoo.addons.sgc_ces_kpi_banner.models.scorecard import DEFAULT_TARGETS


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    order = list(DEFAULT_TARGETS)
    for card in env["sgc.salesperson.scorecard"].with_context(active_test=False).search([]):
        have = set(card.target_ids.mapped("metric_code"))
        missing = [code for code in order if code not in have]
        if missing:
            card.write({"target_ids": [(0, 0, {"metric_code": code, "target": DEFAULT_TARGETS[code],
                                               "sequence": order.index(code)}) for code in missing]})
