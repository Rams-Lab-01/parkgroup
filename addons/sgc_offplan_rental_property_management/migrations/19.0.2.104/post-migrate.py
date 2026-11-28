# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Backfill sale.contract.installment.payment_date.

``payment_date`` was added as a plain stored field but never populated by any
code path, which left the Executive Dashboard "Monthly Collections" chart (and
the DSO / receivables-aging KPIs, which key off the payment date) empty even
though thousands of installments were marked paid.

The field is now a computed-stored value derived from the linked invoice's
settlement (reconciliation) date. This migration forces a recomputation for the
records that already exist so history is populated immediately after upgrade.
"""
import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    installments = env['sale.contract.installment'].search([])
    _logger.info("Backfilling payment_date for %s installments ...", len(installments))
    installments._compute_payment_date()
    _logger.info("payment_date backfill complete (%s records).", len(installments))
