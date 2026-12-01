import json
import logging
import re
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .hr import SCOPES
from .weekly_facts import LEAD_DEPTS

_logger = logging.getLogger(__name__)

PARAM_ENABLED = "sgc_weekly_reports.enabled"
AGENT_NAME = "PARK Weekly Report Writer"
TITLES = {"group": "Group overview", "finance": "Finance", "sales": "Sales", "marketing": "Marketing",
          "hr": "HR and people"}
DEPT_TITLES = {"sales": "Sales", "finance": "Finance", "marketing": "Marketing", "hr": "HR",
               "admin": "Admin and reception", "management": "Management", "all": "Everyone"}
# Order the sections appear in, per report.
LAYOUT = {
    "group": ["contracts", "pipeline", "collections", "aging", "cash", "health", "channels", "open_houses",
              "headcount", "adoption"],
    "sales": ["contracts", "pipeline", "team", "health", "sources", "reception", "open_houses"],
    "finance": ["collections", "aging", "receivables", "late", "cheques", "payables", "cash", "housekeeping"],
    "marketing": ["channels", "trend", "medium", "quality", "open_houses", "reception"],
    "hr": ["headcount", "adoption", "attendance", "leave", "expiry", "payroll"],
}
DEPT_SIGNALS = {  # (pack, signal, label) shown at the top of each department's tips
    "sales": [("sales", "new_leads", "New leads this week"), ("sales", "waiting", "New leads not called after 24 hours"),
              ("sales", "overdue", "Overdue to-dos on leads")],
    "finance": [("finance", "unmatched", "Bank statement lines not yet matched"),
                ("finance", "drafts", "Draft invoices and bills"), ("finance", "cheques_7", "Cheques due in the next 7 days")],
    "marketing": [("marketing", "new_leads", "New leads this week"), ("marketing", "no_source", "New leads with no source")],
    "hr": [("hr", "logged_in", "Colleagues who used Odoo this week"), ("hr", "checkins", "Attendance check-ins in Odoo")],
    "admin": [("sales", "new_leads", "New leads this week"), ("hr", "logged_in", "Colleagues who used Odoo this week")],
    "management": [("sales", "new_leads", "New leads this week"), ("sales", "waiting", "New leads not called after 24 hours"),
                   ("hr", "logged_in", "Colleagues who used Odoo this week")],
}

# --- figure check: every number the AI writes must be one of the report's own figures -------------
_MONTHS = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
_DATE = re.compile(r"\b\d{1,2}\s+%s\b|\b%s\s+\d{1,2}\b|\b20\d\d\b" % (_MONTHS, _MONTHS), re.I)
_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*([kKmM%])?(?!\w)")


_UNITS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
          "sixteen seventeen eighteen nineteen").split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_WORDS = re.compile(r"\b(?:(%s)(?:[-\u2010\u2011 ](%s))?|(%s))\b"
                    % ("|".join(_TENS), "|".join(_UNITS[1:10]), "|".join(_UNITS)), re.I)


def _words_to_digits(text):
    def repl(m):
        if m.group(3):
            return str(_UNITS.index(m.group(3).lower()))
        return str(20 + 10 * _TENS.index(m.group(1).lower()) + (_UNITS.index(m.group(2).lower()) if m.group(2) else 0))
    return _WORDS.sub(repl, text)


def numbers_in(text):
    """Figures in a text as floats: k/M expanded, dates and years ignored, 'twenty-nine' read as 29."""
    out = []
    for whole, dec, unit in _NUM.findall(_DATE.sub(" ", _words_to_digits(text or ""))):
        v = float(whole.replace(",", "") + (dec or ""))
        out.append(v * {"k": 1e3, "K": 1e3, "m": 1e6, "M": 1e6}.get(unit, 1))
    return out


def supported(sentence, allowed):
    """True when every figure in the sentence matches a report figure (rounding allowed: 0.5% or 0.5)."""
    return all(any(abs(v - a) <= max(0.005 * abs(a), 0.5) for a in allowed) for v in numbers_in(sentence))


def pack_text(pack, keys, window, title):
    """The pack as plain text: what the AI may use, and the source of the allowed figures."""
    lines = ["%s, week %s (%s)" % (title, window["week"], window["label"])]
    lines += ["TILE %s: %s %s" % (t["label"], t["value"], t["note"]) for t in pack["tiles"]]
    for k in keys:
        s = pack["sections"].get(k)
        if not s:
            continue
        lines.append("## " + s["title"] + (": " + s["intro"] if s["intro"] else ""))
        lines += ["- " + "; ".join("%s=%s" % (h, v) for h, v in zip(s["head"], r)) if s["head"] else "- " + " ".join(r)
                  for r in s["rows"]]
        lines += ["- %s: %s" % (b["label"], b["text"]) for b in s["bars"] if not s["rows"]]
        if not s["rows"] and not s["bars"] and s["empty"]:
            lines.append("- " + s["empty"])
        if s["foot"]:
            lines.append("- " + s["foot"])
    return "\n".join(lines)


class WeeklyReport(models.Model):
    _name = "sgc.weekly.report"
    _description = "Weekly report"
    _order = "week_start desc, kind, scope, id"

    name = fields.Char(required=True)
    kind = fields.Selection([("report", "Management report"), ("digest", "Odoo tips")], required=True)
    scope = fields.Char(help="Report scope (group, finance, sales, ...) or department for tips.")
    week_start = fields.Date(required=True, help="Monday of the week reported on (Dubai time).")
    employee_id = fields.Many2one("hr.employee", ondelete="set null")
    user_id = fields.Many2one("res.users", ondelete="set null")
    email = fields.Char()
    subject = fields.Char()
    body_html = fields.Html(sanitize=False, readonly=True)
    facts = fields.Text(readonly=True, help="The figures given to the AI, as text.")
    ai_status = fields.Selection([("ok", "AI summary used"), ("partial", "Some AI sentences dropped"),
                                  ("off", "No AI summary")], readonly=True)
    ai_dropped = fields.Text(readonly=True, help="AI sentences removed because a figure did not match the data.")
    state = fields.Selection([("ready", "Ready, not sent"), ("held", "Held"), ("sent", "Sent"), ("failed", "Failed")],
                             default="ready", required=True)
    note = fields.Char(help="Why it was held or failed.")
    sent_on = fields.Datetime(readonly=True)
    tip_ids = fields.Many2many("digest.tip", string="Tips", readonly=True,
                               help="Marked as seen by the recipient only once the mail is sent.")

    # ------------------------------------------------------------------ who
    @api.model
    def _recipients(self):
        """(employee, kind, scope): heads get their management report (with their team's tips inside);
        everyone else in a known department gets the department tips."""
        out = []
        for e in self.env["hr.employee"].sudo().search([("work_email", "!=", False)]):
            if e.sgc_report_scope:
                out.append((e, "report", e.sgc_report_scope))
            else:
                out.append((e, "digest", LEAD_DEPTS.get(e.department_id.name, "all")))
        return out

    @api.model
    def _onboarded(self, user):
        """Sending gate: an active internal user who has logged in at least once. Prepared accounts are
        login-blocked until onboarding, so they never pass."""
        return bool(user and user.active and not user.share and
                    self.env["res.users.log"].sudo().search_count([("create_uid", "=", user.id)], limit=1))

    # ------------------------------------------------------------------ AI
    @api.model
    def _writer(self):
        Agent = self.env["eh.ai.agent"].sudo().with_context(active_test=False)
        agent = Agent.search([("name", "=", AGENT_NAME)], limit=1)
        if agent:
            return agent if agent.active else None
        model = Agent.search([("name", "=", "PARK Reports & KPIs")], limit=1).chat_model_id or \
            self.env["eh.ai.model"].sudo().search([("kind", "=", "chat")], limit=1)
        if not model:
            return None
        return Agent.create({
            "name": AGENT_NAME, "chat_model_id": model.id, "response_style": "precise", "max_output_tokens": 1500,
            "subtitle": "Writes the weekly management report summaries and tip introductions",
            "system_prompt": "You write short, plain-English summaries for Park Group's weekly reports. You have "
                             "no tools: use only the figures given in the message. Copy every figure exactly as "
                             "written there, with the same unit. Never calculate, estimate or invent a figure, a "
                             "name or a date. If something is not tracked in Odoo yet, say so plainly. Short "
                             "sentences, no jargon, no emojis, no exclamation marks. Reply with JSON only."})

    @api.model
    def _ask(self, prompt):
        agent = self._writer()
        if not agent:
            return None
        for attempt in (1, 2):
            try:
                text = agent.generate_response(prompt)["text"]
                return json.loads(re.search(r"\{.*\}", text, re.S).group(0))
            except Exception:  # after a retry the report goes out without the AI part rather than not at all
                _logger.warning("Weekly reports: AI summary failed (attempt %s)", attempt, exc_info=True)
        return None

    @api.model
    def _checked(self, data, keys, allowed):
        """Keep only AI strings whose figures are all in the report. Returns (clean, dropped)."""
        clean, dropped = {}, []
        for k in keys:
            v = (data or {}).get(k)
            items = v if isinstance(v, list) else [v] if v else []
            ok = []
            for s in items:
                s = str(s).strip()
                if s and supported(s, allowed):
                    ok.append(s)
                elif s:
                    dropped.append(s)
            clean[k] = ok if isinstance(v, list) else (ok[0] if ok else "")
        return clean, dropped

    # ------------------------------------------------------------------ tips
    @api.model
    def _tips_for(self, user, dept, n=3):
        """Next n tips for this user in this department (plus everyone tips); nobody sees a tip twice
        until they have seen them all, then the cycle restarts."""
        Tip = self.env["digest.tip"].sudo()
        pool = Tip.search([("sgc_department", "in", (dept, "all"))], order="sequence, id")
        fresh = pool.filtered(lambda t: user not in t.user_ids)
        if len(fresh) < n and user:
            pool.write({"user_ids": [(3, user.id)]})
            fresh = pool
        return fresh[:n]

    # ------------------------------------------------------------------ build
    @api.model
    def _last_week(self):
        today = fields.Date.context_today(self)
        return today - timedelta(days=today.weekday() + 7)

    @api.model
    def build_week(self, week_start=None):
        """Build (or rebuild unsent) every report and tips mail for a week. Sends nothing."""
        week_start = week_start or self._last_week()
        packs = self.env["sgc.weekly.facts"].build_all(week_start)
        w = packs["group"]["window"]
        done = self.browse()
        for emp, kind, scope in self._recipients():
            old = self.search([("week_start", "=", week_start), ("employee_id", "=", emp.id), ("kind", "=", kind)])
            if old.filtered(lambda r: r.state == "sent"):
                done |= old
                continue
            old.unlink()
            vals = self._compose(emp, kind, scope, packs, w)
            done |= self.create(vals)
        return done

    @api.model
    def _compose(self, emp, kind, scope, packs, w):
        user = emp.user_id
        dept = LEAD_DEPTS.get(emp.department_id.name, "all")
        tips = self._tips_for(user, dept, n=1 if kind == "report" else 3)
        signals = [(label, packs[p]["signals"].get(sig, 0)) for p, sig, label in DEPT_SIGNALS.get(dept, [])]
        mine = packs["sales"]["per_user"].get(user.id) if dept == "sales" and kind == "digest" else None
        if mine:  # a salesperson gets their own figures (open, new, not called, overdue, won)
            signals = [("Your open leads", mine[0]), ("Your leads not called after 24 hours", mine[2]),
                       ("Your overdue to-dos", mine[3])]
        allowed = set()
        if kind == "report":
            pack, keys, title = packs[scope], LAYOUT[scope], TITLES[scope]
            facts = pack_text(pack, keys, w, "Weekly %s report" % title)
            allowed.update(numbers_in(facts))
            allowed.add(w["week"])
            ai = self._ask(
                "Write the executive summary of this week's %s report for %s (%s) at Park Group, a Dubai real "
                "estate developer. Reply as JSON: {\"headline\": one sentence of at most 20 words, "
                "\"highlights\": [3 short sentences on what went well or moved], \"watch\": [up to 3 short "
                "sentences on risks or gaps], \"actions\": [up to 3 short next steps, each naming who should act "
                "by role]}. Write every figure in digits exactly as it appears below; never spell numbers in words. "
                "'up/down from X last week' means X was last week's figure. Name only these roles: CEO, CFO, "
                "Finance Manager, accountants, Head of Sales, Sales Director, salespeople, Head of Marketing, "
                "Head of HR, reception, Odoo administrator. Recommend only steps that follow from the figures.\n\n"
                "FIGURES:\n%s" % (title, emp.name, emp.job_title or "manager", facts))
            clean, dropped = self._checked(ai, ["headline", "highlights", "watch", "actions"], allowed)
            sections = [pack["sections"][k] for k in keys if k in pack["sections"]]
            tiles = pack["tiles"]
            subject = "Weekly %s report · week %s (%s)" % (title, w["week"], w["label"])
        else:
            title = DEPT_TITLES.get(dept, "Everyone")
            facts = "Department: %s. Week %s (%s).\n" % (title, w["week"], w["label"]) + \
                "\n".join("%s: %s" % (l, v) for l, v in signals) + "\nTIPS:\n" + \
                "\n".join("[%s] %s: %s" % (t.id, t.name, re.sub("<[^>]+>", " ", t.tip_description or "")) for t in tips)
            allowed.update(numbers_in(facts))
            ai = self._ask(
                "Write the opening of this week's Odoo tips email for the %s team at Park Group. Reply as JSON: "
                "{\"intro\": two short sentences that link this week's figures to the tips, \"why\": {\"<tip id>\": "
                "one sentence on why this tip helps this team this week}}. Use only the figures given, in digits; "
                "'your' figures are this person's own.\n\n%s"
                % (title, facts))
            why = (ai or {}).get("why") or {}
            clean, dropped = self._checked(
                {"intro": (ai or {}).get("intro"), **{str(k): v for k, v in why.items()}},
                ["intro"] + [str(t.id) for t in tips], allowed)
            sections, tiles = [], [{"label": l, "value": "{:,}".format(v), "note": "", "tone": "flat"} for l, v in signals]
            subject = "Odoo tips for %s · week %s" % (title, w["week"])
        status = "off" if ai is None else ("partial" if dropped else "ok")
        body = self.env["ir.qweb"]._render("sgc_weekly_reports.weekly_email", {
            "kind": kind, "title": title, "emp": emp, "w": w, "tiles": tiles, "sections": sections,
            "ai": clean, "ai_status": status, "tips": tips, "dept_title": DEPT_TITLES.get(dept, "your team"),
            "subject": subject})
        return {"name": "%s · %s · week %s" % (emp.name, title, w["week"]), "kind": kind, "scope": scope,
                "week_start": w["d0"], "employee_id": emp.id, "user_id": user.id, "email": emp.work_email,
                "subject": subject, "body_html": str(body), "facts": facts, "ai_status": status,
                "ai_dropped": "\n".join(dropped) or False, "state": "ready",
                "tip_ids": [(6, 0, tips.ids)]}

    # ------------------------------------------------------------------ send
    def _send(self):
        """Send through the configured mail server directly (not the mail queue). Gated: master switch on
        and the recipient onboarded; otherwise the report is held with the reason."""
        ICP = self.env["ir.config_parameter"].sudo()
        enabled = ICP.get_param(PARAM_ENABLED, "False") == "True"
        server_id = int(ICP.get_param("sgc_weekly_reports.mail_server_id", "0") or 0)
        Mail = self.env["ir.mail_server"].sudo()
        server = Mail.browse(server_id).exists()
        for rec in self.filtered(lambda r: r.state != "sent"):
            if not enabled:
                rec.write({"state": "held", "note": _("Sending is switched off (%s).", PARAM_ENABLED)})
                continue
            if not rec._onboarded(rec.user_id):
                rec.write({"state": "held", "note": _("Not sent: user not onboarded yet (never logged in).")})
                continue
            if not server:
                rec.write({"state": "held", "note": _("No mail server set (sgc_weekly_reports.mail_server_id).")})
                continue
            try:
                msg = Mail._build_email__(
                    email_from="Park Group Reports <%s>" % (server.from_filter or server.smtp_user),
                    email_to=[rec.email], subject=rec.subject, body=rec.body_html, subtype="html")
                Mail.send_email(msg, mail_server_id=server.id)
                rec.write({"state": "sent", "sent_on": fields.Datetime.now(), "note": False})
                rec.tip_ids.write({"user_ids": [(4, rec.user_id.id)]})
            except Exception as e:
                _logger.warning("Weekly reports: sending %s failed", rec.id, exc_info=True)
                rec.write({"state": "failed", "note": str(e)[:250]})

    def action_send(self):
        self.check_access("write")
        self._send()

    @api.model
    def action_build_last_week(self):
        if not self.env.user.has_group("base.group_system"):
            raise UserError(_("Only administrators can build the weekly reports."))
        self.build_week()
        return self.env["ir.actions.act_window"]._for_xml_id("sgc_weekly_reports.action_weekly_reports")

    @api.model
    def _cron_weekly(self):
        if self.env["ir.config_parameter"].sudo().get_param(PARAM_ENABLED, "False") != "True":
            _logger.info("Weekly reports: switched off, nothing built or sent")
            return
        self.build_week()._send()
