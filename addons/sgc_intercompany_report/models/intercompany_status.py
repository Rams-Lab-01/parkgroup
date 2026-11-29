"""Intercompany Status report, rendered by the Heritage dynamic report viewer.

Three sections:

1. Documents: company pair > agreement status > document > the journal
   items of its origin and counterpart moves.
2. GL balances: for each pair of group members, each company's net
   intercompany position with the other at the cut-off (should cancel out),
   and the journal items still unreconciled on each side.
3. Open exceptions by type.

Every line id carries what its drill-down opens (see get_drilldown_action).
Folding is client-side: the whole tree ships in one payload.
"""
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.tools.translate import LazyTranslate

_lt = LazyTranslate(__name__)

RECEIVABLE_PAYABLE = ('asset_receivable', 'liability_payable')


class EhAccountDynamicReport(models.Model):
    _inherit = 'eh.account.dynamic.report'

    # Statuses (agreement, settlement, exceptions) change without touching the
    # ledger version counter the result cache is keyed on, and the data sits
    # behind intercompany record rules: never serve this report from cache.
    # Replaces the base set, which is exactly {analytic_balance} in the installed eh_account_base.
    _EH_ACL_SENSITIVE_HANDLERS = frozenset({
        'eh.account.dynamic.report.handler.analytic_balance',
        'eh.account.dynamic.report.handler.intercompany_status',
    })


class IntercompanyStatusHandler(models.AbstractModel):
    _name = 'eh.account.dynamic.report.handler.intercompany_status'
    _inherit = 'eh.account.dynamic.report.handler'
    _description = "Intercompany Status report handler"

    REPORT_CODE = 'intercompany_status'
    REPORT_NAME = _lt("Intercompany Status")

    _UNSUPPORTED_OPTION_KEYS = frozenset({
        'journal_ids', 'partner_ids', 'account_ids', 'account_type_ids',
        'analytic_account_ids', 'analytic_plan_ids',
        'analytic_column_account_ids', 'analytic_column_plan_ids',
        'presentation_currency_id', 'comparative', 'show_zero',
    })

    VALUE_COLUMNS = ('status', 'documents', 'doc_amount', 'origin', 'counterpart',
                     'difference', 'origin_open', 'counterpart_open')

    @api.model
    def compute(self, options):
        options = dict(options or {})
        for key in self._UNSUPPORTED_OPTION_KEYS:
            options.pop(key, None)
        # A status report is "as of" the cut-off, like the bank reconciliation: an item opened
        # before Date From is still open, so Date From is not used.
        date_to = self._extract_date(options, 'date_to')
        # Never wider than the switcher, whatever the client sends.
        company_ids = [int(c) for c in options.get('company_ids') or [self.env.company.id]
                       if int(c) in self.env.companies.ids]
        posted_only = bool(options.get('posted_only', True))

        lines = []
        doc_totals = self._document_section(lines, company_ids, date_to)
        gl_diff = self._gl_section(lines, company_ids, date_to, posted_only)
        self._exception_section(lines, company_ids)
        return {
            'columns': self._build_columns(),
            'lines': lines,
            'totals': dict(doc_totals, gl_difference=gl_diff),
            'generated_at': fields.Datetime.now().isoformat(),
            'meta': {
                'report_code': self.REPORT_CODE,
                # The PDF prints these: "As at" date and the posted filter actually applied.
                'date_to': date_to.isoformat(),
                'posted_only': posted_only,
                'unsupported_option_keys': sorted(self._UNSUPPORTED_OPTION_KEYS),
                'note': _("Status as of Date To (Date From is not used). GL balances are at "
                          "the cut-off; open items are the journal items still unreconciled today. "
                          "Tick both companies of a pair in the company switcher to compare them."),
            },
        }

    @api.model
    def _build_columns(self):
        return [
            {'expression_label': 'label', 'name': _("Description"), 'figure_type': 'string'},
            {'expression_label': 'status', 'name': _("Status"), 'figure_type': 'string'},
            {'expression_label': 'documents', 'name': _("Docs"), 'figure_type': 'integer'},
            {'expression_label': 'doc_amount', 'name': _("Doc Amount"), 'figure_type': 'monetary'},
            {'expression_label': 'origin', 'name': _("Origin"), 'figure_type': 'monetary'},
            {'expression_label': 'counterpart', 'name': _("Counterpart"), 'figure_type': 'monetary'},
            {'expression_label': 'difference', 'name': _("Difference"), 'figure_type': 'monetary'},
            {'expression_label': 'origin_open', 'name': _("Origin Open"), 'figure_type': 'monetary'},
            {'expression_label': 'counterpart_open', 'name': _("Counterpart Open"), 'figure_type': 'monetary'},
        ]

    # ---- line helpers ----

    def _line(self, line_id, name, level, parent_id=None, unfoldable=False,
              unfolded=False, kind='line', **values):
        columns = []
        for key in self.VALUE_COLUMNS:
            value = values.get(key, '')
            if isinstance(value, float):
                value = self._eh_round_monetary(value)
            columns.append({'expression_label': key, 'value': value})
        line = {'id': line_id, 'name': name, 'level': level, 'columns': columns,
                'unfoldable': unfoldable, 'meta': {'kind': kind}}
        if unfoldable:
            line['unfolded'] = unfolded
        if parent_id:
            line['parent_id'] = parent_id
        return line

    @staticmethod
    def _sum(rows):
        keys = ('documents', 'doc_amount', 'origin', 'counterpart', 'difference', 'origin_open', 'counterpart_open')
        return {k: sum(r[k] for r in rows) for k in keys}

    def _label(self, record, field):
        return dict(record._fields[field]._description_selection(self.env)).get(record[field], record[field])

    # ---- section 1: documents ----

    def _document_section(self, lines, company_ids, date_to):
        domain = [('date', '<=', date_to), '|', ('company_id', 'in', company_ids),
                  ('counterpart_company_id', 'in', company_ids)]
        docs = self.env['intercompany.document'].search(domain, order='date, id')
        header = self._line('docs-header', _("Intercompany documents"), 0, kind='section_header')
        lines.append(header)

        by_pair = defaultdict(lambda: defaultdict(list))
        for doc in docs:
            # sudo: only for the names of companies the user may not be allowed.
            by_pair[(doc.company_id.sudo(), doc.counterpart_company_id.sudo())][doc.agreement_state].append(doc)

        all_rows = []
        for (company, counterpart), by_state in sorted(
                by_pair.items(), key=lambda kv: (kv[0][0].name, kv[0][1].name)):
            pair_id = 'pair-%s-%s' % (company.id, counterpart.id)
            pair_line = self._line(pair_id, '%s → %s' % (company.name, counterpart.name), 1,
                                   parent_id=header['id'], unfoldable=True, unfolded=True,
                                   kind='pair')
            lines.append(pair_line)
            pair_rows = []
            for state, state_docs in sorted(by_state.items()):
                state_id = 'state-%s-%s-%s' % (company.id, counterpart.id, state)
                state_line = self._line(state_id, self._label(state_docs[0], 'agreement_state'), 2,
                                        parent_id=pair_id, unfoldable=True, kind='agreement_state')
                lines.append(state_line)
                rows = [self._document_lines(lines, doc, state_id) for doc in state_docs]
                self._fill(state_line, self._sum(rows))
                pair_rows += rows
            totals = self._sum(pair_rows)
            disputed = sum(len(d) for s, d in by_state.items() if s in ('disputed', 'awaiting_counterpart'))
            self._fill(pair_line, totals, status=_("%s not agreed", disputed) if disputed else _("All agreed"))
            all_rows += pair_rows
        totals = self._sum(all_rows)
        self._fill(header, totals)
        return totals

    def _document_lines(self, lines, doc, parent_id):
        # Only the companies ticked in the switcher are read (the web client drills down within them
        # too); the other side of a pair is marked rather than read or shown as zero.
        readable = self.env.companies
        hidden = []
        origin, counterpart = doc.origin_move_id, doc.counterpart_move_id
        if doc.company_id not in readable:
            hidden.append(doc.company_id.sudo().name)
            origin = origin.browse()
        if doc.counterpart_company_id not in readable:
            hidden.append(doc.counterpart_company_id.sudo().name)
            counterpart = counterpart.browse()
        o_posted = origin.state == 'posted'
        c_posted = counterpart.state == 'posted'
        row = {
            'documents': 1,
            'doc_amount': doc.amount_total,
            'origin': abs(origin.amount_total_signed) if o_posted else 0.0,
            'counterpart': abs(counterpart.amount_total_signed) if c_posted else 0.0,
            'origin_open': self._ic_open(origin, doc.origin_partner_id) if o_posted else 0.0,
            'counterpart_open': self._ic_open(counterpart, doc.counterpart_partner_id) if c_posted else 0.0,
        }
        # An unselected side reads as zero, which is not a disagreement.
        row['difference'] = 0.0 if hidden else row['origin'] - row['counterpart']
        label = '%s · %s' % (doc.name, doc.date)
        if doc.origin_move_id or doc.counterpart_move_id:
            states = [
                _("origin %s", self._label(doc, 'origin_settlement_state').lower()),
                _("counterpart %s", self._label(doc, 'counterpart_settlement_state').lower()),
                _("close %s", self._label(doc, 'group_close_state').lower()),
            ]
        else:
            # Registered from the source references only: nothing booked in Odoo on either side.
            states = [_("No journal entry linked")]
            refs = ' → '.join(r for r in (doc.origin_reference, doc.counterpart_reference) if r)
            if refs:
                label += ' · ' + refs
        status = ' · '.join([self._label(doc, 'agreement_state')] + states
                            + [_("%s not selected", name) for name in hidden])
        doc_id = 'doc-%s' % doc.id
        has_moves = bool(origin or counterpart)
        lines.append(self._line(doc_id, label, 3, parent_id=parent_id,
                                unfoldable=has_moves, kind='document', status=status, **row))
        for side, move in (('origin', origin), ('counterpart', counterpart)):
            for aml in move.line_ids.sorted(lambda l: (l.account_id.code or '', l.id)):
                values = {side: aml.balance}
                if aml.account_id.account_type in RECEIVABLE_PAYABLE:
                    values[side + '_open'] = aml.amount_residual
                lines.append(self._line(
                    'aml-%s-%s' % (doc.id, aml.id),
                    '%s · %s %s' % (move.name, aml.account_id.code or '', aml.account_id.name),
                    4, parent_id=doc_id, kind='journal_item',
                    status=_("%(company)s, %(state)s", company=move.company_id.name,
                             state=self._label(move, 'state')),
                    **values))
        return row

    @staticmethod
    def _ic_open(move, partner):
        # Journal-entry moves keep no residual on the header: the open intercompany amount is what is
        # left on the receivable/payable lines held against the other company's partner.
        ic_lines = move.line_ids.filtered(
            lambda l: l.account_id.account_type in RECEIVABLE_PAYABLE and l.partner_id == partner)
        return abs(sum(ic_lines.mapped('amount_residual')))

    def _fill(self, line, totals, status=''):
        for column in line['columns']:
            key = column['expression_label']
            if key == 'status':
                column['value'] = status
            elif key in totals:
                value = totals[key]
                column['value'] = value if key == 'documents' else self._eh_round_monetary(value)

    # ---- section 2: GL balances between group members ----

    def _gl_section(self, lines, company_ids, date_to, posted_only):
        header = self._line('gl-header', _("Intercompany balances per GL"), 0, kind='section_header')
        lines.append(header)
        total_diff = 0.0
        AML = self.env['account.move.line']
        for group in self.env['intercompany.group'].search([]):
            # sudo: the member rule hides the other company's membership, which a pair needs; journal
            # items are still searched as the user.
            members = group.sudo().member_ids.filtered('active')
            for i, a in enumerate(members):
                for b in members[i + 1:]:
                    if a.company_id.id not in company_ids and b.company_id.id not in company_ids:
                        continue
                    pair_id = 'glpair-%s-%s-%s' % (group.id, a.company_id.id, b.company_id.id)
                    pair_line = self._line(pair_id, '%s ↔ %s' % (a.company_id.name, b.company_id.name),
                                           1, parent_id=header['id'], unfoldable=True,
                                           unfolded=True, kind='gl_pair')
                    lines.append(pair_line)
                    sides = {}
                    for own, other, column in ((a, b, 'origin'), (b, a, 'counterpart')):
                        side_id = 'glside-%s-%s-%s' % (group.id, own.company_id.id, other.company_id.id)
                        if own.company_id not in self.env.companies:
                            # A search would silently return nothing and fake an imbalance.
                            lines.append(self._line(
                                side_id, _("%s books", own.company_id.name), 2,
                                parent_id=pair_id, kind='gl_side', status=_("Company not selected")))
                            continue
                        domain = self._gl_domain(own, other, date_to, posted_only)
                        balance = sum(AML.search(domain).mapped('balance'))
                        open_items = AML.search(domain + [('amount_residual', '!=', 0)],
                                                order='date, id')
                        lines.append(self._line(
                            side_id, _("%(own)s books, with %(other)s", own=own.company_id.name,
                                       other=other.company_id.name),
                            2, parent_id=pair_id, unfoldable=bool(open_items), kind='gl_side',
                            status=_("%s open items", len(open_items)),
                            **{column: balance, column + '_open': sum(open_items.mapped('amount_residual'))}))
                        for aml in open_items:
                            lines.append(self._line(
                                'glaml-%s-%s' % (group.id, aml.id),
                                '%s · %s · %s' % (aml.date, aml.move_id.name, aml.account_id.code or ''),
                                3, parent_id=side_id, kind='journal_item',
                                status=aml.name or '',
                                **{column: aml.balance, column + '_open': aml.amount_residual}))
                        sides[column] = (balance, sum(open_items.mapped('amount_residual')))
                    if len(sides) < 2:
                        self._fill(pair_line, {k + suffix: v[i] for k, v in sides.items()
                                               for i, suffix in enumerate(('', '_open'))},
                                   status=_("Select both companies to compare"))
                        continue
                    # Each side's position with the other must cancel out.
                    diff = sides['origin'][0] + sides['counterpart'][0]
                    total_diff += diff
                    self._fill(pair_line, {
                        'origin': sides['origin'][0], 'counterpart': sides['counterpart'][0],
                        'difference': diff, 'origin_open': sides['origin'][1],
                        'counterpart_open': sides['counterpart'][1],
                    }, status=_("In balance") if self._eh_is_zero_monetary(diff) else _("Out of balance"))
                    if not self._eh_is_zero_monetary(diff):
                        lines.append(self._line(pair_id + '-check', _("Difference to investigate"), 2,
                                                parent_id=pair_id, kind='balance_check', difference=diff))
        self._fill(header, {'difference': total_diff})
        return self._eh_round_monetary(total_diff)

    @api.model
    def _gl_domain(self, own, other, date_to, posted_only):
        accounts = (own.receivable_account_id | own.payable_account_id).ids
        partners = (other.partner_id | other.company_id.partner_id).ids
        domain = [('company_id', '=', own.company_id.id), ('account_id', 'in', accounts),
                  ('partner_id', 'in', partners), ('date', '<=', date_to)]
        if posted_only:
            domain.append(('parent_state', '=', 'posted'))
        else:
            domain.append(('parent_state', '!=', 'cancel'))
        return domain

    # ---- section 3: open exceptions ----

    @api.model
    def _exception_domain(self, company_ids):
        # Exceptions carry no rule of their own: scope them through whatever they hang on.
        return [('state', 'in', ('open', 'in_review')), '|', '|', '|',
                ('document_id.company_id', 'in', company_ids),
                ('document_id.counterpart_company_id', 'in', company_ids),
                ('payment_id.company_id', 'in', company_ids),
                ('close_run_id.group_id.parent_company_id', 'in', company_ids)]

    def _exception_section(self, lines, company_ids):
        exceptions = self.env['intercompany.exception'].search(self._exception_domain(company_ids))
        header = self._line('exc-header', _("Open exceptions"), 0, kind='section_header',
                            documents=len(exceptions))
        lines.append(header)
        by_type = defaultdict(list)
        for exc in exceptions:
            by_type[exc.type].append(exc)
        for exc_type, items in sorted(by_type.items()):
            type_id = 'exctype-%s' % exc_type
            lines.append(self._line(type_id, self._label(items[0], 'type'), 1, parent_id=header['id'],
                                    unfoldable=True, kind='exception_type', documents=len(items)))
            for exc in items:
                status = ' · '.join(filter(None, [
                    self._label(exc, 'state'), self._label(exc, 'severity'),
                    exc.assigned_to.name and _("assigned to %s", exc.assigned_to.name)]))
                lines.append(self._line('exc-%s' % exc.id, exc.name, 2, parent_id=type_id,
                                        kind='exception', status=status))

    # ---- drill-down ----

    def _ids_from(self, line_id, prefix):
        return [int(p) for p in line_id[len(prefix):].split('-') if p.isdigit()]

    @api.model
    def get_drilldown_action(self, options, line_id):
        if not isinstance(line_id, str):
            return None
        if line_id.startswith(('aml-', 'glaml-')):
            return self._act(_("Journal Item"), 'account.move.line',
                             [('id', '=', int(line_id.rsplit('-', 1)[1]))])
        if line_id.startswith('doc-'):
            return {'type': 'ir.actions.act_window', 'res_model': 'intercompany.document',
                    'res_id': int(line_id[4:]), 'views': [(False, 'form')]}
        if line_id.startswith('exc-') and line_id[4:].isdigit():
            return {'type': 'ir.actions.act_window', 'res_model': 'intercompany.exception',
                    'res_id': int(line_id[4:]), 'views': [(False, 'form')]}
        if line_id.startswith('exctype-'):
            return self._act(_("Exceptions"), 'intercompany.exception',
                             [('type', '=', line_id[8:])] + self._exception_domain(self.env.companies.ids))
        if line_id.startswith(('pair-', 'state-')):
            prefix, _sep, rest = line_id.partition('-')
            parts = rest.split('-', 2)
            domain = [('company_id', '=', int(parts[0])), ('counterpart_company_id', '=', int(parts[1]))]
            if prefix == 'state':
                domain.append(('agreement_state', '=', parts[2]))
            domain.append(('date', '<=', self._extract_date(options, 'date_to')))
            return self._act(_("Intercompany Documents"), 'intercompany.document', domain)
        if line_id.startswith('glside-'):
            ids = self._ids_from(line_id, 'glside-')
            # The member lookup below is sudo: only for a group the user can read, own side selected.
            if len(ids) != 3 or ids[1] not in self.env.companies.ids \
                    or not self.env['intercompany.group'].browse(ids[0]).exists():
                return None
            group_id, own_id, other_id = ids
            members = self.env['intercompany.group.member'].sudo().search([
                ('group_id', '=', group_id), ('company_id', 'in', (own_id, other_id))])
            own = members.filtered(lambda m: m.company_id.id == own_id)[:1]
            other = members.filtered(lambda m: m.company_id.id == other_id)[:1]
            date_to = self._extract_date(options, 'date_to')
            return self._act(_("Intercompany Journal Items"), 'account.move.line',
                             self._gl_domain(own, other, date_to, options.get('posted_only', True)))
        return None

    @staticmethod
    def _act(name, model, domain):
        return {'type': 'ir.actions.act_window', 'name': name, 'res_model': model,
                'views': [(False, 'list'), (False, 'form')], 'domain': domain}
