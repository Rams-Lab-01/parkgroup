# -*- coding: utf-8 -*-
"""Drop the tables of the removed sgc.ces.* models.

Odoo unregisters the models but leaves their tables behind. This runs before
Odoo deletes their ir.model rows, so a model counts as removed when this
module declared it and it is no longer in the registry.
"""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    cr.execute("""
        SELECT m.model FROM ir_model m
          JOIN ir_model_data d ON d.model = 'ir.model' AND d.res_id = m.id
         WHERE d.module = 'sgc_ces_kpi_banner'
    """)
    for (model,) in cr.fetchall():
        if model not in env and model.startswith("sgc.ces."):
            cr.execute('DROP TABLE IF EXISTS "%s" CASCADE' % model.replace(".", "_"))
