# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""Portal endpoints for the off-plan registration certificate.

Access is restricted twice: the buyer/joint-buyer check below, and the existing
"Portal: Own Purchase" record rule on ``sale.contract`` (the ORM reads here are
``sudo`` on purpose so the certificate binary is reachable, but the ownership
test is explicit and mirrors the rule).
"""

import base64
import logging

from odoo import http, _
from odoo.http import request

_logger = logging.getLogger(__name__)


class OffplanRegistrationPortal(http.Controller):

    def _get_contract(self, contract_id):
        contract = request.env['sale.contract'].sudo().browse(int(contract_id))
        if not contract.exists():
            return None
        partner = request.env.user.partner_id
        allowed = {contract.buyer_id.id, contract.joint_buyer_id.id}
        allowed.discard(False)
        if partner.id not in allowed:
            return None
        return contract

    @http.route([
        '/my/contract/sale/<int:contract_id>/offplan-registration/download',
    ], type='http', auth='user', website=True)
    def offplan_reg_download(self, contract_id, **kwargs):
        contract = self._get_contract(contract_id)
        if not contract or contract.offplan_reg_status != 'issued' \
                or not contract.offplan_reg_portal_visible \
                or not contract.offplan_reg_certificate:
            return request.not_found()
        content = base64.b64decode(contract.offplan_reg_certificate)
        filename = contract.offplan_reg_certificate_filename or (
            '%s-certificate.pdf' % (contract.name or 'registration').replace('/', '-'))
        return request.make_response(content, headers=[
            ('Content-Type', 'application/octet-stream'),
            ('Content-Disposition', http.content_disposition(filename)),
        ])

    @http.route([
        '/my/contract/sale/<int:contract_id>/offplan-registration/request',
    ], type='http', auth='user', website=True, methods=['POST'], csrf=True)
    def offplan_reg_request(self, contract_id, **post):
        contract = self._get_contract(contract_id)
        if not contract:
            return request.not_found()
        if contract.offplan_reg_status == 'issued' and contract.offplan_reg_portal_visible:
            # Already shareable: send them straight to the download.
            return request.redirect(
                '/my/contract/sale/%s/offplan-registration/download' % contract.id)
        partner = request.env.user.partner_id
        log = request.env['offplan.registration.share.log'].sudo().create({
            'contract_id': contract.id,
            'partner_id': partner.id,
            'request_source': 'portal',
            'channel': 'portal',
            'recipient': partner.email or partner.name,
            'status': 'requested',
            'note': post.get('note') or _('Certificate requested from the portal.'),
        })
        officers = contract.sudo()._offplan_reg_users(
            'sgc_offplan_rental_property_management.property_rental_officer')
        summary = _('[OffPlanReg] Certificate requested from portal: %s', contract.name)
        for user in (officers or request.env['res.users']):
            contract.sudo().activity_schedule(
                'mail.mail_activity_data_todo', user_id=user.id,
                summary=summary,
                note=_('Customer %(partner)s requested the off-plan registration '
                       'certificate (log #%(log)s).', partner=partner.display_name,
                       log=log.id))
        return request.redirect('/my/contract/sale/%s' % contract.id)
