# -*- coding: utf-8 -*-
"""Remove what the old CES gate framework left in noupdate data.

The old models' tables, views, rules and access rows are removed by Odoo at
the end of the upgrade; noupdate records (crons, seed plan, settings) are not,
so they are removed here.
"""
from odoo import SUPERUSER_ID, api

KEEP_PARAMS = ("sgc_ces_kpi_banner.banner_enabled", "sgc_ces_kpi_banner.stale_days")


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for xmlid in ("cron_ces_gate_alerts", "cron_ces_review_reminders"):
        cron = env.ref("sgc_ces_kpi_banner." + xmlid, raise_if_not_found=False)
        if cron:
            cron.unlink()

    # Seed records of the removed models go with their tables; drop the xmlids.
    cr.execute("""
        DELETE FROM ir_model_data
         WHERE module = 'sgc_ces_kpi_banner' AND model LIKE 'sgc.ces.%'
    """)

    env["ir.config_parameter"].search([
        ("key", "=like", "sgc_ces_kpi_banner.%"), ("key", "not in", KEEP_PARAMS),
    ]).unlink()
    cr.execute("""
        DELETE FROM ir_model_data d
         WHERE d.module = 'sgc_ces_kpi_banner' AND d.model = 'ir.config_parameter'
           AND NOT EXISTS (SELECT 1 FROM ir_config_parameter p WHERE p.id = d.res_id)
    """)

    review = env.ref("sgc_ces_kpi_banner.mail_activity_type_ces_gate_review", raise_if_not_found=False)
    if review:
        review.write({
            "name": "Salesperson Gate Review",
            "res_model": "sgc.salesperson.scorecard",
            "summary": "Pass or fail the salesperson's gate",
        })
