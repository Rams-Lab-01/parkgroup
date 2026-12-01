# Copyright 2026 SGC TECH AI
{
    "name": "SGC - Reception",
    "version": "19.0.1.2.1",
    "summary": "Front desk: visitors, walk-in and phone leads, meeting rooms, today's floor",
    "description": """
Reception app for the receptionist who runs the floor.

* Today: expected visitors, who is on the floor, which rooms are free.
* Visitors: check in / check out, host told on arrival, returning visitors recognised.
* Leads: a walk-in or phone enquiry becomes a CRM lead in one click; an existing open
  lead with the same phone or email gets the visit instead (no duplicates). New leads go
  unassigned to the Sales team so the existing auto-assignment picks them up.
  Receptionists see only the leads they captured.
* Meeting rooms: bookings are calendar meetings with a room; double booking is refused.
* Open houses (Odoo Events): invite leads / buyers / contacts by email or WhatsApp, guests RSVP on the
  event's web page, check-in at the door turns each attendee into (or onto) a lead; results per event
  (invited, RSVP, attended, leads, deals after).
""",
    "author": "SGC TECH AI",
    "website": "https://sgctech.ai",
    "category": "Productivity",
    "license": "LGPL-3",
    "depends": ["crm", "calendar", "hr", "website_event", "sgc_offplan_rental_property_management",
                "sgc_property_lead_journey"],
    "data": [
        "security/groups.xml",
        "security/ir.model.access.csv",
        "security/rules.xml",
        "data/data.xml",
        "views/visit_views.xml",
        "views/room_views.xml",
        "views/lead_views.xml",
        "data/mail_template.xml",
        "views/open_house_views.xml",
        "views/today_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_frontend": ["sgc_reception/static/src/css/event_pages.css"],
    },
    "application": True,
    "installable": True,
}
