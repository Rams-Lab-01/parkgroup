"""2.5.0 adds ten KPIs and groups the email by area. The digests are noupdate, so tick the new KPIs here."""
from odoo import SUPERUSER_ID, api

NEW = {
    "digest_group": ["eois", "bookings", "leads_lost", "pipeline", "web_inquiries", "walkin_leads", "invoiced",
                     "cheques_bounced", "bills_due", "unallocated", "joiners", "leavers", "headcount"],
    "digest_finance": ["paid_out", "cheques_bounced", "unallocated", "drafts"],
    "digest_sales": ["leads_lost", "pipeline", "units_available", "walkin_leads"],
    "digest_marketing": ["walkin_leads", "leads_lost", "bookings"],
    "digest_hr": ["leavers", "leave_pending"],
}


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for xmlid, keys in NEW.items():
        digest = env.ref("sgc_weekly_reports." + xmlid, raise_if_not_found=False)
        if digest:
            digest.write({"kpi_sgc_" + k: True for k in keys})
