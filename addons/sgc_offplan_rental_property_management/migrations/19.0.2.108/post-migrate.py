# -*- coding: utf-8 -*-
"""19.0.2.108 — Total Paid reads the money that settled the unit's invoices.

Until now Total Paid was the face value of every receipt ever registered
against the unit. A receipt that never reached the unit's invoices (an EOI
payment on a contract that was later cancelled), or that only partly reached
them, still counted in full - so several units showed more paid than their
selling price, and the payment receipt carried a "Total paid to date" that
did not match the receipt it was printed for.

Total Paid is now the cash settled on the unit's invoices, with the fee
invoices (DLD, admin, registration, Oqood) broken out in total_paid_fees so
a unit that is fully paid does not read as over-paid.

This migration recomputes the stored totals for every contract.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    _logger.info('19.0.2.108: recomputing total paid on every sale contract')
    env = api.Environment(cr, SUPERUSER_ID, {})
    contracts = env['sale.contract'].sudo().search([])
    contracts._compute_total_paid()
    contracts._compute_total_paid_fees()
    env.cr.commit()
    _logger.info('19.0.2.108: recomputed %s contracts', len(contracts))
