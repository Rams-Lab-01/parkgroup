# Copyright 2026 SGC TECH AI
{
    "name": "SGC - Weekly Management Reports and Odoo Tips",
    "version": "19.0.1.0.0",
    "summary": "Weekly reports for C-level and heads of department, weekly Odoo tips per department, AI summary",
    "description": """
Every Monday (when switched on):

* Management report per person, scoped by role (Group/CEO, Finance, Sales, Marketing, HR):
  KPI tiles with week-on-week change, tables and bars built from live Odoo data, and a short
  executive summary written by AI (eh_ai gateway) from those figures only. Any AI sentence
  quoting a figure that is not in the data is dropped.
* Department digest: three Odoo tips and tricks for the department, picked so nobody gets the same
  tip twice, introduced by AI with the week's own numbers.

Sending is OFF by default (system parameter sgc_weekly_reports.enabled) and the weekly job is
inactive. Even when on, mail only goes to users who are active and have logged in to Odoo at least
once (onboarded). Mail goes through the configured mail server directly, not the mail queue.
Every report is kept in Odoo (Employees > Weekly Reports) for preview and audit.
""",
    "author": "SGC TECH AI",
    "website": "https://sgctech.ai",
    "category": "Productivity",
    "license": "LGPL-3",
    "depends": ["mail", "digest", "crm", "hr", "hr_attendance", "hr_holidays", "account", "event", "eh_ai",
                "sgc_offplan_rental_property_management", "sgc_property_lead_journey", "sgc_pdc_management",
                "sgc_reception"],
    "data": [
        "security/ir.model.access.csv",
        "security/rules.xml",
        "data/cron.xml",
        "data/tips.xml",
        "views/report_email.xml",
        "views/weekly_report_views.xml",
    ],
    "installable": True,
    "application": False,
}
