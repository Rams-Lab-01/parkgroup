# -*- coding: utf-8 -*-
"""19.0.2.110 — keep the fee split fresh with the daily totals refresh.

total_paid_fees has no stored dependency of its own, so the daily cron now
recomputes it together with total paid.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    _logger.info('19.0.2.110: recomputing total paid and fees on every sale contract')
    env = api.Environment(cr, SUPERUSER_ID, {})
    contracts = env['sale.contract'].sudo().search([])
    contracts._compute_total_paid()
    contracts._compute_total_paid_fees()
    env.cr.commit()
    _logger.info('19.0.2.110: recomputed %s contracts', len(contracts))
