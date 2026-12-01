from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import format_datetime


class ReceptionRoom(models.Model):
    _name = "reception.room"
    _description = "Meeting room"
    _inherit = ["image.mixin"]
    _order = "sequence, name"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    floor = fields.Char()
    capacity = fields.Integer("Seats")
    equipment = fields.Char(help="Screen, video call, whiteboard...")
    note = fields.Text()
    active = fields.Boolean(default=True)
    color = fields.Integer()
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)
    status = fields.Selection([("free", "Free"), ("busy", "In use")], compute="_compute_status")
    current_booking_id = fields.Many2one("calendar.event", "Now", compute="_compute_status")
    next_booking_id = fields.Many2one("calendar.event", "Next", compute="_compute_status")
    next_start = fields.Datetime("Next booking at", compute="_compute_status")

    def _compute_status(self):
        now = fields.Datetime.now()
        Event = self.env["calendar.event"].sudo()
        for room in self:
            current = Event.search([("room_id", "=", room.id), ("start", "<=", now), ("stop", ">", now)], limit=1)
            following = Event.search([("room_id", "=", room.id), ("start", ">", now)], order="start", limit=1)
            room.status = "busy" if current else "free"
            room.current_booking_id = current
            room.next_booking_id = following
            room.next_start = following.start

    def action_book(self):
        action = self.env["ir.actions.act_window"]._for_xml_id("sgc_reception.action_room_bookings")
        action["context"] = {"default_room_id": self.id, "search_default_room_id": self.id}
        return action


class CalendarEvent(models.Model):
    _inherit = "calendar.event"

    room_id = fields.Many2one("reception.room", "Meeting room", index=True)

    @api.constrains("room_id", "start", "stop", "active")
    def _check_room_free(self):
        Event = self.sudo()  # private meetings of others still hold the room
        for event in self.filtered(lambda e: e.room_id and e.active):
            clash = Event.search([("id", "!=", event.id), ("room_id", "=", event.room_id.id),
                                  ("start", "<", event.stop), ("stop", ">", event.start)], limit=1)
            if clash:
                raise ValidationError(_("%(room)s is already booked from %(start)s to %(stop)s.",
                                        room=event.room_id.name,
                                        start=format_datetime(self.env, clash.start, dt_format="short"),
                                        stop=format_datetime(self.env, clash.stop, dt_format="short")))
