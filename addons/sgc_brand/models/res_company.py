from odoo import models
# Reuse the Annual Report's embedded Caladea / Noto Sans @font-face rules (read once per worker):
# the container has no Cambria/Calibri, and wkhtmltopdf cannot fetch fonts by URL.
from odoo.addons.accounting_pdf_reports.report.report_annual import _font_css


class ResCompany(models.Model):
    _inherit = 'res.company'

    def _sgc_font_css(self):
        """ Callable from QWeb as res_company._sgc_font_css(). """
        return _font_css()
