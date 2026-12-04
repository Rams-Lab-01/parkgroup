# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Journal Items tab: a draft payment shows its lines, they can be edited on
the form, and posting keeps the edited entry."""

from odoo.tests import Form, tagged

from .common import SgcComplianceCase


@tagged('post_install', '-at_install')
class TestJournalItems(SgcComplianceCase):

    def test_edit_lines_on_draft_then_post(self):
        partner = self.env['res.partner'].create({'name': 'SGC Journal Items Buyer'})
        pay = self.env['account.payment'].create({
            'payment_type': 'inbound', 'partner_type': 'customer', 'partner_id': partner.id,
            'amount': 100.0, 'journal_id': self.journal.id})
        move = pay.move_id
        self.assertEqual((pay.state, move.state, len(pay.sgc_line_ids)), ('draft', 'draft', 2))

        other = self.env['account.account'].search([
            ('account_type', '=', 'income'), ('company_ids', 'in', self.Company.id)], limit=1)
        counterpart = pay.sgc_line_ids.filtered(lambda l: l.account_id == pay.destination_account_id)
        with Form(pay) as form:
            with form.sgc_line_ids.edit(list(pay.sgc_line_ids).index(counterpart)) as line:
                line.credit = 60.0
            with form.sgc_line_ids.new() as line:
                line.account_id = other
                line.credit = 40.0
        self.assertEqual(sum(move.line_ids.filtered(lambda l: l.account_id == other).mapped('credit')), 40.0)

        pay.action_post()
        self.assertEqual(pay.move_id, move)
        self.assertEqual(move.state, 'posted')
        self.assertEqual(sorted(move.line_ids.mapped('credit')), [0.0, 40.0, 60.0])

    def test_button_gives_an_old_draft_its_entry(self):
        pay = self.env['account.payment'].create({
            'payment_type': 'outbound', 'partner_type': 'supplier', 'amount': 50.0,
            'journal_id': self.journal.id})
        pay.move_id.unlink()
        self.assertFalse(pay.move_id)
        pay.action_sgc_prepare_journal_items()
        self.assertEqual(len(pay.sgc_line_ids), 2)
