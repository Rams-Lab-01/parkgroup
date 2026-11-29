from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestFinancialLetterhead(TransactionCase):

    def _arch(self, xmlid):
        return self.env.ref(xmlid).get_combined_arch()

    def test_templates_keep_the_shell_and_use_the_letterhead(self):
        # Odoo 19 needs <main> from web.html_container to cut a PDF into pages.
        for xmlid in ('eh_account_dynamic_reports.report_dynamic_pdf_template', 'account.report_statement'):
            arch = self._arch(xmlid)
            self.assertIn('t-call="web.html_container"', arch, xmlid)
            self.assertIn('t-call="sgc_brand.layout"', arch, xmlid)
            self.assertNotIn('eh_account_base.eh_clean_layout', arch, xmlid)
        self.assertNotIn('eh_account_base.eh_report_header', self._arch(
            'eh_account_dynamic_reports.report_dynamic_pdf_template'))
        bill = self._arch('account.report_original_vendor_bill')
        self.assertIn('t-call="web.html_container"', bill)
        self.assertNotIn('sgc_brand.layout', bill)

    def test_paperformats_leave_room_for_the_letterhead(self):
        for xmlid in ('eh_account_dynamic_reports.paperformat_eh_dynamic_report',
                      'account.paperformat_euro_bank_statement',
                      'om_account_reconcile.paperformat_bank_reconciliation'):
            pf = self.env.ref(xmlid)
            self.assertGreaterEqual(pf.margin_top - pf.header_spacing, 38, xmlid)

    def test_heritage_pdf_renders_with_letterhead(self):
        report = self.env['eh.account.dynamic.report'].search([('code', '=', 'trial_balance')], limit=1)
        options = self.env[report.handler_model].build_default_options()
        # Under the test runner Odoo returns the report HTML instead of running wkhtmltopdf.
        html = report._eh_render_pdf_ephemeral(options)
        html = html.decode() if isinstance(html, bytes) else str(html)
        self.assertIn('sgc-brand', html)
        self.assertIn('<main', html)
        self.assertNotIn('ERP Heritage Accounting Suite', html)
