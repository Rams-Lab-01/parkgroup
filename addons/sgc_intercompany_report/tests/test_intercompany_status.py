from odoo import fields
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestIntercompanyStatus(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        Company = cls.env['res.company']
        cls.co_a, cls.co_b = Company.browse(68), Company.browse(1)
        Account = cls.env['account.account']
        cls.receivable = Account.browse(2128)
        cls.payable = Account.browse(3642)
        cls.revenue = Account.browse(2219)
        cls.partner_a = cls.env['res.partner'].create({'name': 'IC Report Test A', 'is_company': True})
        cls.partner_b = cls.env['res.partner'].create({'name': 'IC Report Test B', 'is_company': True})
        member = lambda company, partner: (0, 0, {
            'company_id': company.id, 'partner_id': partner.id,
            'receivable_account_id': cls.receivable.id, 'payable_account_id': cls.payable.id})
        cls.group = cls.env['intercompany.group'].create({
            'name': 'IC Report Test', 'code': 'ICRT', 'parent_company_id': cls.co_a.id,
            'currency_id': cls.co_a.currency_id.id,
            'member_ids': [member(cls.co_a, cls.partner_a), member(cls.co_b, cls.partner_b)],
        })
        ttype = cls.env['intercompany.transaction.type'].create({
            'code': 'ICRT', 'name': 'IC Report Test', 'document_type': 'out_invoice'})
        cls.doc = cls.env['intercompany.document'].create({
            'group_id': cls.group.id, 'company_id': cls.co_a.id, 'counterpart_company_id': cls.co_b.id,
            'origin_partner_id': cls.partner_b.id, 'counterpart_partner_id': cls.partner_a.id,
            'transaction_type_id': ttype.id, 'amount_untaxed': 500.0, 'amount_total': 500.0,
        })
        cls.exception = cls.env['intercompany.exception'].create({
            'name': 'IC report test exception', 'document_id': cls.doc.id, 'type': 'manual_review'})
        journal = cls.env['account.journal'].search([
            ('type', '=', 'general'), ('company_id', '=', cls.co_a.id)], limit=1)
        # Company A books a receivable on company B that B never records: open and out of balance.
        move = cls.env['account.move'].with_company(cls.co_a).create({
            'journal_id': journal.id, 'date': fields.Date.today(), 'line_ids': [
                (0, 0, {'account_id': cls.receivable.id, 'partner_id': cls.partner_b.id,
                        'name': 'IC report test', 'debit': 1234.0}),
                (0, 0, {'account_id': cls.revenue.id, 'name': 'IC report test', 'credit': 1234.0}),
            ]})
        move.action_post()
        cls.aml = move.line_ids.filtered(lambda l: l.account_id == cls.receivable)
        cls.handler = cls.env['eh.account.dynamic.report.handler.intercompany_status']
        cls.options = dict(cls.handler.build_default_options(), company_ids=[cls.co_a.id, cls.co_b.id])

    def _lines(self):
        result = self.handler.compute(self.options)
        return {line['id']: line for line in result['lines']}, result

    def _value(self, line, key):
        return next(c['value'] for c in line['columns'] if c['expression_label'] == key)

    def test_sections_status_and_unique_ids(self):
        lines, result = self._lines()
        self.assertEqual(len(lines), len(result['lines']), "line ids must be unique for folding")
        doc_line = lines['doc-%s' % self.doc.id]
        self.assertIn('Awaiting Counterpart', self._value(doc_line, 'status'))
        # No journal entry on either side: the document's own amount shows, not a row of zeros.
        self.assertIn('No journal entry linked', self._value(doc_line, 'status'))
        self.assertEqual(self._value(doc_line, 'doc_amount'), 500.0)
        self.assertEqual(doc_line['parent_id'], 'state-68-1-awaiting_counterpart')
        self.assertIn('pair-68-1', lines)
        self.assertIn('exc-%s' % self.exception.id, lines)

    def test_unreconciled_item_and_balance_check(self):
        lines, _result = self._lines()
        item = lines['glaml-%s-%s' % (self.group.id, self.aml.id)]
        self.assertEqual(item['parent_id'], 'glside-%s-68-1' % self.group.id)
        self.assertEqual(self._value(item, 'origin_open'), 1234.0)
        pair = lines['glpair-%s-68-1' % self.group.id]
        self.assertEqual(self._value(pair, 'status'), 'Out of balance')
        self.assertIn('glpair-%s-68-1-check' % self.group.id, lines)

    def test_drilldowns_reach_the_records(self):
        act = self.handler.get_drilldown_action(self.options, 'doc-%s' % self.doc.id)
        self.assertEqual((act['res_model'], act['res_id']), ('intercompany.document', self.doc.id))
        act = self.handler.get_drilldown_action(self.options, 'glaml-%s-%s' % (self.group.id, self.aml.id))
        self.assertEqual(self.env[act['res_model']].search(act['domain']), self.aml)
        act = self.handler.get_drilldown_action(self.options, 'glside-%s-68-1' % self.group.id)
        self.assertIn(self.aml, self.env[act['res_model']].search(act['domain']))
        act = self.handler.get_drilldown_action(self.options, 'state-68-1-awaiting_counterpart')
        self.assertIn(self.doc, self.env[act['res_model']].search(act['domain']))
        act = self.handler.get_drilldown_action(self.options, 'exc-%s' % self.exception.id)
        self.assertEqual(act['res_id'], self.exception.id)

    def test_viewer_renders_json_and_xlsx(self):
        report = self.env.ref('sgc_intercompany_report.report_intercompany_status')
        payload = report.render(self.options)
        self.assertTrue(any(l['id'] == 'doc-%s' % self.doc.id for l in payload['lines']))
        self.assertTrue(report.render_xlsx(self.options))

    def _assert_other_side_not_selected(self, handler):
        # Reading company A's entries outside the switcher used to raise an AccessError (documents)
        # or come back empty and fake an imbalance (GL).
        lines = {l['id']: l for l in handler.compute(self.options)['lines']}
        self.assertEqual(self._value(lines['glside-%s-68-1' % self.group.id], 'status'),
                         'Company not selected')
        self.assertEqual(self._value(lines['glpair-%s-68-1' % self.group.id], 'status'),
                         'Select both companies to compare')
        self.assertIn('not selected', self._value(lines['doc-%s' % self.doc.id], 'status'))
        return lines

    def test_switcher_on_one_company_marks_the_other_side(self):
        self._assert_other_side_not_selected(self.handler.with_context(allowed_company_ids=self.co_b.ids))

    def test_exceptions_and_drilldowns_stay_in_scope(self):
        loose = self.env['intercompany.exception'].create({
            'name': 'IC report test, no company link', 'type': 'manual_review'})
        lines, _result = self._lines()
        self.assertNotIn('exc-%s' % loose.id, lines)
        self.assertIsNone(self.handler.get_drilldown_action(self.options, 'glside-%s-68' % self.group.id))

    def test_user_without_the_other_company(self):
        user = self.env['res.users'].create({
            'name': 'IC report one company', 'login': 'ic_report_one_co',
            'company_id': self.co_b.id, 'company_ids': [(6, 0, self.co_b.ids)],
            'group_ids': [(6, 0, [self.env.ref('account.group_account_readonly').id,
                                  self.env.ref('sgc_intercompany.group_intercompany_user').id])],
        })
        handler = self.handler.with_user(user).with_context(allowed_company_ids=self.co_b.ids)
        self._assert_other_side_not_selected(handler)
        # Their own side still drills into its journal items, matched against the other company.
        act = handler.get_drilldown_action(self.options, 'glside-%s-1-68' % self.group.id)
        self.assertIn(('partner_id', 'in', (self.partner_a | self.co_a.partner_id).ids), act['domain'])
