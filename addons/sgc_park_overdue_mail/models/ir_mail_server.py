"""Mail server type "n8n Webhook (Outlook)".

parkgroup.ae does not authorise our SMTP relay (SPF), so Gmail rejects mail sent as
renbran@parkgroup.ae through it. A server of this type hands the finished message to an
n8n webhook, which sends it from the renbran@parkgroup.ae mailbox through Microsoft Graph.
smtp_host holds the webhook URL, smtp_pass the shared key (header x-sgc-key).
Only the records that point at such a server use it (the overdue reminder template).
"""
import base64
import smtplib

import requests

from odoo import fields, models


class _N8nSession:
    """Stands in for an smtplib session: send_email() hands over the finished message."""

    def __init__(self, url, key, from_filter, smtp_from):
        self.url = url
        self.key = key or ''
        self.from_filter = from_filter
        self.smtp_from = smtp_from

    def send_message(self, message, from_addr=None, to_addrs=None):
        # ponytail: Graph takes recipients from the To/Cc headers; envelope-only (Bcc) recipients are dropped.
        try:
            resp = requests.post(
                self.url,
                json={'mime': base64.b64encode(message.as_bytes()).decode()},
                headers={'x-sgc-key': self.key},
                timeout=60,
            )
            body = resp.json()
        except (requests.RequestException, ValueError) as e:
            raise smtplib.SMTPException('n8n webhook failed: %s' % e) from e
        # Only an explicit {"sent": true} counts: a wrong key or a workflow error must leave the mail failed.
        if resp.status_code != 200 or not isinstance(body, dict) or body.get('sent') is not True:
            raise smtplib.SMTPException('n8n did not confirm sending (HTTP %s): %s' % (resp.status_code, resp.text[:200]))
        return {}

    def quit(self):
        pass

    close = quit


class IrMailServer(models.Model):
    _inherit = 'ir.mail_server'

    smtp_authentication = fields.Selection(
        selection_add=[('n8n', 'n8n Webhook (Outlook)')], ondelete={'n8n': 'set default'})

    def _connect__(self, host=None, port=None, user=None, password=None, encryption=None,  # noqa: PLW3201
                   smtp_from=None, ssl_certificate=None, ssl_private_key=None, smtp_debug=False,
                   mail_server_id=None, allow_archived=False):
        if not self._disable_send():
            if mail_server_id:
                server = self.sudo().browse(mail_server_id)
            elif not host:
                server = self.sudo()._find_mail_server(smtp_from)[0]
            else:
                server = self.env['ir.mail_server']
            if server.smtp_authentication == 'n8n':
                self._check_forced_mail_server(server, allow_archived, smtp_from)
                return _N8nSession(server.smtp_host, server.smtp_pass, server.from_filter, smtp_from)
        return super()._connect__(
            host, port, user, password, encryption, smtp_from=smtp_from, ssl_certificate=ssl_certificate,
            ssl_private_key=ssl_private_key, smtp_debug=smtp_debug, mail_server_id=mail_server_id,
            allow_archived=allow_archived)
