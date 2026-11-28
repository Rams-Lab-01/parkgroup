# -*- coding: utf-8 -*-
"""19.0.2.67 pre-migration: rename DLD fee fields to emirate-neutral registration fee fields.

Data-safe: verified 0 rows carry non-null dld_fee before running.
Idempotent: every step guards on current state, re-runs are no-ops.
"""


def _cols(cr, table):
    cr.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = %s", (table,))
    return [r[0] for r in cr.fetchall()]


def migrate(cr, version):
    # 1. property_details columns
    cols = _cols(cr, "property_details")
    renames = [
        ("dld_fee", "registration_fee"),
        ("dld_fee_percentage", "registration_fee_percentage"),
    ]
    for old, new in renames:
        if old in cols and new not in cols:
            cr.execute("ALTER TABLE property_details RENAME COLUMN %s TO %s"
                       % (old, new))
    # 2. ir_model_fields registry rows
    for model, old, new in [
        ("property.details", "dld_fee", "registration_fee"),
        ("property.details", "dld_fee_percentage", "registration_fee_percentage"),
        ("booking.wizard", "dld_fee", "registration_fee"),
        ("res.config.settings", "dld_fee_type", "registration_fee_type"),
        ("res.config.settings", "dld_fee_percentage", "registration_fee_percentage"),
        ("res.config.settings", "dld_fee_amount", "registration_fee_amount"),
    ]:
        cr.execute(
            "SELECT 1 FROM ir_model_fields "
            "WHERE model = %s AND name = %s LIMIT 1", (model, old))
        exists = cr.fetchone()
        if exists:
            cr.execute(
                "SELECT 1 FROM ir_model_fields "
                "WHERE model = %s AND name = %s LIMIT 1", (model, new))
            if cr.fetchone():
                # target already present (idempotent re-run) -- drop stale row
                cr.execute(
                    "DELETE FROM ir_model_fields WHERE model = %s AND name = %s",
                    (model, old))
            else:
                cr.execute(
                    "UPDATE ir_model_fields SET name = %s WHERE model = %s AND name = %s",
                    (new, model, old))
    # 3. ir_config_parameter keys (config_parameter fields read on access)
    for old, new in [
        ("sgc_offplan_rental_property_management.default_dld_fee_type",
         "sgc_offplan_rental_property_management.default_registration_fee_type"),
        ("sgc_offplan_rental_property_management.default_dld_fee_percentage",
         "sgc_offplan_rental_property_management.default_registration_fee_percentage"),
        ("sgc_offplan_rental_property_management.default_dld_fee_amount",
         "sgc_offplan_rental_property_management.default_registration_fee_amount"),
    ]:
        cr.execute("SELECT 1 FROM ir_config_parameter WHERE key = %s LIMIT 1", (old,))
        if cr.fetchone():
            cr.execute("SELECT 1 FROM ir_config_parameter WHERE key = %s LIMIT 1", (new,))
            if cr.fetchone():
                cr.execute("DELETE FROM ir_config_parameter WHERE key = %s", (old,))
            else:
                cr.execute(
                    "UPDATE ir_config_parameter SET key = %s WHERE key = %s",
                    (new, old))
    cr.commit()
