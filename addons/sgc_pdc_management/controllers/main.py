import io
import re
import zipfile

from odoo import http
from odoo.http import content_disposition, request
from odoo.tools.safe_eval import safe_eval, time

# model -> report printed once per record into the ZIP
REPORTS = {
    'sgc.pdc.cheque': 'sgc_pdc_management.action_report_pdc_receipt',
    'sgc.pdc.batch': 'sgc_pdc_management.action_report_pdc_batch',
    'account.payment': 'account.action_report_payment_receipt',
}
ZIP_MAX = 500


def receipts_zip(env, model, ids):
    """One PDF per record, named like the report's own download name. Runs as the current user, so
    record rules and access rights apply to every record."""
    records = env[model].browse(ids[:ZIP_MAX]).exists()
    records.check_access('read')
    report = env.ref(REPORTS[model])
    buf, used = io.BytesIO(), set()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for rec in records:
            pdf, _fmt = env['ir.actions.report']._render_qweb_pdf(report, [rec.id])
            try:
                name = safe_eval(report.print_report_name, {'object': rec, 'time': time}) if report.print_report_name else ''
            except Exception:  # a broken report name must not stop the download
                name = ''
            name = re.sub(r'[^\w.-]+', '_', name or rec.display_name or str(rec.id)).strip('_')
            unique, n = name, 1
            while unique in used:
                n += 1
                unique = '%s_%s' % (name, n)
            used.add(unique)
            zf.writestr(unique + '.pdf', pdf)
    return buf.getvalue()


class PdcReceipts(http.Controller):

    @http.route('/sgc_pdc/receipts/zip', type='http', auth='user', methods=['GET'])
    def receipts_zip(self, model, ids='', **kw):
        if model not in REPORTS:
            raise request.not_found()
        record_ids = [int(i) for i in ids.split(',') if i.strip().isdigit()]
        data = receipts_zip(request.env, model, record_ids)
        return request.make_response(data, headers=[
            ('Content-Type', 'application/zip'),
            ('Content-Disposition', content_disposition('%s-receipts.zip' % model.replace('.', '-'))),
        ])
