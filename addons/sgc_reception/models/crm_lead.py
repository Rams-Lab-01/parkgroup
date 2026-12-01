from markupsafe import Markup

from odoo import api, fields, models
from odoo.tools import email_normalize, format_datetime

SOURCES = {"walk_in": "Walk-in", "phone": "Call", "open_house": "Open House"}


def phone_key(env, phone):
    """'050 123 4567' and '+971 50 123 4567' must find the same person: E.164 with the company country."""
    if not phone or sum(c.isdigit() for c in phone) < 7:
        return None
    return env["res.partner"]._phone_format(number=phone, country=env.company.country_id) or phone


class CrmLead(models.Model):
    _inherit = "crm.lead"

    @api.model
    def _reception_find(self, phone=None, email=None):
        """Open (not won, not lost) lead with this phone or email, newest first."""
        parts = []
        phone = phone_key(self.env, phone)
        if phone:
            parts.append([("phone_sanitized", "=", phone)])
        email = email_normalize(email or "")
        if email:
            parts.append([("email_normalized", "=", email)])
        if not parts:
            return self.browse()
        domain = parts[0] if len(parts) == 1 else ["|"] + parts[0] + parts[1]
        return self.sudo().search(domain + [("stage_id.is_won", "=", False)], order="create_date desc", limit=1)

    @api.model
    def _reception_capture(self, name, phone=None, email=None, channel="walk_in", partner=None,
                           unit=None, project=None, note=None):
        """Lead for a front-desk enquiry. Returns (lead, created).

        An open lead with the same phone or email gets a note instead of a duplicate. A new lead is
        created unassigned on the Sales team so the hourly auto-assignment gives it to a sales
        manager; created as the receptionist (create_uid) so they can see it, but with sudo because
        the receptionist has no sales rights.
        """
        text = self._reception_text(name, channel, unit, project, note)
        interest = (unit and unit.display_name) or (project and project.display_name) or ""
        lead = self._reception_find(phone, email)
        if lead:
            lead._reception_note(text)
            return lead, False
        Source = self.env["utm.source"].sudo()
        source = Source.search([("name", "=", SOURCES[channel])], limit=1) or Source.create({"name": SOURCES[channel]})
        team = self.env.ref("sales_team.team_sales_department", raise_if_not_found=False)
        lead = self.sudo().with_context(mail_create_nosubscribe=True).create({
            "name": "%s: %s%s" % (SOURCES[channel], name, " - %s" % interest if interest else ""),
            "contact_name": name,
            "phone": phone,
            "email_from": email,
            "partner_id": partner.id if partner else False,
            "property_id": unit.id if unit else False,
            "source_id": source.id,
            "team_id": team.id if team else False,
            "user_id": False,  # the default is the creator: leave it to the auto-assignment
        })
        lead._reception_note(text)
        return lead, True

    @api.model
    def _reception_text(self, name, channel, unit=None, project=None, note=None):
        when = format_datetime(self.env, fields.Datetime.now(), dt_format="medium")
        what = {"walk_in": "visited reception", "phone": "called reception",
                "open_house": "attended an open house"}[channel]
        interest = (unit and unit.display_name) or (project and project.display_name) or ""
        return Markup("<p>%s %s on %s%s.</p>%s") % (
            name, what, when, Markup(" &mdash; interested in %s") % interest if interest else "",
            Markup("<p>%s</p>") % note if note else "")

    def _reception_note(self, text):
        """Internal note on the lead; its sales manager is notified."""
        self.ensure_one()
        self.sudo().message_post(body=text, message_type="comment", subtype_xmlid="mail.mt_note",
                                 partner_ids=self.sudo().user_id.partner_id.ids)
