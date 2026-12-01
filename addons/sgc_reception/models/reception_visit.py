from datetime import datetime, time, timedelta

import pytz

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import email_normalize

from .crm_lead import phone_key

VISITOR_TYPES = [
    ("buyer", "Walk-in buyer"),
    ("guest", "Invited guest"),
    ("broker", "Broker"),
    ("supplier", "Supplier"),
    ("interview", "Interview"),
    ("delivery", "Delivery"),
    ("other", "Other"),
]


def day_start(env, day):
    """UTC (naive) datetime of local midnight starting `day`, in the user's timezone (Dubai by default)."""
    tz = pytz.timezone(env.user.tz or env.company.partner_id.tz or "Asia/Dubai")
    return tz.localize(datetime.combine(day, time.min)).astimezone(pytz.utc).replace(tzinfo=None)


class ReceptionVisit(models.Model):
    _name = "reception.visit"
    _description = "Reception visit"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "check_in desc, expected_at desc, id desc"

    name = fields.Char("Visitor", required=True, tracking=True)
    phone = fields.Char()
    email = fields.Char()
    company_name = fields.Char("Visitor's company")
    partner_id = fields.Many2one("res.partner", "Contact", index=True)
    visitor_type = fields.Selection(VISITOR_TYPES, "Type", required=True, default="buyer", tracking=True)
    host_id = fields.Many2one("hr.employee", "Visiting", tracking=True)
    purpose = fields.Char()
    project_id = fields.Many2one("property.project", "Project of interest")
    property_id = fields.Many2one("property.details", "Unit of interest",
                                  domain="[('project_id', '=?', project_id)]")
    state = fields.Selection([
        ("expected", "Expected"),
        ("checked_in", "On the floor"),
        ("checked_out", "Left"),
        ("no_show", "No show"),
    ], default="expected", required=True, tracking=True, index=True)
    expected_at = fields.Datetime("Expected at")
    check_in = fields.Datetime(readonly=True)
    check_out = fields.Datetime(readonly=True)
    duration = fields.Float("Hours on the floor", compute="_compute_duration")
    badge = fields.Char("Badge no.")
    note = fields.Text()
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    # receptionists cannot open other people's leads: show what they need through related fields (read as sudo)
    lead_id = fields.Many2one("crm.lead", "Lead", readonly=True, index=True)
    lead_name = fields.Char(related="lead_id.name", string="Lead ")
    lead_user_id = fields.Many2one(related="lead_id.user_id", string="Sales manager")
    lead_stage = fields.Char(related="lead_id.stage_id.name", string="Lead stage")

    @api.depends("check_in", "check_out")
    def _compute_duration(self):
        now = fields.Datetime.now()
        for visit in self:
            end = visit.check_out or now
            visit.duration = (end - visit.check_in).total_seconds() / 3600 if visit.check_in else 0.0

    def _find_partner(self):
        self.ensure_one()
        domain = []
        email = email_normalize(self.email or "")
        if email:
            domain = [("email_normalized", "=", email)]
        elif phone_key(self.env, self.phone):
            domain = [("phone_sanitized", "=", phone_key(self.env, self.phone))]
        return self.env["res.partner"].search(domain, limit=1) if domain else self.env["res.partner"]

    @api.onchange("phone", "email")
    def _onchange_contact(self):
        if not self.partner_id:
            partner = self._find_partner()
            if partner:
                self.partner_id = partner
                self.name = self.name or partner.name
                self.company_name = self.company_name or (partner.parent_id.name or "")

    @api.onchange("partner_id")
    def _onchange_partner(self):
        if self.partner_id:
            self.name = self.name or self.partner_id.name
            self.phone = self.phone or self.partner_id.phone
            self.email = self.email or self.partner_id.email

    @api.model_create_multi
    def create(self, vals_list):
        visits = super().create(vals_list)
        for visit in visits:
            if not visit.partner_id:
                visit.partner_id = visit._find_partner()
        arrived = visits.filtered(lambda v: v.state == "checked_in")
        arrived.filtered(lambda v: not v.check_in).write({"check_in": fields.Datetime.now()})
        arrived._on_arrival()
        return visits

    def _on_arrival(self):
        """Tell the host; a buyer with an open lead goes on that lead and its sales manager is told."""
        self._notify_host()
        Lead = self.env["crm.lead"]
        for visit in self.filtered(lambda v: v.visitor_type == "buyer" and not v.lead_id):
            lead = Lead._reception_find(visit.phone, visit.email)
            if lead:
                visit.lead_id = lead
                lead._reception_note(Lead._reception_text(visit.name, "walk_in", visit.property_id,
                                                          visit.project_id, visit.purpose))

    def _notify_host(self):
        for visit in self.filtered("host_id"):
            host = visit.host_id.sudo()
            partner = host.user_id.partner_id or host.work_contact_id
            if partner:
                visit.message_notify(
                    partner_ids=partner.ids,
                    subject=_("%s is at reception", visit.name),
                    body=Markup("<p>%s</p>") % _("%(visitor)s%(company)s is at reception to see you.",
                                                 visitor=visit.name,
                                                 company=" (%s)" % visit.company_name if visit.company_name else ""),
                )

    def action_check_in(self):
        todo = self.filtered(lambda v: v.state in ("expected", "no_show"))
        todo.write({"state": "checked_in", "check_in": fields.Datetime.now(), "check_out": False})
        todo._on_arrival()

    def action_check_out(self):
        self.filtered(lambda v: v.state == "checked_in").write({"state": "checked_out", "check_out": fields.Datetime.now()})

    def action_no_show(self):
        self.filtered(lambda v: v.state == "expected").write({"state": "no_show"})

    def action_create_lead(self):
        self.ensure_one()
        if self.lead_id:
            raise UserError(_("This visit already has a lead: %s (%s).", self.lead_name, self.lead_user_id.name or _("not assigned yet")))
        lead, created = self.env["crm.lead"]._reception_capture(
            self.name, self.phone, self.email, "walk_in", self.partner_id, self.property_id, self.project_id, self.purpose)
        self.lead_id = lead
        return self._lead_notification(lead, created)

    @api.model
    def _lead_notification(self, lead, created, close=False):
        if created:
            msg = _("Lead created. It goes to a sales manager at the next hourly assignment.")
        else:
            msg = _("%(name)s already has an open lead with %(rm)s. No new lead was made; %(rm)s has been told.",
                    name=lead.contact_name or lead.partner_id.name or lead.name,
                    rm=lead.user_id.name or _("the Sales team"))
        return {"type": "ir.actions.client", "tag": "display_notification",
                "params": {"message": msg, "type": "success" if created else "info", "sticky": not created,
                           "next": {"type": "ir.actions.act_window_close"} if close
                           else {"type": "ir.actions.client", "tag": "soft_reload"}}}

    @api.model
    def _cron_close_day(self):
        """Visits from before today: expected -> no show, still on the floor -> left at end of that day."""
        start = day_start(self.env, fields.Date.context_today(self))
        self.search([("state", "=", "expected"), ("expected_at", "<", start)]).write({"state": "no_show"})
        for visit in self.search([("state", "=", "checked_in"), ("check_in", "<", start)]):
            visit.write({"state": "checked_out", "check_out": start - timedelta(seconds=1)})
            visit.message_post(body=_("Not checked out at reception; closed automatically at the end of the day."))


class ReceptionLeadWizard(models.TransientModel):
    _name = "reception.lead.wizard"
    _description = "New lead from reception"

    channel = fields.Selection([("walk_in", "Walk-in (check in now)"), ("phone", "Phone call")],
                               required=True, default="walk_in")
    name = fields.Char("Name", required=True)
    phone = fields.Char()
    email = fields.Char()
    project_id = fields.Many2one("property.project", "Project of interest")
    property_id = fields.Many2one("property.details", "Unit of interest", domain="[('project_id', '=?', project_id)]")
    host_id = fields.Many2one("hr.employee", "Visiting")
    note = fields.Text()

    def action_confirm(self):
        self.ensure_one()
        if self.channel == "walk_in":
            visit = self.env["reception.visit"].create({
                "name": self.name, "phone": self.phone, "email": self.email, "visitor_type": "buyer",
                "project_id": self.project_id.id, "property_id": self.property_id.id, "host_id": self.host_id.id,
                "purpose": self.note, "state": "checked_in",
            })
            if visit.lead_id:  # an open lead already had the visit noted on arrival
                return visit._lead_notification(visit.lead_id, False, close=True)
            lead, created = self.env["crm.lead"]._reception_capture(
                visit.name, visit.phone, visit.email, "walk_in", visit.partner_id, visit.property_id,
                visit.project_id, visit.purpose)
            visit.lead_id = lead
            return visit._lead_notification(lead, created, close=True)
        partner = self.env["reception.visit"].new({"phone": self.phone, "email": self.email})._find_partner()
        lead, created = self.env["crm.lead"]._reception_capture(
            self.name, self.phone, self.email, "phone", partner, self.property_id, self.project_id, self.note)
        return self.env["reception.visit"]._lead_notification(lead, created, close=True)
