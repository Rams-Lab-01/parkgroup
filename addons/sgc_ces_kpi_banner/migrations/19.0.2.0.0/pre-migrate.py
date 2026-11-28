# -*- coding: utf-8 -*-
"""19.0.2.0.0 drops the CES gate framework for per-salesperson scorecards.

The Administrator group goes away: its members move to the Manager group
first so nobody loses access.
"""


def migrate(cr, version):
    cr.execute("""
        INSERT INTO res_groups_users_rel (gid, uid)
        SELECT manager.res_id, rel.uid
          FROM ir_model_data admin
          JOIN ir_model_data manager
            ON manager.module = admin.module AND manager.name = 'group_ces_kpi_manager'
          JOIN res_groups_users_rel rel ON rel.gid = admin.res_id
         WHERE admin.module = 'sgc_ces_kpi_banner' AND admin.name = 'group_ces_kpi_admin'
        ON CONFLICT DO NOTHING
    """)
