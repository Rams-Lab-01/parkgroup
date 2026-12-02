# Copyright 2026 SGC TECH AI
{
    "name": "SGC - Park Group Weekly Digests",
    "version": "19.0.2.0.0",
    "summary": "The standard weekly digest, redesigned: Park Group KPIs with a one-line AI read, tips per department",
    "description": """
Builds on the standard digest (digest.digest): each digest picks its KPIs with the usual checkboxes and its
recipients with the usual Recipients field.

* Management digests (Group, Finance, Sales, Marketing, People): last week (Monday to Sunday, Dubai time) against
  the week before, one card per KPI with a one-line read written by AI. A read is kept only when every number in
  it matches the figures.
* Tips digests per department: short tips that nobody gets twice until they have seen them all.
* Park Group branded email, no product branding.

Sending is OFF by default (system parameter sgc_weekly_reports.enabled). Even when on, mail only goes to users
who have logged in at least once, through the configured mail server directly (not the mail queue).
""",
    "author": "SGC TECH AI",
    "website": "https://sgctech.ai",
    "category": "Productivity",
    "license": "LGPL-3",
    "depends": ["mail", "digest", "crm", "hr", "hr_holidays", "account", "eh_ai",
                "sgc_offplan_rental_property_management", "sgc_property_lead_journey", "sgc_pdc_management",
                "sgc_reception"],
    "data": [
        "data/tips.xml",
        "data/digests.xml",
        "views/digest_email.xml",
        "views/digest_views.xml",
    ],
    "installable": True,
    "application": False,
}
