from urllib.parse import quote

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import email_normalize, format_datetime

from .crm_lead import phone_key


class EventEvent(models.Model):
    _inherit = "event.event"

    project_id = fields.Many2one("property.project", "Project")
    invite_ids = fields.One2many("reception.invite", "event_id", "Invitations")
    invite_count = fields.Integer("Invited", compute="_compute_open_house_results", compute_sudo=True)
    rsvp_count = fields.Integer("RSVP", compute="_compute_open_house_results", compute_sudo=True)
    oh_lead_count = fields.Integer("Open house leads", compute="_compute_open_house_results", compute_sudo=True)
    deal_count = fields.Integer("Deals after", compute="_compute_open_house_results", compute_sudo=True,
                                help="Contracts (EOI onwards) on this event's leads, signed after the event started.")

    @api.depends("invite_ids", "registration_ids.state", "registration_ids.lead_id")
    def _compute_open_house_results(self):
        Contract = self.env["sale.contract"].sudo()
        for event in self:
            regs = event.registration_ids
            leads = regs.lead_id
            event.invite_count = len(event.invite_ids)
            event.rsvp_count = len(regs.filtered(lambda r: r.state in ("open", "done")))
            event.oh_lead_count = len(leads)
            event.deal_count = Contract.search_count([
                ("lead_id", "in", leads.ids), ("state", "!=", "cancelled"),
                ("create_date", ">=", event.date_begin)]) if leads and event.date_begin else 0

    def _check_rsvp_page(self):
        unpublished = self.filtered(lambda e: not e.is_published)
        if unpublished:
            raise UserError(_("Publish %s on the website first: the invitation links to its RSVP page.",
                              ", ".join(unpublished.mapped("name"))))

    def action_publish_rsvp(self):
        """Receptionists have no website publishing rights: the RSVP page of an open house is theirs to open."""
        self.check_access("write")
        self.sudo().is_published = True

    def action_unpublish_rsvp(self):
        self.check_access("write")
        self.sudo().is_published = False

    def action_invite(self):
        self.ensure_one()
        self._check_rsvp_page()
        return {"type": "ir.actions.act_window", "res_model": "reception.invite.wizard", "view_mode": "form",
                "target": "new", "name": _("Invite guests"), "context": {"default_event_id": self.id}}

    def action_view_invites(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("sgc_reception.action_invites")
        action.update(domain=[("event_id", "=", self.id)], context={"default_event_id": self.id})
        return action

    def action_checkin_desk(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("sgc_reception.action_checkin_desk")
        action.update(domain=[("event_id", "=", self.id)], name=_("Check-in: %s", self.name),
                      context={"default_event_id": self.id, "default_state": "open"})
        return action


class EventRegistration(models.Model):
    _inherit = "event.registration"

    lead_id = fields.Many2one("crm.lead", "Lead", readonly=True, index="btree_not_null", copy=False)
    lead_user_id = fields.Many2one(related="lead_id.user_id", string="Sales manager")

    @api.model_create_multi
    def create(self, vals_list):
        regs = super().create(vals_list)
        regs._link_invites()
        regs.filtered(lambda r: r.state == "done")._open_house_lead()
        return regs

    def write(self, vals):
        arriving = self.filtered(lambda r: r.state != "done") if vals.get("state") == "done" else self.browse()
        res = super().write(vals)
        if arriving:
            arriving._open_house_lead()
        if "email" in vals or "partner_id" in vals:
            self._link_invites()
        return res

    def _link_invites(self):
        """An RSVP from the website finds the invitation it answers (same event, same email or contact)."""
        Invite = self.env["reception.invite"].sudo()
        for reg in self:
            email = email_normalize(reg.email or "")
            domain = [("event_id", "=", reg.event_id.id), ("registration_id", "=", False)]
            match = []
            if email:
                match.append([("email_normalized", "=", email)])
            if reg.partner_id:
                match.append([("partner_id", "=", reg.partner_id.id)])
            if not match:
                continue
            invite = Invite.search(domain + (match[0] if len(match) == 1 else ["|"] + match[0] + match[1]), limit=1)
            if invite:
                invite.registration_id = reg

    def _open_house_lead(self):
        """Attended: the guest becomes (or goes on) a lead for their sales manager."""
        Lead = self.env["crm.lead"]
        for reg in self.filtered(lambda r: not r.lead_id):
            event = reg.event_id.sudo()
            invite = self.env["reception.invite"].sudo().search([("registration_id", "=", reg.id)], limit=1)
            lead = invite.lead_id
            if lead:
                lead._reception_note(Lead._reception_text(reg.name, "open_house", project=event.project_id,
                                                          note=_("Open house: %s", event.name)))
            else:
                lead, _created = Lead._reception_capture(reg.name, reg.phone, reg.email, "open_house",
                                                         reg.partner_id, None, event.project_id,
                                                         _("Open house: %s", event.name))
            reg.sudo().lead_id = lead
            if invite and not invite.lead_id:
                invite.lead_id = lead


class ReceptionInvite(models.Model):
    _name = "reception.invite"
    _description = "Open house invitation"
    _order = "event_id desc, name"

    event_id = fields.Many2one("event.event", "Open house", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="event_id.company_id", store=True)
    name = fields.Char(required=True)
    email = fields.Char()
    email_normalized = fields.Char(compute="_compute_email_normalized", store=True, index=True)
    phone = fields.Char()
    partner_id = fields.Many2one("res.partner", "Contact", index="btree_not_null")
    lead_id = fields.Many2one("crm.lead", "Lead", readonly=True, index="btree_not_null")
    lead_user_id = fields.Many2one(related="lead_id.user_id", string="Sales manager")
    registration_id = fields.Many2one("event.registration", "RSVP", readonly=True, index="btree_not_null")
    state = fields.Selection([("invited", "Invited"), ("registered", "Confirmed"), ("attended", "Attended"),
                              ("cancelled", "Declined")], compute="_compute_state", store=True, index=True)
    sent_on = fields.Datetime("Sent", readonly=True)
    sent_by = fields.Selection([("email", "Email"), ("whatsapp", "WhatsApp")], readonly=True)
    date_text = fields.Char(compute="_compute_texts")
    rsvp_url = fields.Char("RSVP link", compute="_compute_texts")

    @api.depends("email")
    def _compute_email_normalized(self):
        for invite in self:
            invite.email_normalized = email_normalize(invite.email or "") or False

    @api.depends("registration_id.state")
    def _compute_state(self):
        states = {"draft": "registered", "open": "registered", "done": "attended", "cancel": "cancelled"}
        for invite in self:
            invite.state = states.get(invite.registration_id.state, "invited")

    def _compute_texts(self):
        for invite in self:
            event = invite.event_id
            invite.date_text = format_datetime(self.env, event.date_begin, tz=event.date_tz,
                                               dt_format="EEEE d MMMM, h:mm a") if event.date_begin else ""
            invite.rsvp_url = event.event_share_url or ""

    @api.model_create_multi
    def create(self, vals_list):
        invites = super().create(vals_list)
        Reg = self.env["event.registration"].sudo()
        for invite in invites.filtered("email_normalized"):  # invited after they already registered
            reg = Reg.search([("event_id", "=", invite.event_id.id), ("email", "=ilike", invite.email_normalized)], limit=1)
            if reg and not self.sudo().search_count([("registration_id", "=", reg.id)]):
                invite.registration_id = reg
        return invites

    def _message(self):
        self.ensure_one()
        event = self.event_id
        where = _(" at %s", event.address_id.display_name) if event.address_id else ""
        return _("Dear %(name)s, you are invited to %(event)s on %(date)s%(where)s. Please confirm your place here: %(url)s",
                 name=self.name, event=event.name, date=self.date_text, where=where, url=self.rsvp_url)

    def action_send_email(self):
        todo = self.filtered("email")
        if not todo:
            raise UserError(_("None of the selected invitations has an email address."))
        todo.event_id._check_rsvp_page()
        template = self.env.ref("sgc_reception.mail_template_invite")
        for invite in todo:
            template.send_mail(invite.id)
        todo.write({"sent_on": fields.Datetime.now(), "sent_by": "email"})
        return {"type": "ir.actions.client", "tag": "display_notification",
                "params": {"type": "success", "message": _("%s invitation email(s) queued.", len(todo)),
                           "next": {"type": "ir.actions.client", "tag": "soft_reload"}}}

    def action_whatsapp(self):
        self.ensure_one()
        number = phone_key(self.env, self.phone)
        if not number:
            raise UserError(_("%s has no usable phone number.", self.name))
        self.event_id._check_rsvp_page()
        self.write({"sent_on": fields.Datetime.now(), "sent_by": "whatsapp"})
        digits = "".join(c for c in number if c.isdigit())
        return {"type": "ir.actions.act_url", "target": "new",
                "url": "https://wa.me/%s?text=%s" % (digits, quote(self._message()))}


class ReceptionInviteWizard(models.TransientModel):
    _name = "reception.invite.wizard"
    _description = "Invite guests to an open house"

    event_id = fields.Many2one("event.event", "Open house", required=True)
    use_leads = fields.Boolean("CRM leads", default=True)
    lead_project_ids = fields.Many2many("property.project", "reception_invite_wiz_lead_project_rel",
                                        string="Interested in project")
    lead_stage_ids = fields.Many2many("crm.stage", string="In stage")
    lead_tag_ids = fields.Many2many("crm.tag", string="With tag")
    buyer_project_ids = fields.Many2many("property.project", "reception_invite_wiz_buyer_project_rel",
                                         string="Buyers of project")
    partner_category_ids = fields.Many2many("res.partner.category", string="Contacts tagged")
    partner_ids = fields.Many2many("res.partner", string="These contacts")
    recipient_count = fields.Integer("New invitations", compute="_compute_recipient_count")

    @api.depends("event_id", "use_leads", "lead_project_ids", "lead_stage_ids", "lead_tag_ids",
                 "buyer_project_ids", "partner_category_ids", "partner_ids")
    def _compute_recipient_count(self):
        for wizard in self:
            wizard.recipient_count = len(wizard._recipients()) if wizard.event_id else 0

    def _recipients(self):
        """New guests for the event: one per person (email, phone or contact), opted-out emails left out."""
        self.ensure_one()
        people = []
        if self.use_leads:
            domain = [("type", "in", ("lead", "opportunity"))]
            if self.lead_project_ids:
                domain.append(("property_id.project_id", "in", self.lead_project_ids.ids))
            if self.lead_stage_ids:
                domain.append(("stage_id", "in", self.lead_stage_ids.ids))
            if self.lead_tag_ids:
                domain.append(("tag_ids", "in", self.lead_tag_ids.ids))
            for lead in self.env["crm.lead"].sudo().search(domain, limit=5000):
                people.append({"name": lead.contact_name or lead.partner_id.name or lead.name,
                               "email": lead.email_from, "phone": lead.phone,
                               "partner_id": lead.partner_id.id, "lead_id": lead.id})
        partners = self.partner_ids
        if self.buyer_project_ids:
            partners |= self.env["sale.contract"].sudo().search([
                ("property_id.project_id", "in", self.buyer_project_ids.ids), ("state", "!=", "cancelled")]).buyer_id
        if self.partner_category_ids:
            partners |= self.env["res.partner"].sudo().search([("category_id", "in", self.partner_category_ids.ids)])
        for partner in partners.sudo():
            people.append({"name": partner.name, "email": partner.email, "phone": partner.phone,
                           "partner_id": partner.id, "lead_id": False})

        blacklisted = set(self.env["mail.blacklist"].sudo().search([]).mapped("email"))
        seen = set()
        for invite in self.event_id.invite_ids:
            seen |= {k for k in (invite.email_normalized, phone_key(self.env, invite.phone),
                                 invite.partner_id and "p%s" % invite.partner_id.id) if k}
        out = []
        for person in people:
            email = email_normalize(person["email"] or "") or None
            keys = {k for k in (email, phone_key(self.env, person["phone"]),
                                person["partner_id"] and "p%s" % person["partner_id"]) if k}
            if not (email or phone_key(self.env, person["phone"])) or keys & seen or (email and email in blacklisted):
                continue
            seen |= keys
            out.append(dict(person, email=person["email"] or False, phone=person["phone"] or False,
                            event_id=self.event_id.id))
        return out

    def action_create(self):
        self.ensure_one()
        self.event_id._check_rsvp_page()
        self.env["reception.invite"].create(self._recipients())
        return self.event_id.action_view_invites()
