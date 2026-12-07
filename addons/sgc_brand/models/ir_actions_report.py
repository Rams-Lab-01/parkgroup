from odoo import models

# wkhtmltopdf loads the merged header/footer of ALL records on every page, so one run over
# n records costs ~n^2 (81 PDC receipts: 250 s). Chunks keep it linear (~0.6 s a record).
PDF_CHUNK = 10


class IrActionsReport(models.Model):
    _inherit = 'ir.actions.report'

    def _render_qweb_pdf_prepare_streams(self, report_ref, data, res_ids=None):
        if not res_ids or len(res_ids) <= PDF_CHUNK or len(res_ids) != len(set(res_ids)):
            return super()._render_qweb_pdf_prepare_streams(report_ref, data, res_ids=res_ids)
        merged = {}
        for i in range(0, len(res_ids), PDF_CHUNK):
            part = super()._render_qweb_pdf_prepare_streams(report_ref, data, res_ids=res_ids[i:i + PDF_CHUNK])
            if False in part:
                # this report could not be split per record: render it in one go, as Odoo would
                return super()._render_qweb_pdf_prepare_streams(report_ref, data, res_ids=res_ids)
            merged.update(part)
        return merged
