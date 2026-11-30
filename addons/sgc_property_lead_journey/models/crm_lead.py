# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

# Stages a lead may only leave (forward) once a contact is logged on it.
EARLY_STAGES = ("New Lead", "No Answer")
FIRST_CONTACT_SUMMARY = "First contact overdue"


class CrmLead(models.Model):
    """CRM lead/opportunity — the single spine of the property-sale journey.

    Adds the contract smart buttons and, crucially, the *reverse* linkage to the
    property-management sale instruments (EOI / booking / SPA) that previously
    never pointed back at the lead.
    """
    _inherit = "crm.lead"

    # ── The property sale instruments, viewed from the lead ──────────────
    contract_ids = fields.One2many(
        "sale.contract", "lead_id", string="Sale Contracts")
    eoi_contract_ids = fields.One2many(
        "sale.contract", "lead_id", string="EOI / Reservations",
        domain=[("state", "=", "eoi")])
    booking_contract_ids = fields.One2many(
        "sale.contract", "lead_id", string="Booked Contracts",
        domain=[("state", "in", ("booked", "confirmed", "spa_issued"))])
    signed_contract_ids = fields.One2many(
        "sale.contract", "lead_id", string="Signed SPA Contracts",
        domain=[("state", "in", ("spa_signed", "certificate_issued", "in_progress", "handover"))])

    contract_count = fields.Integer(
        string="Contracts", compute="_compute_contract_counts")
    eoi_count = fields.Integer(
        string="EOIs", compute="_compute_contract_counts")
    booking_count = fields.Integer(
        string="Bookings", compute="_compute_contract_counts")
    signed_count = fields.Integer(
        string="Signed SPAs", compute="_compute_contract_counts")

    # ── Journey SLA / internal control ───────────────────────────────────
    journey_days_in_stage = fields.Integer(
        string="Days in Stage", compute="_compute_journey_days_in_stage",
        help="Days since this lead last changed stage. Used by the pipeline "
             "SLA monitor to surface stalled deals.")
    sla_reassign_count = fields.Integer(
        string="Reassigned (not contacted)", copy=False, readonly=True,
        help="Times the first-contact monitor passed this lead to another "
             "salesperson because nobody contacted it in time.")

    # ─────────────────────────────────────────────────────────────────────
    # Owner and stage rules
    # ─────────────────────────────────────────────────────────────────────
    @api.model_create_multi
    def create(self, vals_list):
        # Website inquiries are created as the Public user, who then became the
        # lead's salesperson and hid it from everyone. No owner instead, so
        # the team's automatic assignment picks it up.
        if self.env.user._is_public() or self.env.user.share:
            for vals in vals_list:
                vals.setdefault("user_id", False)
        for vals in vals_list:
            user = vals.get("user_id") and self.env["res.users"].browse(vals["user_id"])
            if user and (user._is_public() or user.share):
                vals["user_id"] = False
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("stage_id"):
            self._journey_check_stage_move(self.env["crm.stage"].browse(vals["stage_id"]),
                                           unit_set="property_id" in vals and bool(vals["property_id"]))
        return super().write(vals)

    def _journey_has_contact_log(self):
        """A logged touch by a person: a completed activity (e.g. a Call marked
        done) or a note/message written in the chatter by an internal user."""
        self.ensure_one()
        return bool(self.env["mail.message"].sudo().search_count([
            ("model", "=", "crm.lead"), ("res_id", "=", self.id),
            "|", ("mail_activity_type_id", "!=", False),
                 "&", ("message_type", "=", "comment"), ("author_id.user_ids.share", "=", False),
        ], limit=1))

    def _journey_check_stage_move(self, new_stage, unit_set=False):
        """Forward moves need proof of work: leaving New Lead / No Answer needs a
        logged contact, and Qualified or later needs the unit. Moving back is
        always allowed. System writes (sync as superuser, contract-driven
        stage changes, imports) are not checked."""
        ctx = self.env.context
        if self.env.su or ctx.get("sgc_journey_sync") or ctx.get("install_mode") or ctx.get("import_file"):
            return
        qualified = self._journey_stage("Qualified")
        for lead in self:
            old = lead.stage_id
            if not old or old == new_stage or new_stage.sequence <= old.sequence:
                continue
            if old.name in EARLY_STAGES and not lead._journey_has_contact_log():
                raise UserError(_(
                    "%(lead)s: log the contact first.\n\nBefore moving a lead out of "
                    "%(stage)s, mark the Call activity done (or log a note) with what "
                    "happened.", lead=lead.display_name, stage=old.name))
            if qualified and new_stage.sequence >= qualified.sequence and not (unit_set or lead.property_id):
                raise UserError(_(
                    "%(lead)s: set the unit (Property) first.\n\nA lead can only be "
                    "%(stage)s once we know which unit the client wants.",
                    lead=lead.display_name, stage=new_stage.name))

    # ─────────────────────────────────────────────────────────────────────
    # Computes
    # ─────────────────────────────────────────────────────────────────────
    @api.depends("contract_ids.state")
    def _compute_contract_counts(self):
        for lead in self:
            contracts = lead.contract_ids
            lead.contract_count = len(contracts)
            lead.eoi_count = len(contracts.filtered(lambda c: c.state == "eoi"))
            lead.booking_count = len(contracts.filtered(
                lambda c: c.state in ("booked", "confirmed", "spa_issued")))
            lead.signed_count = len(contracts.filtered(
                lambda c: c.state in ("spa_signed", "certificate_issued", "in_progress", "handover")))

    @api.depends("date_last_stage_update")
    def _compute_journey_days_in_stage(self):
        today = fields.Date.context_today(self)
        for lead in self:
            stamp = lead.date_last_stage_update
            lead.journey_days_in_stage = (
                (today - stamp.date()).days if stamp else 0)

    # ─────────────────────────────────────────────────────────────────────
    # Portable stage resolution (no hardcoded ids — same contract as the
    # dashboard resolver, so it survives any tenant's stage numbering).
    # ─────────────────────────────────────────────────────────────────────
    @api.model
    def _journey_stage(self, *names):
        Stage = self.env["crm.stage"]
        for name in names:
            stage = Stage.search([("name", "=", name)], limit=1)
            if stage:
                return stage
        return Stage.browse()

    # ─────────────────────────────────────────────────────────────────────
    # Smart-button actions
    # ─────────────────────────────────────────────────────────────────────
    def _contract_action(self, name, domain):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": name,
            "res_model": "sale.contract",
            "view_mode": "list,form",
            "domain": [("lead_id", "=", self.id)] + list(domain),
            "context": {
                "default_lead_id": self.id,
                "default_property_id": self.property_id.id or False,
                "default_buyer_id": self.partner_id.id or False,
                "search_default_group_by_state": 1,
            },
            "target": "current",
        }

    def action_view_contracts(self):
        return self._contract_action(_("Sale Contracts"), [])

    def action_view_eoi_contracts(self):
        return self._contract_action(
            _("EOI / Reservations"), [("state", "=", "eoi")])

    def action_view_booking_contracts(self):
        return self._contract_action(
            _("Bookings"), [("state", "in", ("booked", "confirmed", "spa_issued"))])

    def action_view_signed_contracts(self):
        return self._contract_action(
            _("Signed SPAs"), [("state", "in", ("spa_signed", "certificate_issued", "in_progress", "handover"))])

    # ─────────────────────────────────────────────────────────────────────
    # Journey launch points (carry the lead into the EOI/booking wizard)
    # ─────────────────────────────────────────────────────────────────────
    def action_register_eoi(self):
        """Open the EOI wizard pre-filled with this lead's property/buyer and
        carrying the lead so the created contract links straight back."""
        self.ensure_one()
        if not self.property_id:
            from odoo.exceptions import UserError
            raise UserError(_(
                "Set the Property on this lead before registering an EOI."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Register Expression of Interest (EOI)"),
            "res_model": "eoi.registration.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_lead_id": self.id,
                "default_property_id": self.property_id.id,
                "default_buyer_id": self.partner_id.id or False,
                "default_sale_price":
                    self.property_id.sale_price or self.property_id.price or 0.0,
            },
        }

    @api.model
    def _cron_flag_stalled_leads(self):
        """SLA monitor (internal control): schedule a to-do on the owner of
        every open opportunity whose stage hasn't moved for N days
        (``ir.config_parameter`` ``sgc_lead_journey.sla_days``, default 14).
        Idempotent — a lead that already has an open activity is left alone,
        and the flag always leaves a visible activity/chatter trace."""
        from datetime import datetime, timedelta
        days = int(self.env["ir.config_parameter"].sudo().get_param(
            "sgc_lead_journey.sla_days", "14") or 14)
        cutoff = fields.Datetime.to_string(datetime.now() - timedelta(days=days))
        leads = self.search([
            ("active", "=", True),
            ("type", "=", "opportunity"),
            ("date_last_stage_update", "!=", False),
            ("date_last_stage_update", "<=", cutoff),
            ("probability", ">", 0),
            ("probability", "<", 100),
        ])
        activity_type = self.env.ref(
            "mail.mail_activity_data_todo", raise_if_not_found=False)
        flagged = 0
        for lead in leads:
            if any(not act.date_done for act in lead.activity_ids):
                continue
            summary = _("SLA breach: stalled > %s days") % days
            if activity_type:
                lead.activity_schedule(
                    activity_type_id=activity_type.id,
                    summary=summary,
                    user_id=lead.user_id.id or self.env.uid,
                    note=_("Auto-flagged by the property lead journey SLA monitor."),
                )
            else:
                lead.message_post(body=summary)
            flagged += 1
        return flagged

    @api.model
    def _cron_first_contact(self):
        """First-contact monitor (hourly). A lead given to a salesperson that is
        still in New Lead with no logged contact after
        ``sgc_lead_journey.first_contact_hours`` (24) gets an urgent to-do for
        the salesperson and one for the team leader. After
        ``sgc_lead_journey.reassign_hours`` (48) it passes to the next team
        member (round robin); once every member has had it, to the team leader.
        Only leads assigned on/after ``sgc_lead_journey.first_contact_since``
        are watched, so switching it on never floods the old backlog."""
        ICP = self.env["ir.config_parameter"].sudo()
        since = ICP.get_param("sgc_lead_journey.first_contact_since")
        new = self._journey_stage("New Lead")
        if not since or not new:
            return 0
        warn = timedelta(hours=int(ICP.get_param("sgc_lead_journey.first_contact_hours", "24") or 24))
        move = timedelta(hours=int(ICP.get_param("sgc_lead_journey.reassign_hours", "48") or 48))
        now = fields.Datetime.now()
        todo = self.env.ref("mail.mail_activity_data_todo")
        leads = self.search([
            ("active", "=", True), ("stage_id", "=", new.id), ("user_id", "!=", False),
            ("date_open", ">=", since), ("date_open", "<=", now - warn),
        ])
        done = 0
        for lead in leads:
            if lead._journey_has_contact_log():
                continue
            team = lead.team_id
            members = team.crm_team_member_ids.filtered(lambda m: not m.assignment_optout).user_id.sorted("id")
            overdue = lead.activity_ids.filtered(lambda a: (a.summary or "").startswith(FIRST_CONTACT_SUMMARY))
            if now - lead.date_open >= move and lead.user_id in members and len(members) > 1:
                previous = lead.user_id
                if lead.sla_reassign_count >= len(members) - 1 and team.user_id and team.user_id != previous:
                    nxt = team.user_id
                else:
                    nxt = members[(list(members).index(previous) + 1) % len(members)]
                overdue.unlink()
                lead.with_context(sgc_journey_sync=True).write(
                    {"user_id": nxt.id, "sla_reassign_count": lead.sla_reassign_count + 1})
                lead.message_post(body=_(
                    "Reassigned from %(old)s to %(new)s: not contacted within %(h)s hours.",
                    old=previous.name, new=nxt.name, h=int(move.total_seconds() // 3600)))
                done += 1
            elif not overdue:
                lead.activity_schedule(
                    activity_type_id=todo.id, user_id=lead.user_id.id,
                    summary=_("%s: call the client now") % FIRST_CONTACT_SUMMARY,
                    note=_("Not contacted within %s hours of assignment. Call, then mark this done "
                           "with what was said. Not contacted by %s hours, the lead moves to "
                           "the next salesperson.") % (int(warn.total_seconds() // 3600),
                                                       int(move.total_seconds() // 3600)))
                if team.user_id and team.user_id != lead.user_id:
                    lead.activity_schedule(
                        activity_type_id=todo.id, user_id=team.user_id.id,
                        summary=_("%s: %s has not called") % (FIRST_CONTACT_SUMMARY, lead.user_id.name))
                done += 1
        return done

    def action_convert_to_booking(self):
        """Open the EOI→Booking wizard pre-filled from this lead."""
        self.ensure_one()
        if not self.property_id:
            from odoo.exceptions import UserError
            raise UserError(_(
                "Set the Property on this lead before creating a booking."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Convert to Booking"),
            "res_model": "eoi.to.booking.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_lead_id": self.id,
                "default_property_id": self.property_id.id,
                "default_buyer_id": self.partner_id.id or False,
                "default_sale_price":
                    self.property_id.sale_price or self.property_id.price or 0.0,
            },
        }
