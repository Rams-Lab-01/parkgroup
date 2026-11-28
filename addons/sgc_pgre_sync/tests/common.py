# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Shared fixture for the PGRE sync test suite: a fake remote client plus the
minimum local accounting structure (journal, partner, receivable account) and
canned source payloads shaped exactly like pgre search_read output.
"""

import unittest
import uuid

from odoo import fields
from odoo.tests import common, tagged

# A per-run suffix keeps the canned documents unique. The duplicate guards key
# on the legacy document name, so fixed names ('P-001', 'INV/2026/0001') were
# recognised as already migrated when the suite ran against a production clone
# that carries the originals: the sync found a twin and created nothing, and
# every test that inspects the mirror failed.
# Letters only: a tag like '51B25625' parses as year 51 and trips Odoo's
# sequence/date alignment check.
RUN_TAG = uuid.uuid4().hex[:8].upper().translate(str.maketrans('0123456789', 'GHIJKLMNOP'))
SRC_MOVE_NAME = 'SYNC-INV-%s' % RUN_TAG
SRC_ENTRY_NAME = 'SYNC-MISC-%s' % RUN_TAG
SRC_PAYMENT_NAME = 'SYNC-P-%s' % RUN_TAG

# Canned PGRE-side ids used across the tests
SRC_JOURNAL_ID = 701
SRC_BANK_JOURNAL_ID = 702
SRC_PARTNER_ID = 9001
SRC_NEW_PARTNER_ID = 9002
SRC_RECEIVABLE_ID = 3001
SRC_INCOME_ID = 3002
SRC_MOVE_ID = 5001
SRC_MOVE_LINE_ID = 61001
SRC_MOVE_LINE_2_ID = 61002
SRC_PAYMENT_ID = 7001
SRC_MISC_JOURNAL_ID = 703
SRC_ENTRY_LINE_DEBIT_ID = 61011
SRC_ENTRY_LINE_CREDIT_ID = 61012
SRC_ENTRY_MOVE_ID = 5002

# Source labels; setUpClass gives the bound local records the same names,
# since a binding whose names disagree is not trusted (owner rule).
SRC_COMPANY = [1, 'PARK HOMES INTERNATIONAL REAL ESTATE LLC']
ACCOUNT_LABELS = {SRC_RECEIVABLE_ID: 'Accounts Receivable', SRC_INCOME_ID: 'Income'}


def source_move(state='draft', line_ids=(SRC_MOVE_LINE_ID,), write_date='2026-10-07 08:00:00'):
    lines = list(line_ids)
    return {
        'id': SRC_MOVE_ID,
        'name': SRC_MOVE_NAME,
        'move_type': 'out_invoice',
        'state': state,
        'date': '2026-10-07',
        'invoice_date': '2026-10-07',
        'invoice_date_due': '2026-10-21',
        'ref': 'INV-5001',
        'partner_id': [SRC_PARTNER_ID, 'Test Buyer'],
        'journal_id': [SRC_JOURNAL_ID, 'PGRESync Customer Invoices'],
        'currency_id': [1, 'AED'],
        'company_id': SRC_COMPANY,
        'amount_total': 1000.0,
        'invoice_line_ids': lines,
        'line_ids': [],
        'write_date': write_date,
    }


def source_move_line(line_id=SRC_MOVE_LINE_ID, name='Unit sale', quantity=1.0,
                     price_unit=1000.0, account_id=SRC_INCOME_ID):
    return {
        'id': line_id,
        'name': name,
        'quantity': quantity,
        'price_unit': price_unit,
        'account_id': [account_id, ACCOUNT_LABELS[account_id]],
        'tax_ids': [],
        'product_id': False,
        'display_type': 'product',
        'date': '2026-10-07',
        'price_subtotal': quantity * price_unit,
        'price_total': quantity * price_unit,
        'currency_id': [1, 'AED'],
        'write_date': '2026-10-07 08:00:00',
    }


def source_entry_move(state='draft', write_date='2026-10-07 08:00:00'):
    """A journal entry whose value lives in debit/credit, not qty x price.

    The same line ids appear in invoice_line_ids and line_ids, mirroring what
    pgre returns for entries - that overlap used to duplicate mirror lines.
    """
    lines = [SRC_ENTRY_LINE_DEBIT_ID, SRC_ENTRY_LINE_CREDIT_ID]
    return {
        'id': SRC_ENTRY_MOVE_ID,
        'name': SRC_ENTRY_NAME,
        'move_type': 'entry',
        'state': state,
        'date': '2026-10-07',
        'ref': 'MISC-5002',
        'partner_id': [SRC_PARTNER_ID, 'Test Buyer'],
        'journal_id': [SRC_MISC_JOURNAL_ID, 'PGRESync Misc'],
        'currency_id': [1, 'AED'],
        'company_id': SRC_COMPANY,
        'invoice_line_ids': lines,
        'line_ids': lines,
        'write_date': write_date,
    }


def source_entry_line(line_id=SRC_ENTRY_LINE_DEBIT_ID,
                      account_id=SRC_RECEIVABLE_ID, debit=0.0, credit=0.0,
                      name='Entry side'):
    return {
        'id': line_id,
        'name': name,
        'quantity': 1.0,
        'price_unit': 0.0,
        'account_id': [account_id, ACCOUNT_LABELS[account_id]],
        'tax_ids': [],
        'product_id': False,
        'display_type': 'product',
        'date': '2026-10-07',
        'debit': debit,
        'credit': credit,
        'currency_id': [1, 'AED'],
        'write_date': '2026-10-07 08:00:00',
    }


def source_payment(state='draft', write_date='2026-10-07 09:00:00'):
    return {
        'id': SRC_PAYMENT_ID,
        'name': SRC_PAYMENT_NAME,
        'payment_type': 'inbound',
        'partner_type': 'customer',
        'partner_id': [SRC_PARTNER_ID, 'Test Buyer'],
        'amount': 500.0,
        'currency_id': [1, 'AED'],
        'date': '2026-10-07',
        'journal_id': [SRC_BANK_JOURNAL_ID, 'PGRESync Bank'],
        'memo': 'Rcpt 5001',
        'ref': '',
        'company_id': SRC_COMPANY,
        'state': state,
        'write_date': write_date,
    }


class FakeClient:
    """Offline stand-in for PgreRemote with canned search_read/read results."""

    def __init__(self, moves=None, move_lines=None, payments=None, templates=None):
        self.moves = moves or []
        self.move_lines = move_lines or []
        self.payments = payments or []
        self.templates = templates or {}
        self.authenticated = False

    def authenticate(self):
        self.authenticated = True
        return 2

    def call(self, model, method, args, kwargs=None):
        raise AssertionError('FakeClient.call should not be used by the applier')

    def search_read(self, model, domain, fields, order=None, batch=500):
        if model == 'account.move':
            return list(self.moves)
        if model == 'account.payment':
            return list(self.payments)
        return []

    def read(self, model, ids, fields):
        if model == 'product.template':
            return [dict(self.templates[i]) for i in ids if i in self.templates]
        rows = {'account.move': self.moves, 'account.payment': self.payments,
                'account.move.line': self.move_lines}.get(model, [])
        wanted = set(ids)
        return [dict(row) for row in rows if row['id'] in wanted]


@tagged('post_install', '-at_install')
class PgreSyncCommon(common.TransactionCase):
    """Base class: local journal + partner + bindings for the canned ids."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # This suite replays a clean migration with canned legacy names. On a
        # production clone those names already exist as migrated rows
        # (find_migrated_twin swallows the fixture), producing 20+ failures
        # that say nothing about the code. Skip loudly and run the suite on a
        # dedicated empty database instead.
        if cls.env['pgre.sync.binding'].sudo().search_count([]):
            raise unittest.SkipTest(
                'sgc_pgre_sync tests need a dedicated database: this one '
                'already carries migrated PGRE bindings.')
        cls.company = cls.env.company
        cls.company.name = SRC_COMPANY[1]

        cls.journal = cls.env['account.journal'].create({
            'name': 'PGRESync Customer Invoices',
            'code': 'SYNCT',
            'type': 'sale',
            'company_id': cls.company.id,
        })
        cls.bank_journal = cls.env['account.journal'].create({
            'name': 'PGRESync Bank',
            'code': 'SYNBR',
            'type': 'bank',
            'company_id': cls.company.id,
        })
        cls.misc_journal = cls.env['account.journal'].create({
            'name': 'PGRESync Misc',
            'code': 'SYNMI',
            'type': 'general',
            'company_id': cls.company.id,
        })
        cls.buyer = cls.env['res.partner'].create({'name': 'Test Buyer'})
        cls.receivable = cls.env['account.account'].search(
            [('account_type', '=', 'asset_receivable'),
             ('company_ids', 'in', cls.company.id)], limit=1)
        if not cls.receivable:
            cls.receivable = cls.env['account.account'].search(
                [('account_type', '=', 'asset_receivable')], limit=1)
        assert cls.receivable, 'No receivable account in the test chart'
        cls.income = cls.env['account.account'].search(
            [('account_type', '=', 'income'),
             ('company_ids', 'in', cls.company.id)], limit=1)
        if not cls.income:
            cls.income = cls.env['account.account'].search(
                [('account_type', '=', 'income')], limit=1)
        assert cls.income, 'No income account in the test chart'
        cls.receivable.name = ACCOUNT_LABELS[SRC_RECEIVABLE_ID]
        cls.income.name = ACCOUNT_LABELS[SRC_INCOME_ID]

        Binding = cls.env['pgre.sync.binding']
        cls.binding = lambda: Binding  # noqa: E731  (handy accessor in tests)
        Binding.bind('account.journal', SRC_JOURNAL_ID, cls.journal.id, False)
        Binding.bind('account.journal', SRC_BANK_JOURNAL_ID, cls.bank_journal.id, False)
        Binding.bind('account.journal', SRC_MISC_JOURNAL_ID, cls.misc_journal.id, False)
        Binding.bind('res.partner', SRC_PARTNER_ID, cls.buyer.id, False)
        Binding.bind('account.account', SRC_RECEIVABLE_ID, cls.receivable.id, False)
        Binding.bind('account.account', SRC_INCOME_ID, cls.income.id, False)
        # currency: bind AED id 1 to the company currency
        Binding.bind('res.currency', 1, cls.company.currency_id.id, False)

        cls._params = cls.env['ir.config_parameter'].sudo()
        cls._set_param('pgre_sync.enabled', 'True')
        cls._set_param('pgre_sync.dry_run', 'False')

    def _book_migrated_entry(self, name, ref='', amount=1000.0, partner=None, journal=None):
        """A posted journal entry the bulk migration loaded under a new local number."""
        partner = partner or self.buyer
        move = self.env['account.move'].sudo().create({
            'name': name, 'date': '2026-10-07', 'move_type': 'entry',
            'journal_id': (journal or self.misc_journal).id, 'company_id': self.company.id,
            'partner_id': partner.id, 'ref': ref,
            'line_ids': [
                (0, 0, {'account_id': self.receivable.id, 'partner_id': partner.id, 'debit': amount}),
                (0, 0, {'account_id': self.income.id, 'credit': amount}),
            ],
        })
        move.action_post()
        return move

    @classmethod
    def _set_param(cls, key, value):
        existing = cls._params.search([('key', '=', key)], limit=1)
        if existing:
            existing.value = value
        else:
            cls._params.create({'key': key, 'value': value})

    @classmethod
    def tearDownClass(cls):
        for key in ('pgre_sync.enabled', 'pgre_sync.dry_run'):
            cls._params.search([('key', '=', key)]).unlink()
        super().tearDownClass()

    def _applier(self, fake, dry_run=False):
        from odoo.addons.sgc_pgre_sync.services.applier import PgreApplier
        return PgreApplier(self.env, fake, dry_run=dry_run)

    @classmethod
    def unique_pgre_id(cls, model):
        """An id that cannot clash with the rows a production clone already holds.

        The binding table is unique per (model, pgre_id); canned ids (4242, 777)
        exist there on a clone, so the test that asserts the constraint tripped
        on a real row instead.
        """
        last = cls.env['pgre.sync.binding'].sudo().search(
            [('model', '=', model)], order='pgre_id desc', limit=1)
        return (last.pgre_id or 0) + 1000
