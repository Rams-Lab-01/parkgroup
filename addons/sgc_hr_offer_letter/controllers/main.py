import binascii

from werkzeug.exceptions import NotFound

from odoo import _, http
from odoo.exceptions import UserError, ValidationError
from odoo.http import request
from odoo.tools import consteq


def _client_ip():
    """Signer's address. pgre.sgctech.ai runs host nginx -> pgre_clone_web nginx -> Odoo, each appending
    to X-Forwarded-For, so the entry the outer proxy wrote (second from the end) is the real client;
    anything before it is client-supplied and not trusted."""
    # ponytail: tied to this two-proxy chain; with one proxy + proxy_mode, use remote_addr
    hops = [h.strip() for h in request.httprequest.headers.get('X-Forwarded-For', '').split(',') if h.strip()]
    return hops[-2] if len(hops) >= 2 else request.httprequest.remote_addr


class OfferLetterPortal(http.Controller):
    """Candidate side of the offer letter. The candidate has no Odoo account: every route needs the
    applicant's access token, checked here even for logged-in users, so only the link holder can sign."""

    def _offer(self, applicant_id, access_token):
        applicant = request.env['hr.applicant'].sudo().browse(applicant_id).exists()
        if not (applicant and access_token and applicant.access_token
                and applicant.offer_state != 'draft' and consteq(applicant.access_token, access_token)):
            raise NotFound()
        return applicant

    @http.route('/offer/<int:applicant_id>', type='http', auth='public', website=True, sitemap=False)
    def offer_page(self, applicant_id, access_token=None, message=None, **kw):
        applicant = self._offer(applicant_id, access_token)
        response = request.render('sgc_hr_offer_letter.portal_offer', {
            'o': applicant, 'message': message, 'access_token': access_token,
            'can_sign': applicant._offer_can_sign(), 'expired': applicant._offer_expired(),
        })
        response.headers['X-Robots-Tag'] = 'noindex, nofollow'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Cache-Control'] = 'no-store'
        return response

    @http.route('/offer/<int:applicant_id>/pdf', type='http', auth='public', website=True, sitemap=False)
    def offer_pdf(self, applicant_id, access_token=None, download=None, **kw):
        applicant = self._offer(applicant_id, access_token)
        if applicant.offer_state == 'signed' and applicant.offer_signed_pdf_id:
            pdf = applicant.offer_signed_pdf_id.raw  # the frozen signed copy, never a re-render
            name = applicant.offer_signed_pdf_id.name
        else:
            pdf = request.env['ir.actions.report'].sudo()._render_qweb_pdf(
                'sgc_hr_offer_letter.action_report_offer_letter', applicant.ids)[0]
            name = f"{(applicant.offer_ref or '').replace('/', '-')} - Offer Letter.pdf"
        disposition = 'attachment' if download else 'inline'
        return request.make_response(pdf, headers=[
            ('Content-Type', 'application/pdf'),
            ('Content-Disposition', http.content_disposition(name, disposition_type=disposition)),
            ('Cache-Control', 'no-store'), ('X-Robots-Tag', 'noindex, nofollow'),
        ])

    @http.route('/offer/<int:applicant_id>/accept', type='jsonrpc', auth='public', website=True)
    def offer_accept(self, applicant_id, access_token=None, name=None, signature=None, **kw):
        access_token = access_token or request.httprequest.args.get('access_token')
        try:
            applicant = self._offer(applicant_id, access_token)
        except NotFound:
            return {'error': _('This offer link is not valid.')}
        try:
            applicant._offer_accept(name, signature, ip=_client_ip(),
                                    agent=request.httprequest.user_agent.string)
        except (UserError, ValidationError) as e:
            request.env.cr.rollback()
            return {'error': e.args[0]}
        except (TypeError, ValueError, binascii.Error):
            request.env.cr.rollback()
            return {'error': _('Invalid signature data.')}
        return {'force_refresh': True,
                'redirect_url': applicant.get_portal_url(query_string='&message=signed')}

    @http.route('/offer/<int:applicant_id>/decline', type='http', auth='public', website=True,
                methods=['POST'], sitemap=False)
    def offer_decline(self, applicant_id, access_token=None, reason=None, **kw):
        applicant = self._offer(applicant_id, access_token)
        try:
            applicant._offer_decline(reason)
            message = 'declined'
        except UserError:
            request.env.cr.rollback()
            message = 'closed'
        return request.redirect(applicant.get_portal_url(query_string=f'&message={message}'))
