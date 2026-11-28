# -*- coding: utf-8 -*-
import re

from odoo import api, fields, models, _


class IntercompanyBackfillWizard(models.TransientModel):
    _name = 'intercompany.backfill.wizard'
    _description = 'Intercompany Backfill Preview'
    _transient = True

    group_id = fields.Many2one(
        'intercompany.group', required=True,
    )
    origin_company_id = fields.Many2one(
        'res.company', string='Origin Company', required=True,
    )
    counterpart_company_id = fields.Many2one(
        'res.company', string='Counterpart Company', required=True,
    )
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)

    origin_count = fields.Integer(readonly=True)
    counterpart_count = fields.Integer(readonly=True)
    matched_count = fields.Integer(readonly=True)
    missing_count = fields.Integer(readonly=True)
    ambiguous_count = fields.Integer(readonly=True)
    origin_total = fields.Monetary(
        currency_field='currency_id', readonly=True,
    )
    counterpart_total = fields.Monetary(
        currency_field='currency_id', readonly=True,
    )
    currency_id = fields.Many2one(
        'res.currency', related='group_id.currency_id', store=True,
    )
    preview = fields.Text(readonly=True)
    state = fields.Selection(
        [('draft', 'Draft'), ('previewed', 'Previewed')],
        default='draft', required=True,
    )

    def _origin_partner(self):
        member = self.env['intercompany.group.member'].search([
            ('group_id', '=', self.group_id.id),
            ('company_id', '=', self.counterpart_company_id.id),
        ], limit=1)
        return member.partner_id

    def _counterpart_partner(self):
        member = self.env['intercompany.group.member'].search([
            ('group_id', '=', self.group_id.id),
            ('company_id', '=', self.origin_company_id.id),
        ], limit=1)
        return member.partner_id

    @api.model
    def _extract_unit(self, move):
        for line in move.invoice_line_ids:
            match = re.search(
                r'Unit\s+([0-9A-Za-z\-]+)', line.name or '',
            )
            if match:
                return match.group(1)
        return False

    def action_preview(self):
        self.ensure_one()
        origin_partner = self._origin_partner()
        counterpart_partner = self._counterpart_partner()
        if not origin_partner or not counterpart_partner:
            from odoo.exceptions import UserError
            raise UserError(_(
                'Map both companies to partners in the group members first.',
            ))

        origin_moves = self.env['account.move'].search([
            ('company_id', '=', self.origin_company_id.id),
            ('partner_id', '=', origin_partner.id),
            ('move_type', '=', 'out_invoice'),
            ('state', '=', 'posted'),
            ('date', '>=', self.date_from),
            ('date', '<=', self.date_to),
        ])
        counterpart_moves = self.env['account.move'].search([
            ('company_id', '=', self.counterpart_company_id.id),
            ('partner_id', '=', counterpart_partner.id),
            ('move_type', '=', 'in_invoice'),
            ('state', '=', 'posted'),
            ('date', '>=', self.date_from),
            ('date', '<=', self.date_to),
        ])

        lines = [
            _('Origin documents: %(count)s | total %(total)s') % {
                'count': len(origin_moves),
                'total': sum(origin_moves.mapped('amount_total')),
            },
            _('Counterpart documents: %(count)s | total %(total)s') % {
                'count': len(counterpart_moves),
                'total': sum(counterpart_moves.mapped('amount_total')),
            },
            _('Difference: %(difference)s') % {
                'difference': (
                    sum(origin_moves.mapped('amount_total'))
                    - sum(counterpart_moves.mapped('amount_total'))
                ),
            },
            '',
        ]

        matched = 0
        missing = 0
        ambiguous = 0
        matched_counterpart_ids = set()

        for move in origin_moves:
            unit = self._extract_unit(move)
            candidates = [
                candidate
                for candidate in counterpart_moves
                if self._extract_unit(candidate) == unit and unit
            ]
            if not candidates:
                candidates = [
                    candidate
                    for candidate in counterpart_moves
                    if candidate.amount_total == move.amount_total
                ]
            if len(candidates) == 1:
                candidate = candidates[0]
                matched += 1
                matched_counterpart_ids.add(candidate.id)
                lines.append(_(
                    'MATCH | %(origin)s | %(counterpart)s | '
                    'origin %(oa)s | counterpart %(ca)s | diff %(diff)s',
                ) % {
                    'origin': move.name,
                    'counterpart': candidate.name,
                    'oa': move.amount_total,
                    'ca': candidate.amount_total,
                    'diff': move.amount_total - candidate.amount_total,
                })
            elif len(candidates) > 1:
                ambiguous += 1
                lines.append(_(
                    'AMBIGUOUS | %(origin)s | %(count)s candidates',
                ) % {
                    'origin': move.name,
                    'count': len(candidates),
                })
            else:
                missing += 1
                lines.append(_(
                    'MISSING | %(origin)s | unit %(unit)s | %(amount)s',
                ) % {
                    'origin': move.name,
                    'unit': unit or '-',
                    'amount': move.amount_total,
                })

        unmatched_counterpart = [
            move for move in counterpart_moves
            if move.id not in matched_counterpart_ids
        ]
        if unmatched_counterpart:
            lines.append('')
            lines.append(_('Unmatched counterpart documents:'))
            for move in unmatched_counterpart:
                lines.append(_(
                    'UNMATCHED | %(name)s | %(amount)s',
                ) % {
                    'name': move.name,
                    'amount': move.amount_total,
                })

        self.write({
            'origin_count': len(origin_moves),
            'counterpart_count': len(counterpart_moves),
            'matched_count': matched,
            'missing_count': missing,
            'ambiguous_count': ambiguous,
            'origin_total': sum(origin_moves.mapped('amount_total')),
            'counterpart_total': sum(counterpart_moves.mapped('amount_total')),
            'preview': '\n'.join(lines),
            'state': 'previewed',
        })
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }