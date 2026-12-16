"""2.7.0: scorecards lead with money. Money position (ready cash, escrow, bank commitments, forecast receivable) and
the sales pipeline (new, in negotiation, closed) go on the management digests; KPIs that do not move money come
off the Group digest. The digests are noupdate, so the ticks change here."""
from odoo import SUPERUSER_ID, api

MONEY = ["ready_cash", "escrow", "commitments", "forecast"]
PIPELINE = ["new_leads", "negotiation", "negotiation_value", "spa_signed", "spa_value", "leads_lost"]
ON = {
    "digest_group": MONEY + PIPELINE + ["collected", "invoiced", "paid_out", "cheques_bounced", "overdue", "unallocated",
                                        "leads_waiting"],
    "digest_finance": MONEY,
    "digest_sales": ["negotiation", "negotiation_value"],
}
OFF = {
    "digest_group": ["eois", "bookings", "web_inquiries", "walkin_leads", "joiners", "leavers", "active_users", "headcount",
                     "pipeline", "cash", "bills_due"],
    "digest_finance": ["cash"],
}


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for xmlid in set(ON) | set(OFF):
        digest = env.ref("sgc_weekly_reports." + xmlid, raise_if_not_found=False)
        if digest:
            vals = {"kpi_sgc_" + k: True for k in ON.get(xmlid, [])}
            vals.update({"kpi_sgc_" + k: False for k in OFF.get(xmlid, [])})
            digest.write(vals)
