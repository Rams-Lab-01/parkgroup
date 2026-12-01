from datetime import timedelta

from odoo import fields, models

from .reception_visit import day_start


class ReceptionToday(models.TransientModel):
    """The receptionist's home screen: one form computed fresh each time it opens."""
    _name = "reception.today"
    _description = "Reception today"

    expected_ids = fields.Many2many("reception.visit", compute="_compute_board", string="Expected today")
    on_floor_ids = fields.Many2many("reception.visit", compute="_compute_board", string="On the floor")
    room_ids = fields.Many2many("reception.room", compute="_compute_board", string="Meeting rooms")
    expected_count = fields.Integer(compute="_compute_board")
    on_floor_count = fields.Integer(compute="_compute_board")
    free_rooms = fields.Integer(compute="_compute_board")
    event_ids = fields.Many2many("event.event", compute="_compute_board", string="Open houses today")

    def _compute_display_name(self):
        for board in self:
            board.display_name = "Today, %s" % fields.Date.context_today(self).strftime("%d %b %Y")

    def _compute_board(self):
        today = fields.Date.context_today(self)
        start, end = day_start(self.env, today), day_start(self.env, today + timedelta(days=1))
        Visit = self.env["reception.visit"]
        expected = Visit.search([("state", "=", "expected"), ("expected_at", ">=", start), ("expected_at", "<", end)],
                                order="expected_at")
        on_floor = Visit.search([("state", "=", "checked_in")], order="check_in")
        rooms = self.env["reception.room"].search([])
        events = self.env["event.event"].search([("date_begin", "<", end), ("date_end", ">=", start)], order="date_begin")
        for board in self:
            board.expected_ids, board.on_floor_ids, board.room_ids = expected, on_floor, rooms
            board.event_ids = events
            board.expected_count, board.on_floor_count = len(expected), len(on_floor)
            board.free_rooms = len(rooms.filtered(lambda r: r.status == "free"))

    def _open(self, xmlid, **ctx):
        action = self.env["ir.actions.act_window"]._for_xml_id(xmlid)
        action["context"] = ctx
        return action

    def action_new_visit(self):
        action = self._open("sgc_reception.action_visits", default_state="checked_in")
        action.update(views=[(False, "form")], view_mode="form", target="new")
        return action

    def action_new_lead(self):
        return self._open("sgc_reception.action_lead_wizard")

    def action_book_room(self):
        return self._open("sgc_reception.action_room_bookings")

    def action_refresh(self):
        return self._open("sgc_reception.action_today")
