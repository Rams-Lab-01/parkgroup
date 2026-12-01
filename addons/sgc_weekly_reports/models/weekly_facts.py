"""Figures for the weekly reports, read live from Odoo.

Each builder returns a pack: {"tiles": [...], "sections": {key: section}}. A section is
{"title", "intro", "head", "rows", "align", "bars", "empty", "foot"}; the email template renders any
of them, and the AI gets the same pack as plain text, so it can only talk about what is shown.
"""
from collections import defaultdict
from datetime import datetime, time, timedelta

from odoo import api, fields, models

DUBAI = timedelta(hours=4)  # Asia/Dubai, no daylight saving
LEAD_DEPTS = {"Accounts": "finance", "Sales": "sales", "Marketing": "marketing", "HR": "hr",
              "Admin": "admin", "Administration": "admin", "Management": "management"}


def num(v):
    return f"{v:,.0f}"


def aed(v):
    return f"AED {v:,.0f}"


def aed_short(v):
    a = abs(v)
    if a >= 1e6:
        return f"AED {v / 1e6:,.2f}M"
    if a >= 1e4:
        return f"AED {v / 1e3:,.0f}k"
    return f"AED {v:,.0f}"


def pct(a, b):
    return f"{100.0 * a / b:.0f}%" if b else "-"


def tile(label, value, cur=None, prev=None, money=False, up_is_good=True, note=None):
    """KPI tile; with cur/prev it carries the week-on-week change, coloured by whether up is good."""
    t = {"label": label, "value": value, "note": note or "", "tone": "flat"}
    if cur is not None and prev is not None:
        d = cur - prev
        last = aed_short(prev) if money else num(prev)
        if d:
            t["note"] = "%s from %s last week" % ("▲ up" if d > 0 else "▼ down", last)
            t["tone"] = "good" if (d > 0) == up_is_good else "bad"
        else:
            t["note"] = "same as last week (%s)" % last
    return t


def section(title, head=None, rows=None, align=None, intro="", bars=None, empty="", foot=""):
    return {"title": title, "intro": intro, "head": head or [], "rows": rows or [],
            "align": align or (["l"] + ["r"] * (len(head or []) - 1)), "bars": bars or [],
            "empty": empty, "foot": foot}


def bars(pairs, money=False):
    """[(label, value)] -> bar rows with width in % of the largest."""
    top = max([abs(v) for _l, v in pairs] or [0]) or 1
    return [{"label": l, "pct": max(2, round(100 * abs(v) / top)) if v else 0,
             "text": aed_short(v) if money else num(v)} for l, v in pairs]


class WeeklyFacts(models.AbstractModel):
    _name = "sgc.weekly.facts"
    _description = "Weekly report figures"

    # ------------------------------------------------------------------ window
    @api.model
    def _window(self, week_start):
        """Mon-Sun week in Dubai time; datetimes are naive UTC like the database."""
        def utc(d):
            return datetime.combine(d, time.min) - DUBAI
        d0 = week_start
        return {"d0": d0, "d1": d0 + timedelta(days=7), "p0": d0 - timedelta(days=7),
                "D0": utc(d0), "D1": utc(d0 + timedelta(days=7)), "P0": utc(d0 - timedelta(days=7)),
                "week": d0.isocalendar()[1],
                "label": "%s – %s" % (d0.strftime("%-d %b"), (d0 + timedelta(days=6)).strftime("%-d %b %Y"))}

    @api.model
    def _companies(self):
        return self.env["res.company"].sudo().search([("name", "not ilike", "SUPERSEDED")])

    @api.model
    def _code(self, company):
        return company.sgc_short_code if "sgc_short_code" in company._fields and company.sgc_short_code \
            else company.name.split(" ")[0]

    # ------------------------------------------------------------------ packs
    @api.model
    def build_all(self, week_start):
        w = self._window(week_start)
        packs = {"sales": self._sales(w), "finance": self._finance(w), "marketing": self._marketing(w),
                 "hr": self._hr(w)}
        packs["group"] = self._group(packs)
        for p in packs.values():
            p["window"] = w
        return packs

    # ------------------------------------------------------------------ sales
    @api.model
    def _sales(self, w):
        Lead = self.env["crm.lead"].sudo().with_context(active_test=False)
        Contract = self.env["sale.contract"].sudo()
        now = fields.Datetime.now()
        new_cur = Lead.search_count([("create_date", ">=", w["D0"]), ("create_date", "<", w["D1"])])
        new_prev = Lead.search_count([("create_date", ">=", w["P0"]), ("create_date", "<", w["D0"])])

        def deals(field, a, b):
            recs = Contract.search([(field, ">=", a), (field, "<", b), ("state", "!=", "cancelled")])
            return len(recs), sum(recs.mapped("sale_price"))
        spa = deals("spa_signed_date", w["d0"], w["d1"])
        spa_prev = deals("spa_signed_date", w["p0"], w["d0"])
        eoi = deals("eoi_date", w["d0"], w["d1"])
        book = deals("booking_date", w["d0"], w["d1"])
        pipe = Contract.search([("state", "in", ("eoi", "booked"))])

        open_leads = Lead.search([("active", "=", True), ("stage_id.is_won", "=", False)])
        new_stage = Lead._journey_stage("New Lead")
        waiting = open_leads.filtered(
            lambda l: l.stage_id == new_stage and l.user_id and l.date_open and l.date_open <= now - timedelta(hours=24)
            and not l._journey_has_contact_log())
        stalled = open_leads.filtered(
            lambda l: l.date_last_stage_update and l.date_last_stage_update <= now - timedelta(days=14))
        won = Lead.search([("stage_id.is_won", "=", True), ("date_closed", ">=", w["D0"]), ("date_closed", "<", w["D1"])])
        lost = Lead.search([("active", "=", False), ("probability", "=", 0),
                            ("write_date", ">=", w["D0"]), ("write_date", "<", w["D1"])])
        overdue = self.env["mail.activity"].sudo().search(
            [("res_model", "=", "crm.lead"), ("date_deadline", "<", w["d1"])])

        # pipeline by stage
        stages = self.env["crm.stage"].sudo().search([], order="sequence, id")
        by_stage = [(s, open_leads.filtered(lambda l, s=s: l.stage_id == s)) for s in stages if not s.is_won]
        stage_rows = [[s.name, num(len(ls)), aed(sum(ls.mapped("expected_revenue")))] for s, ls in by_stage]

        # salespeople
        users = self.env["crm.team"].sudo().search([]).crm_team_member_ids.user_id | open_leads.user_id
        system = users.filtered(lambda u: u.share or u._is_superuser() or not u.active)
        rm_rows, per_user = [], {}
        for u in list((users - system).sorted("name")) + [system]:
            if not u:
                continue
            mine = open_leads.filtered(lambda l, u=u: l.user_id in u)
            row = [len(mine),
                   len(mine.filtered(lambda l: l.date_open and w["D0"] <= l.date_open < w["D1"])),
                   len(waiting.filtered(lambda l, u=u: l.user_id in u)),
                   len(overdue.filtered(lambda a, u=u: a.user_id in u)),
                   len(won.filtered(lambda l, u=u: l.user_id in u))]
            label = "Not with a salesperson (system accounts)" if u == system else u.name
            if u != system:
                per_user[u.id] = row
            if any(row):
                rm_rows.append([label] + [num(v) for v in row])
        rm_rows.sort(key=lambda r: (r[0].startswith("Not with"), -int(r[1].replace(",", ""))))

        # sources this week
        src = defaultdict(int)
        for l in Lead.search([("create_date", ">=", w["D0"]), ("create_date", "<", w["D1"])]):
            src[l.source_id.name or "Not set"] += 1
        src_pairs = sorted(src.items(), key=lambda kv: -kv[1])[:8]

        lost_reasons = defaultdict(int)
        for l in lost:
            lost_reasons[l.lost_reason_id.name or "No reason given"] += 1

        cards = self.env["sgc.salesperson.scorecard"].sudo().search_count([]) \
            if "sgc.salesperson.scorecard" in self.env else 0
        S = {
            "pipeline": section("Pipeline by stage", ["Stage", "Leads", "Expected value"], stage_rows,
                                intro="Open leads and opportunities as at Monday morning.",
                                bars=bars([(s.name, len(ls)) for s, ls in by_stage])),
            "contracts": section("Deals this week", ["Step", "This week", "Value", "Last week"], [
                ["EOI received", num(eoi[0]), aed(eoi[1]), "-"],
                ["Unit booked", num(book[0]), aed(book[1]), "-"],
                ["SPA signed", num(spa[0]), aed(spa[1]), num(spa_prev[0])],
            ], foot="Still in progress: %s contracts at EOI or booking, worth %s." % (
                num(len(pipe)), aed(sum(pipe.mapped("sale_price"))))),
            "team": section("Salespeople", ["Salesperson", "Open leads", "New this week", "Not called > 24h",
                                            "Overdue to-dos", "Won this week"], rm_rows,
                            intro="Not called > 24h: new leads with no call or note logged a day after assignment "
                                  "(they move to the next salesperson at 48 hours).",
                            empty="No salesperson has open leads in Odoo yet."),
            "sources": section("Where this week's leads came from", ["Source", "Leads"],
                               [[k, num(v)] for k, v in src_pairs], bars=bars(src_pairs),
                               empty="No new leads were entered in Odoo this week."),
            "health": section("Pipeline health", ["Check", "Count"], [
                ["New leads not called after 24 hours", num(len(waiting))],
                ["Leads with no stage move for 14+ days", num(len(stalled))],
                ["Overdue to-dos on leads", num(len(overdue))],
                ["Leads lost this week", num(len(lost))],
            ] + [["  Lost: " + k, num(v)] for k, v in sorted(lost_reasons.items(), key=lambda kv: -kv[1])[:4]],
                foot="" if cards else "Salesperson KPI scorecards are not running yet: each RM's monthly targets "
                                       "are still needed (CRM > Salesperson KPIs > Scorecards)."),
        }
        S.update(self._reception(w))
        tiles = [tile("New leads", num(new_cur), new_cur, new_prev),
                 tile("SPAs signed", num(spa[0]), spa[0], spa_prev[0]),
                 tile("SPA value", aed_short(spa[1]), spa[1], spa_prev[1], money=True),
                 tile("Not called > 24h", num(len(waiting)), note="new leads waiting for a first call"),
                 tile("Open pipeline", num(len(open_leads)), note="leads and opportunities"),
                 tile("Won this week", num(len(won)))]
        return {"tiles": tiles, "sections": S,
                "signals": {"new_leads": new_cur, "waiting": len(waiting), "overdue": len(overdue),
                            "stalled": len(stalled)},
                "per_user": per_user}

    @api.model
    def _reception(self, w):
        Visit = self.env["reception.visit"].sudo()
        visits = Visit.search([("check_in", ">=", w["D0"]), ("check_in", "<", w["D1"])])
        captured = Visit.search([("create_date", ">=", w["D0"]), ("create_date", "<", w["D1"]), ("lead_id", "!=", False)])
        events = self.env["event.event"].sudo().search(
            [("date_begin", ">=", w["D0"]), ("date_begin", "<", w["D1"] + timedelta(days=7))], order="date_begin")
        return {
            "reception": section("Front desk", ["Item", "This week"], [
                ["Visitors checked in", num(len(visits))],
                ["Walk-in and phone leads captured", num(len(captured))],
            ]),
            "open_houses": section("Open houses (this week and next)",
                                   ["Open house", "Date", "Invited", "Confirmed", "Leads", "Deals after"],
                                   [[e.name, (e.date_begin + DUBAI).strftime("%-d %b"), num(e.invite_count),
                                     num(e.rsvp_count), num(e.oh_lead_count), num(e.deal_count)] for e in events],
                                   align=["l", "l", "r", "r", "r", "r"],
                                   empty="No open house this week or next."),
        }

    # ------------------------------------------------------------------ finance
    @api.model
    def _finance(self, w):
        cos = self._companies()
        cids = cos.ids
        Move = self.env["account.move"].sudo()
        Pay = self.env["account.payment"].sudo()
        ref = w["d1"]

        def collected(a, b):
            return Pay.search([("payment_type", "=", "inbound"), ("partner_type", "=", "customer"),
                               ("state", "in", ("in_process", "paid")), ("company_id", "in", cids),
                               ("date", ">=", a), ("date", "<", b)])
        cur, prev = collected(w["d0"], w["d1"]), collected(w["p0"], w["d0"])
        coll_by = defaultdict(float)
        for p in cur:
            coll_by[self._code(p.company_id)] += p.amount

        inv = Move.search([("move_type", "=", "out_invoice"), ("state", "=", "posted"),
                           ("amount_residual", ">", 0), ("company_id", "in", cids)])
        buckets = [("Not yet due", 0.0), ("1-30 days", 0.0), ("31-60 days", 0.0), ("61-90 days", 0.0), ("Over 90 days", 0.0)]
        buckets = dict(buckets)
        by_co = defaultdict(lambda: [0.0, 0.0])
        late = defaultdict(lambda: [0.0, None])
        due7 = due30 = 0.0
        for m in inv:
            due = m.invoice_date_due or m.invoice_date or ref
            days = (ref - due).days
            r = m.amount_residual
            key = ("Not yet due" if days <= 0 else "1-30 days" if days <= 30 else "31-60 days" if days <= 60
                   else "61-90 days" if days <= 90 else "Over 90 days")
            buckets[key] += r
            c = self._code(m.company_id)
            by_co[c][0] += r
            if days > 0:
                by_co[c][1] += r
                p = late[m.partner_id.commercial_partner_id.name or "-"]
                p[0] += r
                p[1] = max(p[1] or 0, days)
            elif days > -7:
                due7 += r
            if -30 < days <= 0:
                due30 += r
        ar = sum(buckets.values())
        overdue = ar - buckets["Not yet due"]
        top_late = sorted(late.items(), key=lambda kv: -kv[1][0])[:8]

        bills = Move.search([("move_type", "=", "in_invoice"), ("state", "=", "posted"),
                             ("amount_residual", ">", 0), ("company_id", "in", cids)])
        bills_over = sum(b.amount_residual for b in bills if (b.invoice_date_due or ref) < ref)
        bills_7 = sum(b.amount_residual for b in bills if ref <= (b.invoice_date_due or ref) < ref + timedelta(days=7))

        Pdc = self.env["sgc.pdc.cheque"].sudo()
        in_hand = Pdc.search([("direction", "=", "inbound"), ("state", "=", "registered"), ("company_id", "in", cids)])
        mature_in = in_hand.filtered(lambda c: c.cheque_date and ref <= c.cheque_date < ref + timedelta(days=7))
        issued_7 = Pdc.search([("direction", "=", "outbound"), ("state", "in", ("registered", "deposited")),
                               ("cheque_date", ">=", ref), ("cheque_date", "<", ref + timedelta(days=7)),
                               ("company_id", "in", cids)])
        bounced = Pdc.search([("bounce_date", ">=", w["d0"]), ("bounce_date", "<", w["d1"]), ("company_id", "in", cids)])

        # Cash = bank accounts whose statements are loaded in Odoo (checked against the bank). Other bank-type
        # ledgers (payables, PDC and card clearing, duplicated set-up journals) would mislead, so they stay out.
        AML = self.env["account.move.line"].sudo()
        cash_rows, cash_by_co = [], defaultdict(float)
        for journal, last in self.env["account.bank.statement.line"].sudo()._read_group(
                [("company_id", "in", cids)], ["journal_id"], ["date:max"]):
            bal = sum(AML.search([("account_id", "=", journal.default_account_id.id), ("parent_state", "=", "posted"),
                                  ("company_id", "=", journal.company_id.id)]).mapped("balance"))
            code = self._code(journal.company_id)
            cash_rows.append([code, journal.name, last.strftime("%-d %b") if last else "-", aed(bal)])
            cash_by_co[code] += bal
        cash_rows.sort(key=lambda r: (r[0], r[1]))
        cash = sum(cash_by_co.values())
        unrec = self.env["account.bank.statement.line"].sudo().search_count(
            [("is_reconciled", "=", False), ("company_id", "in", cids)])
        drafts = Move.search_count([("state", "=", "draft"), ("company_id", "in", cids),
                                    ("move_type", "in", ("out_invoice", "in_invoice", "out_refund", "in_refund"))])

        cur_amt, prev_amt = sum(cur.mapped("amount")), sum(prev.mapped("amount"))
        S = {
            "collections": section("Collected this week, by company", ["Company", "Collected"],
                                   [[k, aed(v)] for k, v in sorted(coll_by.items(), key=lambda kv: -kv[1])],
                                   bars=bars(sorted(coll_by.items(), key=lambda kv: -kv[1]), money=True),
                                   empty="No customer receipts were posted this week.",
                                   foot="%s receipts this week, %s the week before." % (num(len(cur)), num(len(prev)))),
            "aging": section("What customers owe, by age", ["Age", "Amount", "Share"],
                             [[k, aed(v), pct(v, ar)] for k, v in buckets.items()],
                             bars=bars(list(buckets.items()), money=True),
                             foot="Due in the next 7 days: %s. Due in the next 30 days: %s." % (aed(due7), aed(due30))),
            "receivables": section("Receivables by company", ["Company", "Open", "Overdue"],
                                   [[k, aed(v[0]), aed(v[1])] for k, v in sorted(by_co.items(), key=lambda kv: -kv[1][0])]),
            "late": section("Largest overdue customers", ["Customer", "Overdue", "Oldest (days)"],
                            [[k, aed(v[0]), num(v[1])] for k, v in top_late], empty="No overdue customer invoices."),
            "cheques": section("Cheques (PDC)", ["Item", "Count", "Amount"], [
                ["Received cheques in hand", num(len(in_hand)), aed(sum(in_hand.mapped("amount")))],
                ["  of which due in the next 7 days", num(len(mature_in)), aed(sum(mature_in.mapped("amount")))],
                ["Issued cheques due in the next 7 days", num(len(issued_7)), aed(sum(issued_7.mapped("amount")))],
                ["Bounced this week", num(len(bounced)), aed(sum(bounced.mapped("amount")))],
            ]),
            "payables": section("Suppliers", ["Item", "Amount"], [
                ["Open supplier bills", aed(sum(bills.mapped("amount_residual")))],
                ["  overdue", aed(bills_over)],
                ["  due in the next 7 days", aed(bills_7)],
            ]),
            "cash": section("Bank accounts with statements in Odoo", ["Company", "Bank account", "Statement to", "Book balance"],
                            cash_rows, align=["l", "l", "r", "r"], empty="No bank statements are loaded in Odoo yet.",
                            foot="Total %s. Only accounts whose bank statements are loaded are shown; payable, cheque "
                                 "and card clearing ledgers are left out." % aed(cash)),
            "housekeeping": section("Bookkeeping to clear", ["Item", "Count"], [
                ["Bank statement lines not yet matched", num(unrec)],
                ["Draft invoices, bills and credit notes", num(drafts)],
            ]),
        }
        tiles = [tile("Collected this week", aed_short(cur_amt), cur_amt, prev_amt, money=True),
                 tile("Customers owe", aed_short(ar), note="open customer invoices"),
                 tile("Overdue", aed_short(overdue), note=pct(overdue, ar) + " of what is owed"),
                 tile("Due next 7 days", aed_short(due7)),
                 tile("Cash in bank (books)", aed_short(cash)),
                 tile("Supplier bills due 7 days", aed_short(bills_7))]
        return {"tiles": tiles, "sections": S,
                "signals": {"unmatched": unrec, "drafts": drafts, "cheques_7": len(mature_in)},
                "cash_by_co": cash_by_co, "collected": (cur_amt, prev_amt), "overdue": overdue}

    # ------------------------------------------------------------------ marketing
    @api.model
    def _marketing(self, w):
        Lead = self.env["crm.lead"].sudo().with_context(active_test=False)
        cur = Lead.search([("create_date", ">=", w["D0"]), ("create_date", "<", w["D1"])])
        prev = Lead.search([("create_date", ">=", w["P0"]), ("create_date", "<", w["D0"])])

        def by(recs, f):
            out = defaultdict(int)
            for l in recs:
                out[l[f].name or "Not set"] += 1
            return out
        sc, sp = by(cur, "source_id"), by(prev, "source_id")
        mc = by(cur, "medium_id")
        cc = by(cur, "campaign_id")
        trend = []
        for k in range(7, -1, -1):
            a = w["D0"] - timedelta(days=7 * k)
            d = w["d0"] - timedelta(days=7 * k)
            trend.append(("Week of " + d.strftime("%-d %b"),
                          Lead.search_count([("create_date", ">=", a), ("create_date", "<", a + timedelta(days=7))])))
        contacted = self.env["crm.stage"].sudo().search([("name", "=", "Contacted")], limit=1)
        q90 = Lead.search([("create_date", ">=", w["D1"] - timedelta(days=90)), ("create_date", "<", w["D1"])])
        quality = defaultdict(lambda: [0, 0])
        for l in q90:
            q = quality[l.source_id.name or "Not set"]
            q[0] += 1
            if l.stage_id.is_won or (contacted and l.stage_id.sequence >= contacted.sequence):
                q[1] += 1
        Inq = self.env["property.website.inquiry"].sudo() if "property.website.inquiry" in self.env else None
        inq = Inq.search_count([("create_date", ">=", w["D0"]), ("create_date", "<", w["D1"])]) if Inq is not None else 0
        rec = self._reception(w)
        keys = sorted(set(sc) | set(sp), key=lambda k: -sc.get(k, 0))
        S = {
            "channels": section("Leads by source", ["Source", "This week", "Last week"],
                                [[k, num(sc.get(k, 0)), num(sp.get(k, 0))] for k in keys],
                                empty="No new leads were entered in Odoo this week or last."),
            "trend": section("New leads, last 8 weeks", bars=bars(trend), empty=""),
            "medium": section("Medium and campaign this week", ["Medium / campaign", "Leads"],
                              [["Medium: " + k, num(v)] for k, v in sorted(mc.items(), key=lambda kv: -kv[1])]
                              + [["Campaign: " + k, num(v)] for k, v in sorted(cc.items(), key=lambda kv: -kv[1])],
                              empty="No new leads this week."),
            "quality": section("Lead quality by source (last 90 days)", ["Source", "Leads", "Reached Contacted or later", "Rate"],
                               [[k, num(v[0]), num(v[1]), pct(v[1], v[0])] for k, v in sorted(quality.items(), key=lambda kv: -kv[1][0])][:8],
                               empty="No leads in the last 90 days."),
            "open_houses": rec["open_houses"],
            "reception": rec["reception"],
        }
        tiles = [tile("New leads", num(len(cur)), len(cur), len(prev)),
                 tile("Sources used", num(len([k for k in sc if k != "Not set"]))),
                 tile("Leads with no source", num(sc.get("Not set", 0)), note="channel not recorded"),
                 tile("Website inquiries", num(inq)),
                 tile("Leads in last 90 days", num(len(q90))),
                 tile("Reached Contacted+", pct(sum(v[1] for v in quality.values()), len(q90)), note="last 90 days")]
        return {"tiles": tiles, "sections": S, "signals": {"no_source": sc.get("Not set", 0), "new_leads": len(cur)}}

    # ------------------------------------------------------------------ HR
    @api.model
    def _hr(self, w):
        Emp = self.env["hr.employee"].sudo()
        emps = Emp.search([])
        heads = defaultdict(int)
        for e in emps:
            heads[e.department_id.name or "No department"] += 1
        joined = Emp.search([("create_date", ">=", w["D0"]), ("create_date", "<", w["D1"])])
        left = Emp.with_context(active_test=False).search(
            [("active", "=", False), ("write_date", ">=", w["D0"]), ("write_date", "<", w["D1"])])
        att = self.env["hr.attendance"].sudo().search([("check_in", ">=", w["D0"]), ("check_in", "<", w["D1"])])
        Leave = self.env["hr.leave"].sudo()
        off_now = Leave.search([("state", "=", "validate"), ("date_from", "<", w["D1"] + timedelta(days=7)),
                                ("date_to", ">=", w["D0"])])
        pending = Leave.search_count([("state", "in", ("confirm", "validate1"))])
        limit = w["d1"] + timedelta(days=60)
        expiring = []
        for e in emps:
            for f, label in (("visa_expire", "Visa"), ("work_permit_expiration_date", "Work permit"),
                             ("contract_date_end", "Contract")):
                d = e[f] if f in e._fields else False
                if d and d <= limit:
                    expiring.append([e.name, label, d.strftime("%-d %b %Y")])
        users = self.env["res.users"].sudo().search([("share", "=", False), ("active", "=", True), ("id", "!=", 1)])
        Log = self.env["res.users.log"].sudo()
        week_users = Log.search([("create_uid", "in", users.ids), ("create_date", ">=", w["D0"]),
                                 ("create_date", "<", w["D1"])]).create_uid
        ever = Log.search([("create_uid", "in", users.ids)]).create_uid
        runs = self.env["hr.payslip.run"].sudo().search([], order="id desc", limit=1) \
            if "hr.payslip.run" in self.env else None
        S = {
            "headcount": section("Headcount by department", ["Department", "People"],
                                 [[k, num(v)] for k, v in sorted(heads.items(), key=lambda kv: -kv[1])],
                                 bars=bars(sorted(heads.items(), key=lambda kv: -kv[1])),
                                 foot="Added to Odoo this week: %s. Archived this week: %s." % (num(len(joined)), num(len(left)))),
            "attendance": section("Attendance this week", ["Item", "Count"], [
                ["Check-ins recorded", num(len(att))],
                ["People who checked in", num(len(att.employee_id))],
                ["Hours worked (recorded)", num(sum(att.mapped("worked_hours")))],
            ], foot="" if att else "No check-ins were recorded in Odoo this week: attendance is not yet kept in Odoo."),
            "leave": section("Time off", ["Item", "Count"], [
                ["People on approved leave this week or next", num(len(off_now.employee_id))],
                ["Leave requests waiting for approval", num(pending)],
            ]),
            "expiry": section("Visas, permits and contracts ending in the next 60 days", ["Employee", "Document", "Ends"],
                              sorted(expiring, key=lambda r: datetime.strptime(r[2], "%d %b %Y")),
                              align=["l", "l", "r"], empty="Nothing ends in the next 60 days (or the dates are not yet in Odoo)."),
            "adoption": section("Who uses Odoo", ["Item", "People"], [
                ["Internal user accounts", num(len(users))],
                ["Logged in this week", num(len(week_users))],
                ["Have never logged in (not yet onboarded)", num(len(users - ever))],
            ], foot="Logged in this week: %s." % (", ".join(week_users.sorted("name").mapped("name")) or "nobody")),
            "payroll": section("Payroll", ["Last payslip batch", "Status"],
                               [[runs.name, dict(runs._fields["state"].selection).get(runs.state, runs.state)]] if runs else [],
                               empty="No payslip batch in Odoo yet."),
        }
        tiles = [tile("Headcount", num(len(emps))),
                 tile("Departments", num(len(heads))),
                 tile("Odoo users this week", num(len(week_users)), note="of %s accounts" % num(len(users))),
                 tile("Not yet onboarded", num(len(users - ever))),
                 tile("On leave (this/next week)", num(len(off_now.employee_id))),
                 tile("Ending in 60 days", num(len(expiring)), note="visas, permits, contracts")]
        return {"tiles": tiles, "sections": S,
                "signals": {"logged_in": len(week_users), "not_onboarded": len(users - ever), "checkins": len(att)}}

    # ------------------------------------------------------------------ group
    @api.model
    def _group(self, p):
        s, f, m, h = p["sales"], p["finance"], p["marketing"], p["hr"]
        cash_rows = sorted(f["cash_by_co"].items(), key=lambda kv: -kv[1])
        col = f["collected"]
        tiles = [s["tiles"][0], s["tiles"][2],
                 tile("Collected this week", aed_short(col[0]), col[0], col[1], money=True),
                 tile("Overdue receivables", aed_short(f["overdue"])),
                 tile("Cash in bank (books)", aed_short(sum(f["cash_by_co"].values()))),
                 h["tiles"][2]]
        sec = {
            "contracts": s["sections"]["contracts"], "pipeline": s["sections"]["pipeline"],
            "health": s["sections"]["health"],
            "collections": f["sections"]["collections"], "aging": f["sections"]["aging"],
            "cash": section("Bank accounts with statements in Odoo, by company", ["Company", "Book balance"],
                            [[k, aed(v)] for k, v in cash_rows], bars=bars(cash_rows, money=True)),
            "channels": m["sections"]["channels"], "open_houses": s["sections"]["open_houses"],
            "headcount": h["sections"]["headcount"], "adoption": h["sections"]["adoption"],
        }
        return {"tiles": tiles, "sections": sec, "signals": {**s["signals"], **f["signals"], **h["signals"]}}
