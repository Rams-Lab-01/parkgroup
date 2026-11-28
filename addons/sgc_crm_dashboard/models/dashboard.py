from odoo import models, api, fields, _
from odoo.exceptions import UserError
from datetime import datetime, timedelta
from collections import Counter, OrderedDict

import psycopg2


class CRMDashboard(models.AbstractModel):
    _name = "crm.dashboard"
    _description = "CRM Dashboard"

    @api.model
    def _is_admin(self):
        """Check if current user has admin/manager access."""
        user = self.env.user
        admin_groups = [
            self.env.ref("base.group_system", raise_if_not_found=False),
            self.env.ref("sales_team.group_sale_manager", raise_if_not_found=False),
        ]
        for g in admin_groups:
            if g and g in user.group_ids:
                return True
        # Fallback: check for common admin group names
        cr = self.env.cr
        cr.execute("""
            SELECT 1 FROM res_groups_users_rel ug
            JOIN res_groups g ON g.id = ug.gid
            WHERE ug.uid = %s AND (
                g.id IN (SELECT id FROM res_groups WHERE name->>'en_US' IN ('Administrator', 'Admin', 'Role / Administrator'))
            )
            LIMIT 1
        """, (user.id,))
        return cr.fetchone() is not None

    @api.model
    def _effective_user_id(self, user_id=None):
        """Return the user whose records the caller is allowed to see.

        Admins may filter by any user. Everyone else is always pinned to
        their own id, even when a crafted RPC call supplies another user's
        id — a salesperson must never be able to read a colleague's book.
        """
        if self._is_admin():
            return user_id or None
        return self.env.user.id

    @api.model
    def _dashboard_user_options(self):
        """Internal users worth showing in the admin salesperson filter.

        Archived users are included so a salesperson who has left still keeps
        their historical pipeline reachable through the per-person filter. A
        user qualifies when they own CRM/sales records or belong to a sales
        group. This deliberately excludes OdooBot, portal logins and test
        accounts that would otherwise clutter the dropdown without owning any
        pipeline.
        """
        sales_groups = [
            group.id for group in (
                self.env.ref("sales_team.group_sale_salesman", raise_if_not_found=False),
                self.env.ref("sales_team.group_sale_manager", raise_if_not_found=False),
            ) if group
        ]
        sales_clause = ""
        params = []
        if sales_groups:
            sales_clause = """
                  OR EXISTS (
                      SELECT 1 FROM res_groups_users_rel ug
                      WHERE ug.uid = u.id AND ug.gid IN %s
                  )
            """
            params.append(tuple(sales_groups))
        self.env.cr.execute(f"""
            SELECT DISTINCT u.id, u.active
            FROM res_users u
            WHERE u.share = false
              AND u.id > 1
              AND (
                  EXISTS (SELECT 1 FROM crm_lead l WHERE l.user_id = u.id)
                  OR EXISTS (SELECT 1 FROM sale_order so WHERE so.user_id = u.id)
                  {sales_clause}
              )
            ORDER BY u.active DESC, u.id
        """, params)
        return self.env["res.users"].browse([row[0] for row in self.env.cr.fetchall()])

    @api.model
    def _scope(self, user_id, date_range=None):
        """(is_admin, target_ids, lead_domain_base, date_filter, date_params,
        effective_user_id) for the given salesperson filter.

        Shared by get_dashboard_data (to compute the numbers) and
        open_records (to compute the domain behind a click) so the two can
        never silently diverge — the count shown and the list it opens must
        always describe the same records.

        date_range, if provided, is a string like "30d" or "custom_start,custom_end"
        applied uniformly across all KPI queries so the clicked list always
        matches what's on screen.
        """
        is_admin = self._is_admin()
        current_user = self.env.user

        # The caller-supplied id is only honoured for admins. For a
        # salesperson it is replaced by their own id before any query runs.
        if not is_admin:
            user_id = current_user.id

        if user_id:
            target_users = self.env["res.users"].browse(user_id).exists()
            if not target_users:
                target_users = current_user
                user_id = current_user.id
        elif is_admin:
            target_users = self._dashboard_user_options()
            if not target_users:
                target_users = self.env["res.users"].search([
                    ("id", ">", 1), ("active", "=", True), ("share", "=", False),
                ])
        else:
            target_users = current_user
            user_id = current_user.id

        target_ids = target_users.ids

        if user_id:
            lead_domain_base = [("user_id", "=", user_id)]
        elif not is_admin:
            lead_domain_base = [("user_id", "in", target_ids)]
        else:
            lead_domain_base = []

        # Build date-range filter, applied uniformly across every KPI query
        date_filter = ""
        date_params = []
        if date_range:
            if date_range == "today":
                date_filter = " AND l.create_date >= CURRENT_DATE"
            elif date_range == "7d":
                date_filter = " AND l.create_date >= CURRENT_DATE - INTERVAL '6 days'"
            elif date_range == "30d":
                date_filter = " AND l.create_date >= CURRENT_DATE - INTERVAL '29 days'"
            elif date_range == "90d":
                date_filter = " AND l.create_date >= CURRENT_DATE - INTERVAL '89 days'"
            elif date_range == "6m":
                date_filter = " AND l.create_date >= CURRENT_DATE - INTERVAL '179 days'"
            elif date_range == "12m":
                date_filter = " AND l.create_date >= CURRENT_DATE - INTERVAL '364 days'"
            elif "," in date_range:
                # "start,end" ISO dates; validated, then bound as parameters (never interpolated)
                try:
                    start_s, end_s = (fields.Date.to_date(x.replace("custom", "").strip("_")).isoformat()
                                      for x in date_range.split(",", 1))
                    date_filter = " AND l.create_date >= %s AND l.create_date < (%s::date + 1)"
                    date_params = [start_s, end_s]
                except Exception:
                    pass  # gracefully fall back to no date filter

        return is_admin, target_ids, lead_domain_base, date_filter, date_params, user_id

    @api.model
    def _stage_map(self):
        """Resolve the dashboard's semantic pipeline stages by NAME against
        the stages that actually exist in THIS database, instead of hardcoding
        numeric ``crm.stage`` ids. This keeps the module portable across
        tenants: a tenant with a richer pipeline (Research Done / Email
        Outreach / Meeting Booked ...) and one with a simpler one
        (New / Qualified / Proposition / Won) both work, and every KPI whose
        stage is absent simply degrades to 0 rather than raising.

        Alias lists map a tenant's native stage onto the dashboard card that
        means the same thing:
            research_done  <- "Research Done"  | "Qualified"
            meeting_booked <- "Meeting Booked" | "Proposition" | "Proposal"
            outreach_email <- "Valid Contact"  | "Email Outreach" | "Outreach"
            follow_up      <- "Follow Up"      | "Follow-up"
        """
        Stage = self.env["crm.stage"]

        def pick(*names):
            for name in names:
                stage = Stage.search([("name", "=", name)], limit=1)
                if stage:
                    return stage
            return Stage.browse()

        ordered = Stage.search([], order="sequence, id")
        new_stage = ordered[:1] if ordered else Stage.browse()
        return {
            "new": new_stage.id or False,
            "research_done": pick("Research Done", "Qualified").id or False,
            "outreach_email": pick("Valid Contact", "Email Outreach", "Outreach").id or False,
            "meeting_booked": pick("Meeting Booked", "Proposition", "Proposal").id or False,
            "follow_up": pick("Follow Up", "Follow-up").id or False,
            "dead": Stage.search(
                [("name", "in", ["No Answer", "Not Interested", "Lost"])]
            ).ids,
            "won": Stage.search([("is_won", "=", True)]).ids,
        }

    @api.model
    def _dashboard_refresh_interval(self):
        """Seconds between the wall-screen auto-refreshes.

        Configurable through the ir.config_parameter
        ``sgc_crm_dashboard.refresh_interval`` so a wallboard can be slowed
        down or sped up without a redeploy. Clamped to a sane range: faster
        than 15s only adds load, slower than an hour is not a dashboard.
        """
        raw = self.env["ir.config_parameter"].sudo().get_param(
            "sgc_crm_dashboard.refresh_interval")
        try:
            seconds = int(str(raw).strip())
        except (TypeError, ValueError):
            seconds = 60
        return max(15, min(seconds, 3600))

    @api.model
    def get_dashboard_data(self, user_id=None, date_range=None):
        lead = self.env["crm.lead"]
        order = self.env["sale.order"]
        team = self.env["crm.team"]
        cr = self.env.cr
        # JIT compilation adds ~1s to several dashboard queries for no benefit
        # once the targeted indexes are in place; disable it for this request.
        try:
            cr.execute("SET LOCAL jit = off")
        except psycopg2.Error:
            pass

        is_admin, target_ids, lead_domain_base, date_filter, date_params, user_id = self._scope(user_id, date_range)
        current_user = self.env.user

        # Get won stage ids dynamically from CRM stages
        won_stage_ids = self.env["crm.stage"].search([("is_won", "=", True)]).ids
        won_stage_condition = f"l.stage_id IN ({','.join(map(str, won_stage_ids))})" if won_stage_ids else "1=0"

        # Semantic stages resolved against this DB's real pipeline (portable).
        sm = self._stage_map()

        def _stage_count(stage_id):
            """Active leads in a resolved stage, honouring the salesperson
            filter. Returns 0 when the tenant has no such stage."""
            if not stage_id:
                return 0
            dom = [("active", "=", True), ("stage_id", "=", stage_id)]
            if user_id:
                dom.append(("user_id", "=", user_id))
            elif not is_admin:
                dom.append(("user_id", "in", target_ids))
            return lead.search_count(dom)

        # Apply the selected date window as an ORM domain for the core counts.
        # (date_filter/date_params are SQL fragments for the raw-SQL helpers;
        #  the ORM search_count calls below need a real Odoo domain.)
        date_domain = self._date_range_domain(date_range)
        base = (lead_domain_base or []) + date_domain
        total_leads = lead.search_count(base)
        pipeline = lead.search_count(base + [("active", "=", True), ("probability", ">", 0), ("probability", "<", 100)])
        won = lead.search_count(base + [("stage_id", "in", won_stage_ids)])
        lost = lead.search_count(base + ["|", ("active", "=", False), ("probability", "=", 0)])

        fu_user_filter, fu_params = "", []
        if user_id:
            fu_user_filter, fu_params = "AND l.user_id = %s", [user_id]
        elif not is_admin:
            fu_user_filter, fu_params = "AND l.user_id IN %s", [tuple(target_ids)]

        # Apply date range filter if specified to user-filtered queries
        if date_filter:
            fu_user_filter = fu_user_filter + date_filter
            if date_params:
                fu_params = fu_params + date_params

        # Stage-flow KPIs resolved by name (see _stage_map). Absent stages -> 0.
        follow_up = _stage_count(sm["follow_up"])
        research_done = _stage_count(sm["research_done"])
        outreach_email = _stage_count(sm["outreach_email"])
        booked = _stage_count(sm["meeting_booked"])

        # Daily Activity: leads with any real activity today
        # (write_date change OR mail_message OR activity done OR stage change).
        # Use EXISTS + half-open timestamp ranges so PostgreSQL can use indexes
        # instead of casting every row to date (the old query timed out at ~200s).
        cr.execute(f"""
            SELECT COUNT(DISTINCT l.id)
            FROM crm_lead l
            WHERE (
                (l.write_date >= CURRENT_DATE AND l.write_date < CURRENT_DATE + INTERVAL '1 day')
                OR EXISTS (
                    SELECT 1 FROM mail_message m
                    WHERE m.res_id = l.id AND m.model = 'crm.lead'
                      AND m.date >= CURRENT_DATE
                      AND m.date < CURRENT_DATE + INTERVAL '1 day'
                )
                OR EXISTS (
                    SELECT 1 FROM mail_activity a
                    WHERE a.res_id = l.id AND a.res_model = 'crm.lead'
                      AND a.date_done >= CURRENT_DATE
                      AND a.date_done < CURRENT_DATE + INTERVAL '1 day'
                )
                OR EXISTS (
                    SELECT 1 FROM mail_tracking_value tv
                    JOIN mail_message m2 ON m2.id = tv.mail_message_id
                    WHERE m2.res_id = l.id AND m2.model = 'crm.lead'
                      AND tv.create_date >= CURRENT_DATE
                      AND tv.create_date < CURRENT_DATE + INTERVAL '1 day'
                )
            )
              {fu_user_filter}
        """, fu_params)
        daily_activity = cr.fetchone()[0] or 0

        # Scope every order-side KPI to the active user filter.
        # Admin without user_id: ALL orders (overall revenue).
        # Admin with user_id, or non-admin SDR: only that salesperson's orders.
        order_user_filter = []
        if user_id:
            order_user_filter = [("user_id", "=", user_id)]
        elif not is_admin:
            order_user_filter = [("user_id", "in", target_ids)]

        total_orders = order.search_count(order_user_filter)
        confirmed_orders = order.search_count(order_user_filter + [("state", "=", "sale")])
        if user_id:
            rev_params = [user_id]
            rev_user_sql = " AND user_id = %s"
        elif not is_admin:
            rev_params = [tuple(target_ids)]
            rev_user_sql = " AND user_id IN %s"
        else:
            rev_params = []
            rev_user_sql = ""
        cr.execute(
            "SELECT COALESCE(SUM(amount_total), 0) FROM sale_order WHERE state = 'sale'"
            + rev_user_sql,
            rev_params,
        )
        confirmed_revenue = round(cr.fetchone()[0] or 0, 2)

        # Proposal pipeline: amount_total of quotations (draft + sent).
        # "Converted to sales" is confirmed_revenue above. The PROPOSAL/REVENUE
        # card renders both as `proposal / converted` with K/M/B abbreviation.
        # Same scope rule as confirmed_revenue.
        cr.execute(
            "SELECT COALESCE(SUM(amount_total), 0) FROM sale_order WHERE state IN ('draft', 'sent')"
            + rev_user_sql,
            rev_params,
        )
        revenue_proposal = round(cr.fetchone()[0] or 0, 2)
        revenue_converted = confirmed_revenue

        # ─── Stage-flow KPIs (the New-stage pipeline monitor) ────────────
        # 1) New Leads Today: leads created today (they enter the
        #    "New" stage by default). This is the input side.
        # 2) Moved Out of New Today: leads that were moved OUT of the
        #    "New" stage today. The user wants to monitor whether the
        #    team is working the top-of-funnel backlog. We approximate
        #    via write_date::date = today AND current stage != New.
        new_stage_id = sm["new"]  # first stage by sequence (tenant-native "New")
        # NEW LEADS TODAY now means: count of active leads currently sitting in
        # the "New" stage. Scoped to the active user filter so the dropdown
        # refetches it on filter change.
        new_leads_domain = [("active", "=", True)]
        if new_stage_id:
            new_leads_domain.append(("stage_id", "=", new_stage_id))
        if user_id:
            new_leads_domain.append(("user_id", "=", user_id))
        elif not is_admin:
            new_leads_domain.append(("user_id", "in", target_ids))
        new_leads_today = lead.search_count(new_leads_domain)
        moved_out_of_new_today = 0
        if new_stage_id:
            moved_user_filter = ""
            moved_params = []
            if user_id:
                moved_user_filter = "AND l.user_id = %s"
                moved_params.append(user_id)
            elif not is_admin:
                moved_user_filter = "AND l.user_id IN %s"
                moved_params.append(tuple(target_ids))
            if date_filter:
                moved_user_filter = moved_user_filter + date_filter
                if date_params:
                    moved_params = moved_params + date_params
            cr.execute(f"""
                SELECT COUNT(*)
                FROM crm_lead l
                WHERE l.active = true
                  AND l.stage_id != %s
                  AND l.write_date::date = CURRENT_DATE
                  {moved_user_filter}
            """, [new_stage_id] + moved_params)
            moved_out_of_new_today = cr.fetchone()[0] or 0

        # Funnel + Pipeline stages: single GROUP BY instead of one search_count
        # per stage. Count active leads to match the implicit active_test the
        # old ORM search_count applied.
        lang = self.env.user.lang or 'en_US'
        stage_user_filter = ""
        stage_params = []
        if user_id:
            stage_user_filter = "AND l.user_id = %s"
            stage_params = [user_id]
        elif not is_admin:
            stage_user_filter = "AND l.user_id IN %s"
            stage_params = [tuple(target_ids)]
        # Add date range filter if provided
        if date_filter:
            stage_user_filter = stage_user_filter + date_filter
            if date_params:
                stage_params = stage_params + date_params

        cr.execute(f"""
            SELECT s.id, s.name->>%s AS name,
                   COUNT(l.id) FILTER (WHERE l.active = true) AS funnel_count,
                   COUNT(l.id) FILTER (WHERE l.active = true) AS stage_count,
                   -- a stage that never held a lead (e.g. Odoo's default stages
                   -- left in the database) is not part of the real pipeline
                   (COALESCE(s.is_won, false)
                    OR EXISTS (SELECT 1 FROM crm_lead x WHERE x.stage_id = s.id)) AS used
            FROM crm_stage s
            LEFT JOIN crm_lead l ON l.stage_id = s.id
                 -- companies ticked in the switcher, like Odoo's own pipeline
                 AND (l.company_id IS NULL OR l.company_id IN %s) {stage_user_filter}
            GROUP BY s.id, s.name, s.sequence, s.is_won
            ORDER BY s.sequence, s.id
        """, (lang, tuple(self.env.companies.ids)) + tuple(stage_params))
        funnel_rows = cr.dictfetchall()
        funnel_stages = [{"id": r["id"], "name": r["name"], "count": r["funnel_count"], "used": r["used"]}
                         for r in funnel_rows]
        stages = [{"name": r["name"], "count": r["stage_count"]} for r in funnel_rows if r["stage_count"] > 0]

        # ─── Pipeline Aging (replace Conversion Funnel insight) ─────────
        # Age = days since create_date. Buckets surface how much of the
        # open pipeline is rotting vs. fresh.
        aging_domain = [("active", "=", True)]
        if user_id:
            aging_domain.append(("user_id", "=", user_id))
        elif not is_admin:
            aging_domain.append(("user_id", "in", target_ids))
        aging_user_filter = ""
        aging_params = []
        if user_id:
            aging_user_filter = "AND l.user_id = %s"
            aging_params.append(user_id)
        elif not is_admin:
            aging_user_filter = "AND l.user_id IN %s"
            aging_params.append(tuple(target_ids))
        if date_filter:
            aging_user_filter = aging_user_filter + date_filter
            if date_params:
                aging_params = aging_params + date_params
        cr.execute("""
            SELECT
              SUM(CASE WHEN (CURRENT_DATE - create_date::date) BETWEEN 0 AND 7 THEN 1 ELSE 0 END) AS b_0_7,
              SUM(CASE WHEN (CURRENT_DATE - create_date::date) BETWEEN 8 AND 30 THEN 1 ELSE 0 END) AS b_8_30,
              SUM(CASE WHEN (CURRENT_DATE - create_date::date) BETWEEN 31 AND 60 THEN 1 ELSE 0 END) AS b_31_60,
              SUM(CASE WHEN (CURRENT_DATE - create_date::date) BETWEEN 61 AND 90 THEN 1 ELSE 0 END) AS b_61_90,
              SUM(CASE WHEN (CURRENT_DATE - create_date::date) > 90 THEN 1 ELSE 0 END) AS b_90p
            FROM crm_lead l WHERE l.active = true
              """ + aging_user_filter + """
        """, tuple(aging_params))
        row = cr.dictfetchone() or {}
        pipeline_aging = [
            {"bucket": "0-7d",   "count": row.get("b_0_7") or 0},
            {"bucket": "8-30d",  "count": row.get("b_8_30") or 0},
            {"bucket": "31-60d", "count": row.get("b_31_60") or 0},
            {"bucket": "61-90d", "count": row.get("b_61_90") or 0},
            {"bucket": "90d+",   "count": row.get("b_90p") or 0},
        ]

        # ─── Pipeline by Owner (concentration insight) ───────────────────
        owner_filter = ""
        owner_params = []
        if user_id:
            owner_filter = "AND l.user_id = %s"
            owner_params.append(user_id)
        elif not is_admin:
            owner_filter = "AND l.user_id IN %s"
            owner_params.append(tuple(target_ids))
        if date_filter:
            owner_filter = owner_filter + date_filter
            if date_params:
                owner_params = owner_params + date_params
        cr.execute("""
            SELECT u.id as user_id, COALESCE(p.name, u.login) as name,
                   COUNT(l.id) as active_leads
            FROM res_users u
            LEFT JOIN res_partner p ON u.partner_id = p.id
            JOIN crm_lead l ON l.user_id = u.id AND l.active = true
            WHERE u.id > 1
              """ + owner_filter + """
            GROUP BY u.id, p.name, u.login
            HAVING COUNT(l.id) > 0
            ORDER BY active_leads DESC
            LIMIT 10
        """, owner_params)
        owner_pipeline = [
            {"id": r["user_id"], "name": r["name"], "count": r["active_leads"]}
            for r in cr.dictfetchall()
        ]

        # ─── Pipeline by Source (replaces meaningless Teams widget) ──────
        # NOTE: utm_source.name is varchar (not jsonb like crm_stage.name),
        # so do NOT use the ->> operator — read it directly.
        source_params = []
        source_user_filter = ""
        if user_id:
            source_user_filter = "AND l.user_id = %s"
            source_params.append(user_id)
        elif not is_admin:
            source_user_filter = "AND l.user_id IN %s"
            source_params.append(tuple(target_ids))
        if date_filter:
            source_user_filter = source_user_filter + date_filter
            if date_params:
                source_params = source_params + date_params
        cr.execute("""
            SELECT
              COALESCE(NULLIF(s.name, ''), 'Unassigned') as source_name,
              COUNT(l.id) as cnt
            FROM crm_lead l
            LEFT JOIN utm_source s ON l.source_id = s.id
            WHERE l.active = true
              """ + source_user_filter + """
            GROUP BY source_name
            ORDER BY cnt DESC
            LIMIT 10
        """, tuple(source_params))
        pipeline_by_source = [
            {"name": r["source_name"] or "Unassigned", "count": r["cnt"]}
            for r in cr.dictfetchall()
        ]
        # If everything is "Unassigned", drop the breakdown — it's noise.
        if pipeline_by_source and pipeline_by_source[0]["name"] == "Unassigned" and len(pipeline_by_source) == 1:
            pipeline_by_source = []

        # ─── Qualification & Gate Compliance (sgc_sales_playbook) ────────
        # gate_pass_rate / stalled_deals_count / objection_conversion_rate
        # need x_gate_status / sgc.lead.objection, which only exist once
        # sgc_sales_playbook is installed (stalled_deals_count itself reads
        # only stock date_last_stage_update, but is gated the same way for
        # consistency with the rest of this panel) — this dashboard
        # doesn't depend on that module, so gate on its install state rather
        # than assuming the fields/model are present.
        sgc_playbook_installed = bool(self.env["ir.module.module"].sudo().search_count([
            ("name", "=", "sgc_sales_playbook"), ("state", "=", "installed"),
        ]))
        gate_pass_rate = None
        gate_pass_rate_n = 0
        gate_pass_rate_ai = None
        gate_pass_rate_ai_n = 0
        gate_pass_rate_human = None
        gate_pass_rate_human_n = 0
        stalled_deals_count = None
        objection_conversion_rate = None
        objection_conversion_rate_n = 0
        gate_stage_configured = True
        if sgc_playbook_installed:
            # Surface a misconfigured gate_stage_id here rather than let the
            # gate fail open silently in crm_lead.py — reps would otherwise
            # have no visibility that Proposal-stage qualification isn't
            # actually being enforced.
            gate_stage_configured = bool(lead._get_gate_stage())

            # gate_pass_rate: % of deals at/after Meeting Booked (stage
            # sequence >= 7) with all 4 Verifiable Buyer Exit Criteria
            # answered right now. Numerator: x_gate_status == 'qualified'.
            # Denominator: all such deals, active only, respecting the
            # current salesperson filter. Window: point-in-time snapshot —
            # there is no historical gate-pass table, so this is not a
            # date-ranged rate. Excludes non-opportunity leads and archived
            # deals. None (not 0%) when the denominator is 0, so the UI can
            # tell "no gateable deals yet" apart from "0% pass rate" — at
            # n=4-5 (current Meeting Booked/Proposal volume) one record
            # swings the percentage 20-25 points, so a bare number without
            # n= is actively misleading (S5).
            gateable_domain = (lead_domain_base or []) + [
                ("active", "=", True), ("stage_id.sequence", ">=", 7),
            ]
            gate_pass_rate_n = lead.search_count(gateable_domain)
            if gate_pass_rate_n:
                qualified = lead.search_count(gateable_domain + [("x_gate_status", "=", "qualified")])
                gate_pass_rate = round(qualified / gate_pass_rate_n * 100.0, 1)

                # Split by provenance: were the 4 answers typed by the rep,
                # or copied from an AI transcript summary (sgc_meeting_ai)?
                # A gate that passes mostly on AI-inferred answers isn't
                # measuring discovery discipline the way a rep-typed answer
                # does. 'ai' = at least one of the 4 fields is AI-confirmed;
                # 'human' = all 4 are manual — see
                # crm.lead._get_gate_provenance_domain() for why these
                # partition cleanly.
                ai_domain = gateable_domain + lead._get_gate_provenance_domain("ai")
                human_domain = gateable_domain + lead._get_gate_provenance_domain("human")
                gate_pass_rate_ai_n = lead.search_count(ai_domain)
                if gate_pass_rate_ai_n:
                    ai_qualified = lead.search_count(ai_domain + [("x_gate_status", "=", "qualified")])
                    gate_pass_rate_ai = round(ai_qualified / gate_pass_rate_ai_n * 100.0, 1)
                gate_pass_rate_human_n = lead.search_count(human_domain)
                if gate_pass_rate_human_n:
                    human_qualified = lead.search_count(human_domain + [("x_gate_status", "=", "qualified")])
                    gate_pass_rate_human = round(human_qualified / gate_pass_rate_human_n * 100.0, 1)

            # stalled_deals_count: active opportunities (any stage, current
            # salesperson filter applied) whose date_last_stage_update is
            # 21+ days old. Always a raw count, not a percentage — no
            # denominator to guard.
            stall_cutoff = fields.Datetime.to_string(datetime.now() - timedelta(weeks=3))
            stalled_deals_count = lead.search_count((lead_domain_base or []) + [
                ("active", "=", True),
                ("date_last_stage_update", "!=", False),
                ("date_last_stage_update", "<=", stall_cutoff),
            ])

            # objection_conversion_rate: % of sgc.lead.objection records
            # (all-time, current salesperson filter applied) where
            # resulted_in_meeting is True. Numerator: resulted_in_meeting
            # == True. Denominator: all logged objections. Excludes
            # nothing else — every objection a rep logs counts. None when
            # 0 objections logged, same N/A-vs-0% reasoning as above.
            Objection = self.env["sgc.lead.objection"].sudo()
            obj_domain = [("lead_id.user_id", "in", target_ids)] if (not user_id and not is_admin) else (
                [("lead_id.user_id", "=", user_id)] if user_id else []
            )
            objection_conversion_rate_n = Objection.search_count(obj_domain)
            if objection_conversion_rate_n:
                won_objections = Objection.search_count(obj_domain + [("resulted_in_meeting", "=", True)])
                objection_conversion_rate = round(
                    won_objections / objection_conversion_rate_n * 100.0, 1
                )

        # Stale-lead count: parked 30+ days in a dead/lost stage with no
        # lost_reason_id ever set. Dead stages are resolved by name; if the
        # tenant has none, the metric is 0. Uses only stock crm.lead fields.
        # This is a point-in-time backlog metric, not a date-window metric:
        # a lead that has been rotting for 30+ days is by definition older
        # than the default 30-day card window, so applying the window here
        # would always report 0. Only the salesperson scope applies.
        stale_cutoff_dt = fields.Datetime.to_string(datetime.now() - timedelta(days=30))
        stale_lead_filter = ""
        stale_params = [stale_cutoff_dt]
        if user_id:
            stale_lead_filter = "AND l.user_id = %s"
            stale_params.append(user_id)
        elif not is_admin:
            stale_lead_filter = "AND l.user_id IN %s"
            stale_params.append(tuple(target_ids))
        dead_stage_ids = sm["dead"]
        if dead_stage_ids:
            dead_sql = ",".join(map(str, dead_stage_ids))
            cr.execute(f"""
                SELECT COUNT(*)
                FROM crm_lead l
                WHERE l.active = true
                  AND l.stage_id IN ({dead_sql})
                  AND l.lost_reason_id IS NULL
                  AND l.write_date <= %s
                  {stale_lead_filter}
            """, stale_params)
            stale_lead_count = cr.fetchone()[0] or 0
        else:
            stale_lead_count = 0

        # Per-salesperson summary with days-since-booking and real contract
        # sales. The dashboard's own date window is applied to the contract
        # date (a sale is booked when the contract is dated), while lead
        # counts keep their create_date scope.
        cr = self.env.cr
        user_filter = ""
        params = []
        # The ranking ignores the salesperson filter: a manager always sees the
        # whole team; a salesperson only ever sees their own row.
        if not is_admin:
            user_filter = "AND l.user_id = %s"
            params = [current_user.id]
        else:
            # The Team table is a staff view: brokerage logins are ranked in
            # the Broker Ranking instead of posing as salespeople.
            user_filter = "AND u.id NOT IN %s"
            params = [tuple(self._external_broker_user_ids()) or (0,)]
        # Add date range filter
        if date_filter:
            user_filter = user_filter + date_filter
            if date_params:
                params = params + date_params

        won_stage_ids_sql = ",".join(map(str, won_stage_ids)) if won_stage_ids else "0"

        # Real contract sales per CRM owner (contract -> lead -> user).
        contract_select = "0 AS contracts, 0 AS confirmed_contracts, 0::numeric AS sale_value"
        contract_join = ""
        contract_group_by = ""
        contract_params = []
        if "sale.contract" in self.env:
            sold_sql = ",".join("'%s'" % s for s in self._SOLD_CONTRACT_STATES)
            contract_range_sql, contract_range_params = "", []
            range_days = {"today": 0, "7d": 6, "30d": 29, "90d": 89, "6m": 179, "12m": 364}
            if date_range in range_days:
                contract_range_sql = " AND c.contract_date >= CURRENT_DATE - %s"
                contract_range_params = [range_days[date_range]]
            elif date_range and "," in date_range:
                try:
                    c_start, c_end = (
                        fields.Date.to_date(x.replace("custom", "").strip("_")).isoformat()
                        for x in date_range.split(",", 1)
                    )
                    contract_range_sql = (
                        " AND c.contract_date >= %s AND c.contract_date < (%s::date + 1)"
                    )
                    contract_range_params = [c_start, c_end]
                except Exception:
                    pass
            contract_select = (
                "COALESCE(cs.contracts, 0) AS contracts, "
                "COALESCE(cs.confirmed_contracts, 0) AS confirmed_contracts, "
                "COALESCE(cs.sale_value, 0) AS sale_value, "
                "cs.last_contract_date AS last_contract_date"
            )
            contract_join = f"""
                LEFT JOIN (
                    SELECT cl.user_id,
                           COUNT(c.id) AS contracts,
                           COUNT(c.id) FILTER (WHERE c.state IN ({sold_sql})) AS confirmed_contracts,
                           COALESCE(SUM(c.sale_price), 0) AS sale_value,
                           MAX(c.contract_date) AS last_contract_date
                    FROM sale_contract c
                    JOIN crm_lead cl ON cl.id = c.lead_id
                    WHERE c.state NOT IN ('cancelled', 'refunded')
                      AND c.company_id IN %s
                      {contract_range_sql}
                    GROUP BY cl.user_id
                ) cs ON cs.user_id = u.id
            """
            contract_group_by = (
                ", cs.contracts, cs.confirmed_contracts, cs.sale_value, cs.last_contract_date"
            )
            contract_params = [tuple(self.env.companies.ids)] + contract_range_params
            sales_order = "COALESCE(cs.sale_value, 0) DESC, total DESC"
        else:
            sales_order = "total DESC"

        cr.execute(f"""
            SELECT
                u.id as user_id,
                COALESCE(p.name, u.login) as name,
                count(l.id) as total,
                SUM(CASE WHEN l.active=true AND l.stage_id IN ({won_stage_ids_sql}) THEN 1 ELSE 0 END) as won,
                SUM(CASE WHEN l.active=false OR (l.active=true AND l.probability=0) THEN 1 ELSE 0 END) as lost,
                MAX(CASE WHEN l.active=true AND l.stage_id IN ({won_stage_ids_sql}) THEN l.date_closed END) as last_win_date,
                MAX(l.write_date) as last_activity_date,
                SUM(CASE WHEN l.create_date >= NOW() - INTERVAL '30 days' THEN 1 ELSE 0 END) as last_30d,
                SUM(CASE WHEN l.create_date >= NOW() - INTERVAL '7 days' THEN 1 ELSE 0 END) as last_7d,
                {contract_select}
            FROM crm_lead l
            JOIN res_users u ON l.user_id = u.id
            LEFT JOIN res_partner p ON u.partner_id = p.id
            {contract_join}
            WHERE u.id > 1 {user_filter}
            GROUP BY u.id, p.name, u.login{contract_group_by}
            ORDER BY {sales_order}
        """, contract_params + params)
        salesperson_data = []
        for r in cr.dictfetchall():
            last_win = r["last_win_date"]
            last_act = r["last_activity_date"]
            now = datetime.now()
            if last_win:
                days_since_win = (now - last_win.replace(tzinfo=None)).days
            else:
                days_since_win = None
            if last_act:
                days_since_act = (now - last_act.replace(tzinfo=None)).days
            else:
                days_since_act = None
            last_contract = r.get("last_contract_date")
            days_since_contract = (now.date() - last_contract).days if last_contract else None
            # "Days without booking" = days since the last real contract;
            # fall back to the last CRM win, then to the last activity.
            days_without_booking = (
                days_since_contract if days_since_contract is not None
                else days_since_win if days_since_win is not None
                else days_since_act
            )
            salesperson_data.append({
                "id": r["user_id"],
                "name": r["name"],
                "leads": r["total"],
                "won": r["won"],
                "lost": r["lost"],
                "last_30d": r["last_30d"],
                "last_7d": r["last_7d"],
                "days_since_win": days_since_win,
                "days_since_activity": days_since_act,
                "days_without_booking": days_without_booking,
                "contracts": r.get("contracts") or 0,
                "confirmed_contracts": r.get("confirmed_contracts") or 0,
                "sale_value": round(float(r.get("sale_value") or 0), 2),
            })

        # Monthly activity: last 6 months of created / won / archived.
        # date_closed is preferred over create_date because it tells us when
        # the deal actually moved, not when it was imported.
        monthly = []
        now = datetime.now()
        months = OrderedDict()
        for i in range(5, -1, -1):
            d = now - timedelta(days=30 * i)
            key = d.strftime("%Y-%m")
            months[key] = {"created": 0, "won": 0, "lost": 0}

        range_start = (now - timedelta(days=180)).strftime("%Y-%m-%d")
        # The monthly series is its own fixed 6-month window - the x-axis IS
        # the period. The KPI date range (today/7d/30d/...) belongs to the
        # cards, not to a trend line: applying it here emptied the movement
        # chart, and it also filtered the closed-deals query on create_date
        # while that query groups by date_closed, which silently dropped every
        # deal closed in a month whose leads were created earlier. The
        # drill-down (open_records "chart_monthly") already uses these same
        # month bounds, so the chart and the list it opens always agree.
        month_user_filter = ""
        month_params = []
        if user_id:
            month_user_filter = "AND l.user_id = %s"
            month_params = [user_id]
        elif not is_admin:
            month_user_filter = "AND l.user_id IN %s"
            month_params = [tuple(target_ids)]

        cr.execute(f"""
            SELECT TO_CHAR(create_date, 'YYYY-MM') AS month, COUNT(*) AS cnt
            FROM crm_lead l
            WHERE l.active = true
              AND l.create_date >= %s
              {month_user_filter}
            GROUP BY TO_CHAR(create_date, 'YYYY-MM')
        """, [range_start] + month_params)
        for r in cr.dictfetchall():
            if r["month"] in months:
                months[r["month"]]["created"] = r["cnt"]

        won_stage_ids_tuple = tuple(won_stage_ids) if won_stage_ids else (0,)
        cr.execute(f"""
            SELECT TO_CHAR(date_closed, 'YYYY-MM') AS month,
                   SUM(CASE WHEN active = true AND stage_id IN %s THEN 1 ELSE 0 END) AS won,
                   SUM(CASE WHEN active = false THEN 1 ELSE 0 END) AS lost
            FROM crm_lead l
            WHERE l.date_closed >= %s
              {month_user_filter}
            GROUP BY TO_CHAR(date_closed, 'YYYY-MM')
        """, (won_stage_ids_tuple, range_start) + tuple(month_params))
        for r in cr.dictfetchall():
            if r["month"] in months:
                months[r["month"]]["won"] = r["won"] or 0
                months[r["month"]]["lost"] = r["lost"] or 0

        for k, v in months.items():
            monthly.append({"month": k, "created": v["created"], "won": v["won"], "lost": v["lost"]})

        # (Teams block removed — DB has only 1 team, no insight. Replaced
        # by owner_pipeline + pipeline_by_source above.)

        # Admin-only salesperson filter. Salespeople never receive the list of
        # other staff, so the client cannot render a "view as" control.
        all_users = []
        if is_admin:
            for u in self._dashboard_user_options():
                name = u.partner_id.name or u.login
                if not u.active:
                    name = f"{name} (archived)"
                all_users.append({
                    "id": u.id,
                    "name": name,
                    "active": u.active,
                })

        return {
            "is_admin": is_admin,
            "current_user_id": current_user.id,
            "all_users": all_users,
            # Non-admins are pinned to their own data; do not echo a user id
            # that could make the client think it can switch person.
            "selected_user_id": user_id if is_admin else None,
            "refresh_interval": self._dashboard_refresh_interval(),
            "kpi": {
                "total_leads": total_leads,
                "pipeline": pipeline,
                "new_leads_today": new_leads_today,
                "moved_out_of_new_today": moved_out_of_new_today,
                "won": won,
                "lost": lost,
                "follow_up": follow_up,
                "research_done": research_done,
                "outreach_email": outreach_email,
                "booked": booked,
                "daily_activity": daily_activity,
                "total_orders": total_orders,
                "confirmed_orders": confirmed_orders,
                "confirmed_revenue": confirmed_revenue,
                "revenue_proposal": revenue_proposal,
                "revenue_converted": revenue_converted,
                # ─── Real Estate KPIs (P0) ──────────────────────────
                "conversion_rate": self._compute_conversion_rate(
                    won, lost, pipeline),
                "avg_dom": self._compute_avg_dom(
                    cr, lead_domain_base, is_admin, target_ids, user_id),
                "avg_sale_price": self._compute_avg_sale_price(
                    cr, order_user_filter),
                "active_listings": self._compute_active_listings(
                    cr),
                "referral_rate": self._compute_referral_rate(
                    cr, lead_domain_base, is_admin, target_ids, user_id),
                "response_time_hours": self._compute_response_time(
                    cr, lead_domain_base, is_admin, target_ids, user_id),
                "activities_per_lead": self._compute_activities_per_lead(
                    cr, lead_domain_base, is_admin, target_ids, user_id),
                "stalled_deal_rate": self._compute_stalled_deal_rate(
                    cr, lead_domain_base, is_admin, target_ids, user_id),
                "quota_attainment": self._compute_quota_attainment(
                    cr, confirmed_revenue, is_admin, user_id),
                "source_conversion": self._compute_source_conversion(
                    cr, lead_domain_base, is_admin, target_ids, user_id),
                # ─── NEW: Date-scoped Real Estate KPIs ─────────────
                "transaction_stages": self._compute_transaction_stages(
                    cr, lead_domain_base, is_admin, target_ids, user_id, date_filter, date_params),
                "property_type_breakdown": self._compute_property_type_breakdown(
                    cr, lead_domain_base, is_admin, target_ids, user_id, date_filter, date_params),
                "listing_activity": self._compute_listing_activity(
                    cr, lead_domain_base, is_admin, target_ids, user_id, date_filter, date_params),
                "market_velocity": self._compute_market_velocity(
                    cr, lead_domain_base, is_admin, target_ids, user_id, date_filter, date_params),
                "commission_summary": self._compute_commission_summary(
                    cr, order_user_filter),
            },
            # ─── Charts (replaces Conversion Funnel, Teams) ─────────────
            "pipeline_aging": pipeline_aging,
            "owner_pipeline": owner_pipeline,
            "pipeline_by_source": pipeline_by_source,
            # ─── Qualification & Gate Compliance (sgc_sales_playbook) ───
            "qualification": {
                "enabled": sgc_playbook_installed,
                "gate_stage_configured": gate_stage_configured,
                "gate_pass_rate": gate_pass_rate,
                "gate_pass_rate_n": gate_pass_rate_n,
                "gate_pass_rate_ai": gate_pass_rate_ai,
                "gate_pass_rate_ai_n": gate_pass_rate_ai_n,
                "gate_pass_rate_human": gate_pass_rate_human,
                "gate_pass_rate_human_n": gate_pass_rate_human_n,
                "stalled_deals_count": stalled_deals_count,
                "objection_conversion_rate": objection_conversion_rate,
                "objection_conversion_rate_n": objection_conversion_rate_n,
                "stale_lead_count": stale_lead_count,
            },
            # ─── Kept widgets ──────────────────────────────────────────
            "funnel": funnel_stages,
            "stages": stages,
            "salesperson": sorted(salesperson_data, key=lambda p: (-(p.get("won") or 0), -(p.get("leads") or 0)))[:20] if is_admin else salesperson_data,
            "monthly": monthly,
        }

    # ═══════════════════════════════════════════════════════════════
    #  Real Estate KPI computation helpers
    #  All fields resolved dynamically so this module is portable
    #  across tenants with different stage names / pipeline configs.
    # ═══════════════════════════════════════════════════════════════

    @staticmethod
    def _compute_conversion_rate(won, lost, pipeline):
        """Lead-to-close conversion rate.
        Denominator = all non-active leads (won + lost) + active pipeline.
        Returns None when denominator is 0."""
        denom = won + lost + pipeline
        return round(won / denom * 100.0, 1) if denom else None

    @api.model
    def _compute_avg_dom(self, cr, lead_domain_base, is_admin, target_ids, user_id):
        """Average Days on Market = avg(create_date → date_closed) for won leads.
        Uses only stock crm.lead fields — no schema changes required."""
        user_filter, params = self._lead_user_filter(user_id, is_admin, target_ids)
        won_stage_ids = self.env["crm.stage"].search([("is_won", "=", True)]).ids
        if not won_stage_ids:
            return None
        won_sql = ",".join(map(str, won_stage_ids))
        cr.execute(f"""
            SELECT AVG(EXTRACT(EPOCH FROM (l.date_closed - l.create_date))/86400.0) AS avg_dom
            FROM crm_lead l
            WHERE l.active = true
              AND l.stage_id IN ({won_sql})
              AND l.date_closed IS NOT NULL
              AND l.create_date IS NOT NULL
              {user_filter}
        """, params)
        row = cr.fetchone()
        return round(row[0], 1) if row and row[0] else None

    @api.model
    def _compute_avg_sale_price(self, cr, order_user_filter):
        """Average confirmed sale order value, scoped like the revenue cards."""
        domain = list(order_user_filter or []) + [("state", "=", "sale")]
        orders = self.env["sale.order"].search(domain)
        if not orders:
            return None
        return round(sum(orders.mapped("amount_total")) / len(orders), 2)

    @api.model
    def _compute_active_listings(self, cr):
        """Count of sale.contract records in active listing states.
        Falls back to 0 if the model doesn't exist (tenant without
        sgc_offplan_rental_property_management)."""
        if "sale.contract" not in self.env:
            return 0
        try:
            return self.env["sale.contract"].search_count([
                ("state", "in", ("draft", "eoi", "booked", "confirmed", "spa_issued")),
            ])
        except Exception:
            return 0

    @api.model
    def _compute_referral_rate(self, cr, lead_domain_base, is_admin, target_ids, user_id):
        """% of leads whose UTM source name contains 'referral' (case-insensitive).
        Dynamic: uses UTM source name, no hardcoded source IDs."""
        user_filter, params = self._lead_user_filter(user_id, is_admin, target_ids)
        cr.execute(f"""
            SELECT
                COUNT(*) FILTER (WHERE LOWER(COALESCE(s.name,'')) LIKE '%%referral%%') AS referral_cnt,
                COUNT(*) AS total_cnt
            FROM crm_lead l
            LEFT JOIN utm_source s ON l.source_id = s.id
            WHERE l.active = true
              {user_filter}
        """, params)
        row = cr.dictfetchone()
        if not row or not row["total_cnt"]:
            return None
        return round(row["referral_cnt"] / row["total_cnt"] * 100.0, 1)

    @api.model
    def _compute_response_time(self, cr, lead_domain_base, is_admin, target_ids, user_id):
        """Average hours from lead create_date to first mail_activity date.
        Surfaces speed-to-lead — the #1 predictor of conversion in real estate."""
        user_filter, params = self._lead_user_filter(user_id, is_admin, target_ids)
        cr.execute(f"""
            SELECT AVG(EXTRACT(EPOCH FROM (a.create_date - l.create_date))/3600.0) AS avg_hours
            FROM crm_lead l
            JOIN mail_activity a ON a.res_id = l.id AND a.res_model = 'crm.lead'
            WHERE l.active = true
              AND a.create_date IS NOT NULL
              AND l.create_date IS NOT NULL
              {user_filter}
        """, params)
        row = cr.fetchone()
        return round(row[0], 1) if row and row[0] else None

    @api.model
    def _compute_activities_per_lead(self, cr, lead_domain_base, is_admin, target_ids, user_id):
        """Total mail_activities across active leads ÷ active lead count."""
        user_filter, params = self._lead_user_filter(user_id, is_admin, target_ids)
        cr.execute(f"""
            SELECT
                COUNT(a.id) AS activity_cnt,
                COUNT(DISTINCT l.id) AS lead_cnt
            FROM crm_lead l
            LEFT JOIN mail_activity a ON a.res_id = l.id AND a.res_model = 'crm.lead'
            WHERE l.active = true
              {user_filter}
        """, params)
        row = cr.dictfetchone()
        if not row or not row["lead_cnt"]:
            return None
        return round(row["activity_cnt"] / row["lead_cnt"], 1)

    @api.model
    def _compute_stalled_deal_rate(self, cr, lead_domain_base, is_admin, target_ids, user_id):
        """% of active leads with no activity in 14+ days.
        Uses write_date as proxy for last activity."""
        user_filter, params = self._lead_user_filter(user_id, is_admin, target_ids)
        cutoff = fields.Datetime.to_string(datetime.now() - timedelta(days=14))
        cr.execute(f"""
            SELECT
                COUNT(*) FILTER (WHERE l.write_date <= %s) AS stalled,
                COUNT(*) AS total
            FROM crm_lead l
            WHERE l.active = true
              {user_filter}
        """, [cutoff] + list(params))
        row = cr.dictfetchone()
        if not row or not row["total"]:
            return None
        return round(row["stalled"] / row["total"] * 100.0, 1)

    @api.model
    def _compute_quota_attainment(self, cr, confirmed_revenue, is_admin, user_id=None):
        """Revenue vs. crm.team dashboard_target_revenue.

        Scoped to the selected person's teams when a salesperson filter is
        active; admins viewing "All Users" compare against every team's
        target. Returns None when no target is configured.
        """
        if user_id:
            teams = self.env["crm.team"].search([("member_ids", "in", [user_id])])
            target = sum(teams.mapped("dashboard_target_revenue")) if teams else 0
        else:
            cr.execute("SELECT COALESCE(SUM(dashboard_target_revenue),0) FROM crm_team")
            target = cr.fetchone()[0] or 0
        if not target:
            return None
        return round(confirmed_revenue / target * 100.0, 1)

    @api.model
    def _compute_source_conversion(self, cr, lead_domain_base, is_admin, target_ids, user_id):
        """Per-source conversion rate: won_leads / total_leads per UTM source.
        Returns list of {source, total, won, rate} sorted by rate desc."""
        user_filter, params = self._lead_user_filter(user_id, is_admin, target_ids)
        won_stage_ids = self.env["crm.stage"].search([("is_won", "=", True)]).ids
        if not won_stage_ids:
            return []
        won_sql = ",".join(map(str, won_stage_ids))
        cr.execute(f"""
            SELECT source_name, total, won
            FROM (
                SELECT
                    COALESCE(NULLIF(s.name, ''), 'Unassigned') AS source_name,
                    COUNT(l.id) AS total,
                    COUNT(*) FILTER (WHERE l.stage_id IN ({won_sql})) AS won
                FROM crm_lead l
                LEFT JOIN utm_source s ON l.source_id = s.id
                WHERE l.active = true
                  {user_filter}
                GROUP BY source_name
                HAVING COUNT(l.id) >= 3
            ) sub
            ORDER BY won * 100.0 / NULLIF(total,0) DESC
            LIMIT 10
        """, params)
        return [
            {"source": r["source_name"], "total": r["total"], "won": r["won"],
             "rate": round(r["won"] / r["total"] * 100.0, 1) if r["total"] else 0}
            for r in cr.dictfetchall()
        ]

    @staticmethod
    def _lead_user_filter(user_id, is_admin, target_ids, date_filter=None, date_params=None):
        """Return (SQL filter string, params list) for lead user scoping.
        Shared helper so all KPI queries use the same filter logic."""
        if user_id:
            return "AND l.user_id = %s", [user_id]
        elif not is_admin:
            return "AND l.user_id IN %s", [tuple(target_ids)]
        return "", []

    def _date_range_domain(self, date_range):
        """Convert a date_range string ('7d', '30d', '90d', '6m', '12m',
        'today', 'custom_start,end') to an Odoo domain for crm_lead
        create_date filtering. Returns list of domain tuples."""
        from datetime import datetime, timedelta
        if not date_range or date_range in ("", "all"):
            return []
        today = fields.Date.context_today(self)
        if date_range == "today":
            return [("create_date", ">=", fields.Datetime.to_string(datetime.combine(today, datetime.min.time())))]
        if date_range == "7d":
            start = today - timedelta(days=6)
            return [("create_date", ">=", fields.Datetime.to_string(datetime.combine(start, datetime.min.time())))]
        if date_range == "30d":
            start = today - timedelta(days=29)
            return [("create_date", ">=", fields.Datetime.to_string(datetime.combine(start, datetime.min.time())))]
        if date_range == "90d":
            start = today - timedelta(days=89)
            return [("create_date", ">=", fields.Datetime.to_string(datetime.combine(start, datetime.min.time())))]
        if date_range == "6m":
            start = today - timedelta(days=179)
            return [("create_date", ">=", fields.Datetime.to_string(datetime.combine(start, datetime.min.time())))]
        if date_range == "12m":
            start = today - timedelta(days=364)
            return [("create_date", ">=", fields.Datetime.to_string(datetime.combine(start, datetime.min.time())))]
        if "," in date_range:
            # Same parser and inclusive-end semantics as _scope(), which the
            # funnel counts use. The client sends either "custom_start,end" or
            # a plain "YYYY-MM-DD,YYYY-MM-DD" pair.
            try:
                start_s, end_s = (fields.Date.to_date(x.replace("custom", "").strip("_")).isoformat()
                                  for x in date_range.split(",", 1))
                end_exclusive = (fields.Date.to_date(end_s) + timedelta(days=1)).isoformat()
                return [("create_date", ">=", start_s), ("create_date", "<", end_exclusive)]
            except Exception:
                return []
        return []

    # ─── Drill-down: "what records are behind this number?" ─────────────
    # Every KPI card, qualification tile and chart segment on the
    # dashboard is a count or a rate computed above. open_records() maps a
    # click on one of those back to the crm.lead (or sale.order /
    # sgc.lead.objection) records that produced it, as a real window
    # action — so clicking "Won: 12" opens exactly those 12 leads, not an
    # approximation. Domains here intentionally mirror the ones above
    # rather than sharing helper functions with them line-for-line: most
    # already funnel through the shared _scope()/lead_domain_base, and
    # keeping the rest as short, self-contained blocks (each next to a
    # comment naming which KPI it must match) makes it possible to spot a
    # drift between "the number" and "the list" by reading the two blocks
    # side by side, which a deeper shared abstraction would hide.
    _AGING_BUCKETS = {
        # bucket key -> (days_ago_low, days_ago_high); mirrors the SQL CASE
        # in get_dashboard_data's pipeline_aging query exactly.
        "0-7": (0, 7),
        "8-30": (8, 30),
        "31-60": (31, 60),
        "61-90": (61, 90),
        "90p": (91, None),
    }

    def _aging_bucket_domain(self, bucket):
        if bucket not in self._AGING_BUCKETS:
            raise UserError(_("Unknown pipeline-aging bucket: %s", bucket))
        lo, hi = self._AGING_BUCKETS[bucket]
        today = fields.Date.context_today(self)
        domain = []
        if hi is not None:
            start = today - timedelta(days=hi)
            domain.append(("create_date", ">=", fields.Datetime.to_string(datetime.combine(start, datetime.min.time()))))
        end = today - timedelta(days=lo)
        domain.append(("create_date", "<=", fields.Datetime.to_string(datetime.combine(end, datetime.max.time()))))
        return domain

    @staticmethod
    def _month_bounds(month_key):
        """('2026-07', ) -> (datetime str, datetime str) covering that month."""
        year, month = (int(p) for p in month_key.split("-"))
        start = datetime(year, month, 1)
        end = datetime(year + 1, 1, 1) if month == 12 else datetime(year, month + 1, 1)
        return fields.Datetime.to_string(start), fields.Datetime.to_string(end)

    @staticmethod
    def _lead_action(name, domain, extra_context=None):
        return {
            "type": "ir.actions.act_window",
            "name": name,
            "res_model": "crm.lead",
            "view_mode": "list,kanban,form",
            "views": [[False, "list"], [False, "kanban"], [False, "form"]],
            "domain": domain,
            "context": {"create": False, **(extra_context or {})},
            "target": "current",
        }

    @api.model
    def open_records(self, kind, params=None, user_id=None, date_range=None):
        """Return an ir.actions.act_window dict for the records behind a
        dashboard KPI/chart segment.

        `user_id` must be the salesperson-filter value the dashboard was
        showing when the user clicked (the admin dropdown selection) so the
        opened list always matches what was on screen — the frontend passes
        state.selectedUserId on every call.

        date_range, if provided, filters the opened list to the same window
        the dashboard is showing, so click-through always shows the exact
        records behind the displayed number.
        """
        params = params or {}
        is_admin, target_ids, lead_domain_base, date_filter, date_params, user_id = self._scope(user_id, date_range)
        sm = self._stage_map()

        # Sale-order drill-downs follow the same person scope as the revenue
        # cards. Without this a salesperson could open the whole company's
        # confirmed orders from their own KPI tile.
        order_domain = []
        if user_id:
            order_domain = [("user_id", "=", user_id)]
        elif not is_admin:
            order_domain = [("user_id", "in", target_ids)]

        # ── Scorecard row 1 ──────────────────────────────────────────
        date_domain = self._date_range_domain(date_range)
        if kind == "kpi_pipeline":
            return self._lead_action(_("In Pipeline"), lead_domain_base + [
                ("active", "=", True), ("probability", ">", 0), ("probability", "<", 100),
            ] + date_domain)
        if kind == "kpi_new_leads_today":
            # Opens the same set the count comes from: active leads currently
            # in the New stage, scoped to the selected user filter.
            new_stage_id = sm["new"]
            domain = [("active", "=", True)]
            if new_stage_id:
                domain.append(("stage_id", "=", new_stage_id))
            if user_id:
                domain.append(("user_id", "=", user_id))
            elif not is_admin:
                domain.append(("user_id", "in", target_ids))
            domain += date_domain
            return self._lead_action(_("New Leads Today"), domain)
        if kind == "kpi_moved_out_of_new":
            new_stage_id = sm["new"]
            today_start = fields.Datetime.to_string(
                datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            )
            domain = [("active", "=", True), ("write_date", ">=", today_start)]
            if new_stage_id:
                domain.append(("stage_id", "!=", new_stage_id))
            if user_id:
                domain.append(("user_id", "=", user_id))
            elif not is_admin:
                domain.append(("user_id", "in", target_ids))
            domain += date_domain
            return self._lead_action(_("Moved Out of New Today"), domain)
        if kind == "kpi_won":
            won_stage_ids = self.env["crm.stage"].search([("is_won", "=", True)]).ids
            return self._lead_action(_("Won"), lead_domain_base + [("stage_id", "in", won_stage_ids)] + date_domain)
        if kind == "kpi_lost":
            return self._lead_action(_("Lost"), lead_domain_base + [
                "|", ("active", "=", False), ("probability", "=", 0),
            ] + date_domain)

        # ── Scorecard row 2 ──────────────────────────────────────────
        if kind == "kpi_follow_up":
            return self._lead_action(_("Follow Up"), lead_domain_base + [("active", "=", True), ("stage_id", "=", sm["follow_up"] or 0)] + date_domain)
        if kind == "kpi_research_done":
            return self._lead_action(_("Qualified"), lead_domain_base + [("active", "=", True), ("stage_id", "=", sm["research_done"] or 0)] + date_domain)
        if kind == "kpi_outreach_email":
            return self._lead_action(_("Email Outreach"), lead_domain_base + [("active", "=", True), ("stage_id", "=", sm["outreach_email"] or 0)] + date_domain)
        if kind == "kpi_booked":
            return self._lead_action(_("Proposition"), lead_domain_base + [("active", "=", True), ("stage_id", "=", sm["meeting_booked"] or 0)] + date_domain)
        if kind == "kpi_revenue":
            # Matches confirmed_revenue, which is scoped to the salesperson
            # filter (or to the caller, for a salesperson).
            return {
                "type": "ir.actions.act_window",
                "name": _("Confirmed Revenue"),
                "res_model": "sale.order",
                "view_mode": "list,form",
                "views": [[False, "list"], [False, "form"]],
                "domain": order_domain + [("state", "=", "sale")],
                "context": {"create": False},
                "target": "current",
            }

        # ── Real Estate KPI drill-downs ────────────────────────
        if kind == "kpi_conversion_rate":
            return self._lead_action(_("Leads (won / total)"), lead_domain_base + [
                ("active", "=", True),
                "|", ("stage_id", "in", self.env["crm.stage"].search([("is_won", "=", True)]).ids),
                     ("probability", "=", 0),
            ] + date_domain)
        if kind == "kpi_avg_dom":
            won_stage_ids = self.env["crm.stage"].search([("is_won", "=", True)]).ids
            return self._lead_action(_("Avg Days on Market"), lead_domain_base + [
                ("active", "=", True), ("stage_id", "in", won_stage_ids),
                ("date_closed", "!=", False),
            ] + date_domain)
        if kind == "kpi_avg_sale_price":
            return {
                "type": "ir.actions.act_window",
                "name": _("Confirmed Sale Orders"),
                "res_model": "sale.order",
                "view_mode": "list,form",
                "views": [[False, "list"], [False, "form"]],
                "domain": order_domain + [("state", "=", "sale")],
                "context": {"create": False},
                "target": "current",
            }
        if kind == "kpi_contract_value":
            # Revenue Closed = property.details.get_development_kpis()
            # sales_value: sale_price of contracts in these states, company
            # scoped, all-time; per salesperson (contract -> lead -> user) when
            # one is selected or the viewer is not a manager.
            if "sale.contract" not in self.env:
                raise UserError(_("sale.contract model not available — install sgc_offplan_rental_property_management."))
            domain = self._sold_contract_domain(user_id)
            return {
                "type": "ir.actions.act_window",
                "name": _("Closed Contract Value"),
                "res_model": "sale.contract",
                "view_mode": "list,form",
                "views": [[False, "list"], [False, "form"]],
                "domain": domain,
                "context": {"create": False},
                "target": "current",
            }
        if kind == "kpi_active_listings":
            if "sale.contract" not in self.env:
                raise UserError(_("sale.contract model not available — install sgc_offplan_rental_property_management."))
            return {
                "type": "ir.actions.act_window",
                "name": _("Active Listings"),
                "res_model": "sale.contract",
                "view_mode": "list,form",
                "views": [[False, "list"], [False, "form"]],
                "domain": [("state", "in", ("draft", "eoi", "booked", "confirmed", "spa_issued"))],
                "context": {"create": False},
                "target": "current",
            }
        if kind == "kpi_commission":
            return {
                "type": "ir.actions.act_window",
                "name": _("Commission Summary"),
                "res_model": "sale.order",
                "view_mode": "list,form",
                "views": [[False, "list"], [False, "form"]],
                "domain": order_domain + [("state", "=", "sale")],
                "context": {"create": False},
                "target": "current",
            }
        if kind == "kpi_transaction":
            return self._lead_action(_("Transaction Pipeline"), lead_domain_base + [
                ("active", "=", True),
            ] + date_domain)
        if kind == "kpi_property_type":
            if "sale.contract" not in self.env:
                raise UserError(_("sale.contract model not available — install sgc_offplan_rental_property_management."))
            return {
                "type": "ir.actions.act_window",
                "name": _("Property Type Breakdown"),
                "res_model": "sale.contract",
                "view_mode": "list,form",
                "views": [[False, "list"], [False, "form"]],
                "domain": [("state", "in", ("draft", "eoi", "booked", "confirmed", "spa_issued"))],
                "context": {"create": False},
                "target": "current",
            }
        if kind == "kpi_listing_activity":
            return {
                "type": "ir.actions.act_window",
                "name": _("Listing Activity"),
                "res_model": "property.details",
                "view_mode": "list,form",
                "views": [[False, "list"], [False, "form"]],
                "domain": [],
                "context": {"create": False},
                "target": "current",
            }
        if kind == "kpi_market_velocity":
            return {
                "type": "ir.actions.act_window",
                "name": _("Market Velocity"),
                "res_model": "crm.lead",
                "view_mode": "list,graph",
                "views": [[False, "list"], [False, "graph"]],
                "domain": [("active", "=", True)] + date_domain,
                "context": {"create": False},
                "target": "current",
            }

        # ── Qualification & Gate Compliance (sgc_sales_playbook) ───
        if kind == "qual_gate_pass_rate":
            # Point-in-time snapshot: the count is not date-windowed, so the
            # list must not be either.
            return self._lead_action(_("Gateable Deals (Meeting Booked+)"), lead_domain_base + [
                ("active", "=", True), ("stage_id.sequence", ">=", 7),
            ])
        if kind == "qual_stalled":
            stall_cutoff = fields.Datetime.to_string(datetime.now() - timedelta(weeks=3))
            return self._lead_action(_("Stalled 3+ Weeks"), lead_domain_base + [
                ("active", "=", True),
                ("date_last_stage_update", "!=", False),
                ("date_last_stage_update", "<=", stall_cutoff),
            ])
        if kind == "qual_objection_conversion":
            if "sgc.lead.objection" not in self.env:
                raise UserError(_("Objection tracking isn't installed (sgc_sales_playbook)."))
            if user_id:
                obj_domain = [("lead_id.user_id", "=", user_id)]
            elif not is_admin:
                obj_domain = [("lead_id.user_id", "in", target_ids)]
            else:
                obj_domain = []
            return {
                "type": "ir.actions.act_window",
                "name": _("Objections"),
                "res_model": "sgc.lead.objection",
                "view_mode": "list,form",
                "views": [[False, "list"], [False, "form"]],
                "domain": obj_domain,
                "context": {"create": False},
                "target": "current",
            }
        if kind == "qual_stale":
            stale_cutoff_dt = fields.Datetime.to_string(datetime.now() - timedelta(days=30))
            return self._lead_action(_("Stale, Pending Cleanup"), lead_domain_base + [
                ("active", "=", True),
                ("stage_id", "in", sm["dead"] or [0]),
                ("lost_reason_id", "=", False),
                ("write_date", "<=", stale_cutoff_dt),
            ])

        # ── Charts ─────────────────────────────────────────────
        if kind == "chart_stage":
            # "Pipeline by Stage (Active)" donut — segment identified by
            # stage name, matching the stages[] the chart already renders.
            stage_name = params.get("stage_name")
            return self._lead_action(_("Pipeline: %s", stage_name), lead_domain_base + [
                ("active", "=", True), ("stage_id.name", "=", stage_name),
            ] + date_domain)
        if kind in ("market_leads", "market_contracts"):
            markets, _meta = self._market_index(user_id, date_range)
            b = markets.get(params.get("code")) or {}
            ctx = {"active_test": False}
            if kind == "market_leads":
                ids, title = b.get("lead_ids", []), b.get("name", "")
                month = params.get("month")
                if month:
                    # A point of the market lead-movement chart: that month only.
                    ids = [i for i in ids if b["lead_month"].get(i) == month]
                    title = "%s, %s" % (title, month)
                return self._lead_action(_("Leads: %s", title), [("id", "in", ids)], ctx)
            return {
                "type": "ir.actions.act_window", "name": _("Buyers: %s", b.get("name", "")),
                "res_model": "sale.contract", "view_mode": "list,form",
                "views": [[False, "list"], [False, "form"]],
                "domain": [("id", "in", b.get("contract_ids", []))],
                "context": {"create": False, **ctx}, "target": "current",
            }
        if kind == "funnel_layer":
            # Active leads currently in the clicked stage, with the same
            # user/date scope as the number on the layer.
            stage_ids = params.get("stage_ids") or []
            if not stage_ids:
                stage_name = params.get("stage_name")
                stage_ids = self.env["crm.stage"].search([("name", "=", stage_name)]).ids if stage_name else []
            return self._lead_action(_("Funnel: %s", params.get("stage_name") or ""),
                                     lead_domain_base + [
                                         ("active", "=", True),
                                         ("stage_id", "in", stage_ids),
                                     ] + date_domain)
        if kind == "chart_funnel":
            # Legacy all-time (active + archived) per-stage drill-down.
            stage_name = params.get("stage_name")
            return self._lead_action(_("Funnel: %s", stage_name), lead_domain_base + [
                ("stage_id.name", "=", stage_name),
            ] + date_domain)
        if kind == "chart_aging":
            bucket = params.get("bucket")
            return self._lead_action(_("Pipeline Age: %s", bucket), lead_domain_base + [
                ("active", "=", True),
            ] + self._aging_bucket_domain(bucket) + date_domain)
        if kind == "chart_owner":
            owner_id = params.get("owner_id")
            owner = self.env["res.users"].browse(owner_id)
            return self._lead_action(_("Pipeline: %s", owner.display_name), lead_domain_base + [
                ("active", "=", True), ("user_id", "=", owner_id),
            ] + date_domain)
        if kind == "chart_source":
            # Matches pipeline_by_source, which collapses NULL/blank UTM
            # source into a single "Unassigned" bucket by display name.
            source_name = params.get("source_name")
            domain = lead_domain_base + [("active", "=", True)]
            domain += [("source_id", "=", False)] if source_name == "Unassigned" else [("source_id.name", "=", source_name)]
            return self._lead_action(_("Pipeline Source: %s", source_name), domain + date_domain)
        if kind == "chart_monthly":
            month = params.get("month")
            series = params.get("series")
            start, end = self._month_bounds(month)
            if series == "created":
                domain = lead_domain_base + [("create_date", ">=", start), ("create_date", "<", end)]
            elif series == "won":
                won_stage_ids = self.env["crm.stage"].search([("is_won", "=", True)]).ids
                domain = lead_domain_base + [
                    ("date_closed", ">=", start), ("date_closed", "<", end),
                    ("active", "=", True), ("stage_id", "in", won_stage_ids),
                ]
            elif series == "lost":
                domain = lead_domain_base + [
                    ("date_closed", ">=", start), ("date_closed", "<", end),
                    ("active", "=", False),
                ]
            else:
                raise UserError(_("Unknown Pipeline Movement series: %s", series))
            return self._lead_action(_("%(series)s — %(month)s", series=series.capitalize(), month=month), domain)

        raise UserError(_("Unknown dashboard drill-down: %s", kind))

    @api.model
    def get_salesperson_detail(self, user_id):
        """Return detailed productivity data for a single salesperson.

        Admins can open anyone's card. A salesperson is pinned to their own
        id, so the detail endpoint cannot be used to read a colleague's book.
        """
        user_id = self._effective_user_id(user_id) or self.env.user.id
        cr = self.env.cr

        won_stage_ids = self.env["crm.stage"].search([("is_won", "=", True)]).ids
        won_stage_ids_sql = ",".join(map(str, won_stage_ids)) if won_stage_ids else "0"
        cr.execute(f"""
            SELECT
                count(*) as total,
                SUM(CASE WHEN active=true AND stage_id IN ({won_stage_ids_sql}) THEN 1 ELSE 0 END) as won,
                SUM(CASE WHEN active=false OR (active=true AND probability=0) THEN 1 ELSE 0 END) as lost,
                SUM(CASE WHEN create_date >= NOW() - INTERVAL '30 days' THEN 1 ELSE 0 END) as last_30d,
                SUM(CASE WHEN create_date >= NOW() - INTERVAL '7 days' THEN 1 ELSE 0 END) as last_7d,
                SUM(CASE WHEN date_open IS NOT NULL THEN 1 ELSE 0 END) as accepted,
                SUM(CASE WHEN day_open IS NOT NULL THEN day_open ELSE 0 END)::float /
                    NULLIF(SUM(CASE WHEN day_open IS NOT NULL THEN 1 ELSE 0 END), 0) as avg_days_to_close,
                MAX(CASE WHEN active=true AND stage_id IN ({won_stage_ids_sql}) THEN date_closed END) as last_win_date,
                MAX(write_date) as last_activity_date
            FROM crm_lead WHERE user_id = %s
        """, (user_id,))
        row = cr.dictfetchone()

        now = datetime.now()
        last_win = row["last_win_date"]
        last_act = row["last_activity_date"]
        days_since_win = (now - last_win.replace(tzinfo=None)).days if last_win else None
        days_since_act = (now - last_act.replace(tzinfo=None)).days if last_act else None

        # Stage breakdown
        lang = self.env.user.lang or 'en_US'
        cr.execute("""
            SELECT s.name->>%s as stage, count(*) as count
            FROM crm_lead l
            JOIN crm_stage s ON l.stage_id = s.id
            WHERE l.user_id = %s AND l.active = true
            GROUP BY s.name, s.sequence ORDER BY s.sequence
        """, (lang, user_id,))
        user_stages = [{"name": r["stage"], "count": r["count"]} for r in cr.dictfetchall()]

        # Activities
        cr.execute("""
            SELECT
                count(*) as total,
                SUM(CASE WHEN date_done IS NOT NULL THEN 1 ELSE 0 END) as done,
                SUM(CASE WHEN date_done IS NULL AND date_deadline < CURRENT_DATE THEN 1 ELSE 0 END) as overdue,
                SUM(CASE WHEN date_done IS NULL AND date_deadline >= CURRENT_DATE THEN 1 ELSE 0 END) as pending
            FROM mail_activity
            WHERE user_id = %s AND res_model = 'crm.lead'
        """, (user_id,))
        act = cr.dictfetchone()

        # Activity types breakdown
        cr.execute("""
            SELECT at.name->>%s as type, count(*) as total,
                SUM(CASE WHEN a.date_done IS NOT NULL THEN 1 ELSE 0 END) as done
            FROM mail_activity a
            JOIN mail_activity_type at ON a.activity_type_id = at.id
            WHERE a.user_id = %s AND a.res_model = 'crm.lead'
            GROUP BY at.name ORDER BY total DESC
        """, (lang, user_id,))
        act_types = [{"type": r["type"], "total": r["total"], "done": r["done"]} for r in cr.dictfetchall()]

        # Recent leads
        cr.execute("""
            SELECT l.name, l.create_date, l.probability, l.active,
                s.name->>%s as stage
            FROM crm_lead l
            LEFT JOIN crm_stage s ON l.stage_id = s.id
            WHERE l.user_id = %s
            ORDER BY l.create_date DESC LIMIT 10
        """, (lang, user_id,))
        recent_leads = [{
            "name": r["name"] or "Unnamed",
            "create_date": r["create_date"].strftime("%Y-%m-%d") if r["create_date"] else "",
            "probability": r["probability"] or 0,
            "active": r["active"],
            "stage": r["stage"] or "Unassigned",
        } for r in cr.dictfetchall()]

        # Real contract sales attributed to this salesperson (contract -> lead
        # -> owner), so the detail panel shows booked value, not just leads.
        sales = {"contracts": 0, "confirmed": 0, "value": 0.0}
        if "sale.contract" in self.env:
            sold_sql = ",".join("'%s'" % s for s in self._SOLD_CONTRACT_STATES)
            cr.execute(f"""
                SELECT COUNT(c.id),
                       COUNT(c.id) FILTER (WHERE c.state IN ({sold_sql})),
                       COALESCE(SUM(c.sale_price), 0)
                FROM sale_contract c
                JOIN crm_lead l ON l.id = c.lead_id
                WHERE l.user_id = %s
                  AND c.state NOT IN ('cancelled', 'refunded')
                  AND c.company_id IN %s
            """, (user_id, tuple(self.env.companies.ids)))
            contracts, confirmed, value = cr.fetchone()
            sales = {
                "contracts": contracts or 0,
                "confirmed": confirmed or 0,
                "value": round(float(value or 0), 2),
            }

        return {
            "leads": {
                "total": row["total"] or 0,
                "won": row["won"] or 0,
                "lost": row["lost"] or 0,
                "last_30d": row["last_30d"] or 0,
                "last_7d": row["last_7d"] or 0,
                "accepted": row["accepted"] or 0,
                "avg_days_to_close": round(row["avg_days_to_close"] or 0, 1),
                "days_since_win": days_since_win,
                "days_since_activity": days_since_act,
                "days_without_booking": days_since_win if days_since_win is not None else days_since_act,
            },
            "sales": sales,
            "stages": user_stages,
            "activities": {
                "total": act["total"] or 0,
                "done": act["done"] or 0,
                "overdue": act["overdue"] or 0,
                "pending": act["pending"] or 0,
            },
            "activity_types": act_types,
            "recent_leads": recent_leads,
        }

    @api.model
    def _user_filter_sql(self, user_id, is_admin, target_ids):
        """Return (SQL filter string, params) for user scoping. Shared so all
        KPI queries use the same filter logic."""
        if user_id:
            return "AND l.user_id = %s", [user_id]
        elif not is_admin:
            return "AND l.user_id IN %s", [tuple(target_ids)]
        return "", []

    @api.model
    def _compute_transaction_stages(self, cr, lead_domain_base, is_admin, target_ids, user_id, date_filter, date_params):
        """Transaction pipeline stage tracker — count of active leads per
        pipeline stage. This is the "deal tracker" real estate managers
        need to see: how many leads are at each step of the transaction.
        Returns list sorted by stage sequence with counts and % of open."""
        won_stage_ids = self.env["crm.stage"].search([("is_won", "=", True)]).ids
        user_filter, params = self._user_filter_sql(user_id, is_admin, target_ids)
        if date_filter:
            user_filter = user_filter + date_filter
            params = params + (date_params or [])
        cr.execute(f"""
            SELECT
                s.id, s.name->>%s as stage_name, s.sequence,
                COUNT(l.id) FILTER (WHERE l.active = true) as count
            FROM crm_stage s
            LEFT JOIN crm_lead l ON l.stage_id = s.id {user_filter}
            GROUP BY s.id, s.name, s.sequence
            ORDER BY s.sequence
        """, (self.env.user.lang or 'en_US',) + tuple(params))
        rows = cr.dictfetchall()
        total_open = sum(r["count"] for r in rows)
        result = []
        for r in rows:
            pct = round((r["count"] / total_open * 100.0), 1) if total_open else 0
            result.append({
                "name": r["stage_name"],
                "count": r["count"],
                "pct": pct,
                "seq": r["sequence"],
            })
        result.sort(key=lambda x: x["seq"])
        return result

    @api.model
    def _compute_property_type_breakdown(self, cr, lead_domain_base, is_admin, target_ids, user_id, date_filter, date_params):
        """Property type breakdown for active listings (requires
        sgc_offplan_rental_property_management). Counts sale.contract by
        property_type (or falls back to contract type)."""
        if "sale.contract" not in self.env:
            return []
        try:
            Contract = self.env["sale.contract"]
        except Exception:
            return []
        params = []
        date_clause = ""
        if date_filter:
            # date_filter is built against crm_lead.create_date; re-point at contract.
            date_clause = " " + date_filter.replace("l.create_date", "c.create_date")
            params = list(date_params or [])
        cr.execute(f"""
            SELECT
                COALESCE(NULLIF(p.property_type, ''), 'Other') AS property_type,
                COUNT(c.id) AS count
            FROM sale_contract c
            JOIN property_details p ON c.property_id = p.id
            WHERE c.state IN ('draft', 'eoi', 'booked', 'confirmed', 'spa_issued')
              {date_clause}
            GROUP BY p.property_type
            ORDER BY count DESC
        """, tuple(params))
        return [
            {"name": r["property_type"], "count": r["count"]}
            for r in cr.dictfetchall()
        ]

    @api.model
    def _compute_listing_activity(self, cr, lead_domain_base, is_admin, target_ids, user_id, date_filter, date_params):
        """Listing activity summary — new/published/withdrawn listings over the
        selected date range. Real estate managers need to see listing velocity,
        not just the static "active listings" count. Measured over
        property.details (the listings themselves)."""
        if "property.details" not in self.env:
            return {"new": 0, "published": 0, "withdrawn": 0}

        date_clause = ""
        params = []
        if date_filter:
            # date_filter is built against crm_lead.create_date; re-point at listings.
            date_clause = " " + date_filter.replace("l.create_date", "p.create_date")
            params = list(date_params or [])

        result = {}
        cr.execute(f"""
            SELECT COUNT(*) FROM property_details p
            WHERE 1 = 1 {date_clause}
        """, tuple(params))
        result["new"] = cr.fetchone()[0] or 0

        cr.execute("SELECT COUNT(*) FROM property_details WHERE is_published_website = true")
        result["published"] = cr.fetchone()[0] or 0

        cr.execute("SELECT COUNT(*) FROM property_details WHERE active = false")
        result["withdrawn"] = cr.fetchone()[0] or 0
        return result

    @api.model
    def _compute_market_velocity(self, cr, lead_domain_base, is_admin, target_ids, user_id, date_filter, date_params):
        """Market velocity — ratio of closed to opened opportunities in the
        selected window. Shows how fast the market is moving and whether
        inventory (leads) is building up faster than it closes."""
        user_filter, params = self._user_filter_sql(user_id, is_admin, target_ids)
        if date_filter:
            user_filter = user_filter + date_filter
            params = params + (date_params or [])
        won_stage_ids = self.env["crm.stage"].search([("is_won", "=", True)]).ids
        won_sql = ",".join(map(str, won_stage_ids)) if won_stage_ids else "0"
        cr.execute(f"""
            SELECT
                COUNT(l.id) FILTER (WHERE l.active = true) as opened,
                SUM(CASE WHEN l.active = true AND l.stage_id IN ({won_sql}) THEN 1 ELSE 0 END) as closed
            FROM crm_lead l WHERE 1 = 1 {user_filter}
        """, tuple(params))
        row = cr.fetchone()
        opened = row[0] or 0 if row else 0
        closed = row[1] or 0 if row else 0
        velocity = round(closed / opened * 100.0, 1) if opened else None
        return {
            "opened": opened,
            "closed": closed,
            "velocity_pct": velocity,
            "trend": "healthy" if velocity and velocity >= 80 else ("warning" if velocity and velocity >= 50 else "alert"),
        }

    @api.model
    def _compute_commission_summary(self, cr, order_user_filter):
        """Commission summary — expected vs earned commission by salesperson.

        `order_user_filter` is an ORM domain (the same one the revenue cards
        use), not a SQL fragment. Keeping it as a domain means a salesperson
        can never see the company's top sellers or another rep's commission.
        """
        if "sale.order" not in self.env:
            return {"expected": 0, "earned": 0, "top_sellers": []}
        Order = self.env["sale.order"]
        base_domain = list(order_user_filter or [])

        earned_orders = Order.search(base_domain + [("state", "=", "sale")])
        expected_orders = Order.search(base_domain + [("state", "in", ("draft", "sent"))])
        earned_revenue = sum(earned_orders.mapped("amount_total"))
        expected_revenue = sum(expected_orders.mapped("amount_total"))

        commission_rate = 0.0
        if Order._fields.get("commission_rate"):
            rates = earned_orders.mapped("commission_rate")
            if rates:
                commission_rate = sum(rates) / len(rates)

        scoped_orders = Order.search(base_domain) if base_domain else Order.search([
            ("user_id", ">", 1),
        ])
        by_user = {}
        for order in scoped_orders:
            if not order.user_id:
                continue
            bucket = by_user.setdefault(order.user_id, {"earned": 0.0, "expected": 0.0})
            if order.state == "sale":
                bucket["earned"] += order.amount_total
            elif order.state in ("draft", "sent"):
                bucket["expected"] += order.amount_total
        top_sellers = []
        for user, values in sorted(
            by_user.items(), key=lambda item: item[1]["earned"], reverse=True
        )[:5]:
            top_sellers.append({
                "id": user.id,
                "name": user.partner_id.name or user.login,
                "earned": round(values["earned"], 2),
                "expected": round(values["expected"], 2),
                "earned_commission": round(values["earned"] * commission_rate / 100.0, 2),
                "expected_commission": round(values["expected"] * commission_rate / 100.0, 2),
            })
        return {
            "expected": round(expected_revenue, 2),
            "earned": round(earned_revenue, 2),
            "commission_rate": round(commission_rate, 2),
            "top_sellers": top_sellers,
        }

    @api.model
    def get_property_overview(self, user_id=None, date_range=None):
        """Developer + brokerage block: per-project inventory, collections and
        broker / internal sales rankings. Reuses
        property.details.get_development_kpis (the Executive Dashboard's own
        numbers) so the two dashboards can never disagree. {} when the
        property module is absent."""
        user_id = self._effective_user_id(user_id)
        is_admin = self._is_admin()
        if "property.details" not in self.env:
            return {}
        from datetime import timedelta
        today = fields.Date.context_today(self)
        days = {"today": 0, "7d": 6, "30d": 29, "90d": 89, "6m": 179, "12m": 364}
        d_from = d_to = False
        if date_range in days:
            d_from = today - timedelta(days=days[date_range])
        elif date_range and "," in date_range:
            d_from, d_to = date_range.replace("custom", "").strip("_").split(",", 1)
        # Portfolio KPIs are all-time so units, sales and collections share one scope
        # (the property module scopes only the financial figures by date).
        flt = {"date_from": False, "date_to": False, "salesperson_id": user_id or 0}
        try:
            Prop = self.env["property.details"]
            k = Prop.get_development_kpis(flt)
        except Exception:
            return {}
        ranks = self._rankings(d_from, d_to) if is_admin else {"brokers": [], "rms": []}
        self.env.cr.execute("SELECT COALESCE(SUM(sale_price), 0) FROM sale_contract WHERE state = 'draft'")
        k["draft_value"] = self.env.cr.fetchone()[0]
        if user_id:
            k.update(self._salesperson_contract_kpis(user_id))
        names = {p.code: p.name for p in self.env["property.project"].sudo().search([])}
        projects = [
            {"name": names.get(code) or code or "—", "units": v["units"], "sold": v["sold"],
             "available": max(v["units"] - v["sold"], 0), "sales_value": v["sales_value"],
             "collected": v["collected"]}
            for code, v in (k.get("per_project") or {}).items() if v["units"]
        ]
        projects.sort(key=lambda r: -r["units"])
        keys = ("total_units", "sold_units", "available_units", "sell_through_pct", "sales_value",
                "avg_psf_sold", "collected", "balance_due", "collection_pct", "draft_value")
        return {
            "kpi": {x: k.get(x) for x in keys},
            "projects": projects,
            "brokers": ranks["brokers"],
            "rms": ranks["rms"],
        }

    @api.model
    def _sold_contract_domain(self, user_id=None):
        """Sold contracts behind Revenue Closed / Collection / Balance Due. A
        contract belongs to the salesperson of its lead (every sold contract
        has one), the same rule as the market and ranking numbers."""
        # The property module's own sold states (not _SOLD_CONTRACT_STATES,
        # which also counts bookings), so the company total stays identical.
        dom = [("state", "in", ("spa_signed", "certificate_issued", "in_progress", "handover")),
               ("company_id", "in", self.env.companies.ids)]
        if user_id:
            dom.append(("lead_id.user_id", "=", user_id))
        return dom

    @api.model
    def _salesperson_contract_kpis(self, user_id):
        """property.details.get_development_kpis ignores the salesperson, so
        recompute its contract figures for one salesperson with the same
        formulas: collected = paid installments, balance due = price - paid
        (net of fees) + unit admin fees + registration fees."""
        Contract = self.env["sale.contract"].sudo()
        sold = Contract.search(self._sold_contract_domain(user_id))
        sales_value = sum(c.sale_price or 0.0 for c in sold)
        paid = self.env["sale.contract.installment"].sudo().search([
            ("state", "=", "paid"), ("contract_id.company_id", "in", self.env.companies.ids),
            ("contract_id.lead_id.user_id", "=", user_id)])
        collected = sum(i.amount or 0.0 for i in paid)
        units = sold.mapped("property_id")
        balance = sum((c.sale_price or 0.0) - ((c.total_paid or 0.0) - (c.total_paid_fees or 0.0)) for c in sold)
        balance += sum(units.mapped("admin_fee")) + sum(c.offplan_reg_fee_amount or 0.0 for c in sold)
        area = sum(u.area or 0.0 for u in units)
        drafts = Contract.search([("state", "=", "draft"), ("lead_id.user_id", "=", user_id)])
        return {
            "sales_value": sales_value, "collected": collected, "balance_due": balance,
            "collection_pct": 100.0 * collected / sales_value if sales_value else 0.0,
            "sold_units": len(sold), "avg_psf_sold": sales_value / area if area else 0.0,
            "draft_value": sum(c.sale_price or 0.0 for c in drafts),
        }

    # --- Markets: where leads come from and where buyers come from ---
    # Phone codes shared by several countries resolve to the main market.
    _SHARED_PHONE_CODE = {"1": "US", "7": "RU", "44": "GB", "47": "NO", "61": "AU",
                          "39": "IT", "212": "MA", "262": "RE", "358": "FI", "590": "GP", "599": "CW"}

    @api.model
    def _market_index(self, user_id=None, date_range=None):
        """Locate every scoped lead and every sold contract in a country.

        Lead country: the lead's own country, else its contact's country, else
        the country code of the client's phone number (+/00 prefix, or a UAE
        mobile 05xxxxxxxx). Contract country: the buyer's nationality, else the
        country of the contract's lead. Shared by get_market_data (numbers)
        and open_records (click-through), so both always describe the same
        records. Returns (markets, meta): markets = {code: {name, lead_ids,
        converted_ids, contract_ids, value}}."""
        import re
        _a, _t, base, _df, _dp, user_id = self._scope(user_id, date_range)
        is_admin = self._is_admin()
        # Same lead scope as the funnel SQL: every company of the group (leads
        # are filed under sister companies, contracts under one), limited to a
        # salesperson's own leads by `base`. Lists opened from here follow the
        # company switcher, like every Odoo list.
        Lead = self.env["crm.lead"].sudo().with_context(active_test=False)
        leads = Lead.search(base + self._date_range_domain(date_range))

        by_code = {}
        for c in self.env["res.country"].sudo().search([("phone_code", ">", 0)]):
            by_code.setdefault(str(c.phone_code), []).append(c)
        uae = self.env.ref("base.ae", raise_if_not_found=False)

        def phone_country(num):
            d = re.sub(r"[^\d+]", "", num or "")
            if d.startswith("00"):
                d = "+" + d[2:]
            if not d.startswith("+"):
                return uae if (uae and d.startswith("05") and len(d) == 10) else None
            d = d[1:]
            for k in (4, 3, 2, 1):
                cands = by_code.get(d[:k])
                if cands:
                    if len(cands) == 1:
                        return cands[0]
                    pref = self._SHARED_PHONE_CODE.get(d[:k])
                    return next((c for c in cands if c.code == pref), cands[0])
            return None

        markets, how = {}, {"lead": 0, "contact": 0, "phone": 0, "unknown": 0}

        def bucket(country):
            return markets.setdefault(country.code, {"name": country.name, "lead_ids": [], "converted_ids": [],
                                                     "contract_ids": [], "value": 0.0, "lead_month": {}})

        lead_country = {}
        has_mobile = "mobile" in Lead._fields
        for lead in leads:
            c, src = lead.country_id, "lead"
            if not c:
                c, src = lead.partner_id.country_id, "contact"
            if not c:
                mobile = lead.mobile if has_mobile else False  # crm.lead.mobile is gone in Odoo 19
                c, src = phone_country(lead.phone or mobile or lead.partner_id.phone), "phone"
            if not c:
                how["unknown"] += 1
                continue
            how[src] += 1
            lead_country[lead.id] = c
            b = bucket(c)
            b["lead_ids"].append(lead.id)
            b["lead_month"][lead.id] = lead.create_date.strftime("%Y-%m")

        if "sale.contract" in self.env:
            Contract = self.env["sale.contract"].sudo()
            today = fields.Date.context_today(self)
            days = {"today": 0, "7d": 6, "30d": 29, "90d": 89, "6m": 179, "12m": 364}
            dom = [("state", "in", ("spa_signed", "certificate_issued", "in_progress", "handover")),
                   ("company_id", "in", self.env.companies.ids)]
            if date_range in days:
                dom.append(("contract_date", ">=", today - timedelta(days=days[date_range])))
            elif date_range and "," in date_range:
                try:
                    d_from, d_to = (fields.Date.to_date(x.replace("custom", "").strip("_"))
                                    for x in date_range.split(",", 1))
                    dom += [("contract_date", ">=", d_from), ("contract_date", "<=", d_to)]
                except Exception:
                    pass
            if user_id or not is_admin:
                # A salesperson's buyers are the contracts of their own leads.
                dom.append(("lead_id", "in", leads.ids))
            nat = "buyer_nationality_id" in Contract._fields
            for c in Contract.search(dom):
                if c.lead_id.id in lead_country:
                    bucket(lead_country[c.lead_id.id])["converted_ids"].append(c.lead_id.id)
                country = (c.buyer_nationality_id if nat else False) or lead_country.get(c.lead_id.id)
                if country:
                    b = bucket(country)
                    b["contract_ids"].append(c.id)
                    b["value"] += c.sale_price or 0.0
        for b in markets.values():
            b["converted_ids"] = sorted(set(b["converted_ids"]))
        return markets, {"leads": len(leads), "located": how}

    @api.model
    def get_market_data(self, user_id=None, date_range=None):
        """Market table + KPIs for the marketing-investment section."""
        user_id = self._effective_user_id(user_id)
        markets, meta = self._market_index(user_id, date_range)
        tot_leads = sum(len(b["lead_ids"]) for b in markets.values())
        tot_value = sum(b["value"] for b in markets.values())
        home = self.env.company.country_id.code or "AE"
        rows = []
        for code, b in markets.items():
            leads, conv, buyers = len(b["lead_ids"]), len(b["converted_ids"]), len(b["contract_ids"])
            ls = 100.0 * leads / tot_leads if tot_leads else 0.0
            vs = 100.0 * b["value"] / tot_value if tot_value else 0.0
            # Invest more: the market brings a bigger share of sales value than
            # of leads. Review spend: many leads, little sales value.
            if vs >= 3 and vs >= 1.5 * ls:
                signal = "invest"
            elif leads >= 10 and ls >= 2 * vs:
                signal = "review"
            else:
                signal = "hold"
            rows.append({"code": code, "name": b["name"], "leads": leads, "converted": conv,
                         "conv_pct": round(100.0 * conv / leads, 1) if leads else None,
                         "buyers": buyers, "value": round(b["value"], 2),
                         "lead_share": round(ls, 1), "value_share": round(vs, 1), "signal": signal})
        rows.sort(key=lambda r: (-r["value"], -r["leads"]))
        with_buyers = [r for r in rows if r["buyers"]]
        eligible = [r for r in rows if r["leads"] >= 10 and r["conv_pct"] is not None]
        best = max(eligible, key=lambda r: (r["conv_pct"], r["leads"]), default=None)
        intl = sum(r["value"] for r in rows if r["code"] != home)
        located = meta["leads"] - meta["located"]["unknown"]
        # Lead movement: leads created per month (last 12 months up to now) for
        # the 5 markets with the most leads in that window. Same lead ids as
        # the click-through (market_leads + month), so point = list count.
        seen = sorted({m for b in markets.values() for m in b["lead_month"].values()})
        months = []
        if seen:
            y, mo = map(int, seen[0].split("-"))
            end = fields.Date.context_today(self).strftime("%Y-%m")
            while True:
                months.append("%04d-%02d" % (y, mo))
                if months[-1] >= end:
                    break
                y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
            months = months[-12:]
        series = []
        for code, b in markets.items():
            per = Counter(m for m in b["lead_month"].values() if m in months)
            if per:
                series.append({"code": code, "name": b["name"], "total": sum(per.values()),
                               "data": [per.get(m, 0) for m in months]})
        series.sort(key=lambda r: -r["total"])
        return {
            "movement": {"months": months, "series": series[:5]},
            "rows": rows[:15],
            "kpi": {
                "top_market": with_buyers[0] if with_buyers else None,
                "buyer_markets": len(with_buyers),
                "intl_value_pct": round(100.0 * intl / tot_value, 1) if tot_value else None,
                "best_conv": best,
                "located_pct": round(100.0 * located / meta["leads"], 1) if meta["leads"] else None,
                "located": meta["located"], "leads": meta["leads"],
                "converted": sum(len(b["converted_ids"]) for b in markets.values()),
                "located_leads": tot_leads,
            },
        }

    # Contract states that represent a real sale. Draft / EOI are not yet
    # sales, and cancelled / refunded contracts are excluded from value.
    _SOLD_CONTRACT_STATES = (
        "booked", "confirmed", "spa_issued", "spa_signed",
        "certificate_issued", "in_progress", "handover",
    )

    @api.model
    def _external_broker_user_ids(self):
        """User ids that represent external brokerages, not in-house staff.

        Registered brokers carry the ``sgc_is_broker`` flag and are portal
        users (``share=True``). Legacy brokerage logins created before the
        registration flow (e.g. "DECA Brokerage") carry no flag at all, so
        their partner name is also matched against the comma-separated
        keyword list in the ``sgc_crm_dashboard.external_broker_keywords``
        system parameter. Keeping the list in a parameter lets a tenant add
        its own brokerages without a code change.
        """
        User = self.env["res.users"].sudo().with_context(active_test=False)
        Partner = self.env["res.partner"].sudo()
        domain = [("share", "=", True)]
        for field in ("sgc_is_broker", "is_commission_agent"):
            if field in User._fields:
                domain = ["|"] + domain + [(field, "=", True)]
        ids = set(User.search(domain).ids)
        if "user_type" in Partner._fields:
            ids.update(User.search([("partner_id.user_type", "=", "broker")]).ids)
        raw = self.env["ir.config_parameter"].sudo().get_param(
            "sgc_crm_dashboard.external_broker_keywords",
            "brokerage,brokers,realty,real estate,estates,properties",
        ) or ""
        for term in (t.strip() for t in raw.split(",")):
            if term:
                ids.update(User.search([("partner_id.name", "ilike", term)]).ids)
        # Explicit overrides for tenants whose accounts do not follow the
        # naming convention: add known brokerage logins by id, and force any
        # mis-detected staff member back into the internal list.
        def _param_ids(key):
            val = self.env["ir.config_parameter"].sudo().get_param(key, "") or ""
            return {int(t) for t in val.replace(";", ",").split(",") if t.strip().isdigit()}
        ids.update(_param_ids("sgc_crm_dashboard.external_broker_user_ids"))
        ids.difference_update(_param_ids("sgc_crm_dashboard.internal_salesperson_user_ids"))
        return ids

    @api.model
    def _rankings(self, date_from=False, date_to=False, limit=10):
        """Top external brokers and internal salespeople by real contract value.

        Internal sales are attributed through the CRM lead that generated the
        contract (``sale_contract.lead_id`` -> ``crm_lead.user_id``), i.e. the
        salesperson who actually owned and closed the deal — not through the
        sparse internal commission lines. Brokerage logins are excluded from
        the internal bucket and ranked in the broker bucket instead.

        Broker rankings combine external commission recipients with brokerage
        contract owners, so a broker with no commission line (e.g. an imported
        brokerage account such as DECA) still shows its real contracts.
        Cancelled / refunded contracts are excluded and each contract counts
        once per person.
        """
        out = {"brokers": [], "rms": []}
        if "sale.contract" not in self.env:
            return out
        cr = self.env.cr
        extra, params = "", []
        if date_from:
            extra += " AND c.contract_date >= %s"
            params.append(date_from)
        if date_to:
            extra += " AND c.contract_date <= %s"
            params.append(date_to)
        sold_sql = ",".join("'%s'" % s for s in self._SOLD_CONTRACT_STATES)
        cancelled_sql = "'cancelled', 'refunded'"
        company_ids = tuple(self.env.companies.ids)
        broker_ids = tuple(self._external_broker_user_ids()) or (0,)

        # External brokers: commission recipients UNION brokerage contract owners
        if "property.commission.line" in self.env:
            cr.execute(f"""
                WITH ext_pairs AS (
                    SELECT l.partner_id, l.contract_id
                    FROM property_commission_line l
                    WHERE l.category = 'external' AND l.partner_id IS NOT NULL
                    UNION
                    SELECT u.partner_id, c.id
                    FROM sale_contract c
                    JOIN crm_lead l ON l.id = c.lead_id
                    JOIN res_users u ON u.id = l.user_id
                    WHERE u.id IN %s
                )
                SELECT p.id, p.name, COUNT(*),
                       COUNT(*) FILTER (WHERE c.state IN ({sold_sql})),
                       COALESCE(SUM(c.sale_price), 0)
                FROM ext_pairs x
                JOIN sale_contract c ON c.id = x.contract_id
                JOIN res_partner p ON p.id = x.partner_id
                WHERE c.state NOT IN ({cancelled_sql})
                  AND c.company_id IN %s {extra}
                GROUP BY p.id, p.name
                ORDER BY 5 DESC, 3 DESC, 2
                LIMIT %s
            """, [broker_ids, company_ids] + params + [limit])
            out["brokers"] = [
                {"id": r[0], "name": r[1], "deals": r[2], "confirmed": r[3],
                 "value": round(float(r[4] or 0), 2), "rank": n}
                for n, r in enumerate(cr.fetchall(), 1)
            ]

        # Internal salespeople: contract-owning CRM users, brokerages removed
        cr.execute(f"""
            SELECT u.id, COALESCE(p.name, u.login), COUNT(DISTINCT c.id),
                   COUNT(DISTINCT c.id) FILTER (WHERE c.state IN ({sold_sql})),
                   COALESCE(SUM(c.sale_price), 0)
            FROM sale_contract c
            JOIN crm_lead l ON l.id = c.lead_id
            JOIN res_users u ON u.id = l.user_id
            LEFT JOIN res_partner p ON p.id = u.partner_id
            WHERE c.state NOT IN ({cancelled_sql})
              AND c.company_id IN %s
              AND u.id NOT IN %s {extra}
            GROUP BY u.id, p.name, u.login
            ORDER BY 5 DESC, 3 DESC, 2
            LIMIT %s
        """, [company_ids, broker_ids] + params + [limit])
        out["rms"] = [
            {"id": r[0], "name": r[1], "deals": r[2], "confirmed": r[3],
             "value": round(float(r[4] or 0), 2), "rank": n}
            for n, r in enumerate(cr.fetchall(), 1)
        ]
        return out

    @api.model
    def get_ticker(self, user_id=None):
        """Headlines for the screen-mode news ticker: [{kind, text}], kind in
        win | alert | info. Built from live data; no client names (it is shown
        on a shared screen). An optional free-text banner can be set in
        ir.config_parameter ``sgc_crm_dashboard.ticker_message``.

        The same person scope as the dashboard applies: admins viewing all
        users get the company feed, everyone else only sees their own wins,
        new leads and overdue follow-ups.
        """
        user_id = self._effective_user_id(user_id)
        cr = self.env.cr
        items = []
        msg = self.env["ir.config_parameter"].sudo().get_param("sgc_crm_dashboard.ticker_message")
        if msg:
            items.append({"kind": "info", "text": msg})

        lead_filter = ""
        lead_params = []
        activity_filter = ""
        activity_params = []
        if user_id:
            lead_filter = " AND l.user_id = %s"
            lead_params = [user_id]
            activity_filter = " AND a.user_id = %s"
            activity_params = [user_id]

        won_ids = self.env["crm.stage"].search([("is_won", "=", True)]).ids
        if won_ids:
            cr.execute(f"""
                SELECT COALESCE(p.name, u.login), COUNT(*)
                FROM crm_lead l JOIN res_users u ON u.id = l.user_id
                LEFT JOIN res_partner p ON p.id = u.partner_id
                WHERE l.stage_id IN %s AND l.date_closed >= CURRENT_DATE
                  {lead_filter}
                GROUP BY 1 ORDER BY 2 DESC LIMIT 3
            """, [tuple(won_ids)] + lead_params)
            for name, n in cr.fetchall():
                items.append({"kind": "win", "text": f"{name} closed {n} deal{'s' if n > 1 else ''} today"})

        cr.execute(
            "SELECT COUNT(*) FROM crm_lead l "
            "WHERE l.active AND l.create_date >= CURRENT_DATE" + lead_filter,
            lead_params,
        )
        n = cr.fetchone()[0]
        if n:
            items.append({"kind": "info", "text": f"{n} new lead{'s' if n > 1 else ''} received today"})

        cr.execute(
            "SELECT COUNT(*) FROM mail_activity a "
            "WHERE a.res_model = 'crm.lead' AND a.date_deadline < CURRENT_DATE"
            + activity_filter,
            activity_params,
        )
        n = cr.fetchone()[0]
        if n:
            items.append({"kind": "alert", "text": f"{n} overdue follow-up{'s' if n > 1 else ''} need attention"})

        # Contract value / broker rankings are company-wide and cannot be
        # attributed to one CRM user, so only show them on the all-users view.
        if not user_id and "sale.contract" in self.env:
            try:
                for c in self.env["sale.contract"].sudo().search([("state", "in", ("spa_signed", "certificate_issued", "in_progress", "handover"))], limit=5, order="id desc"):
                    items.append({"kind": "win", "text": f"New sale: {c.property_id.name or c.name} · AED {self._abbrev(c.sale_price or 0)}"})
                ranks = self._rankings(limit=1)
                for label, rows in (("Top broker", ranks["brokers"]), ("Top salesperson", ranks["rms"])):
                    if rows:
                        items.append({"kind": "info", "text": f"{label}: {rows[0]['name']} · AED {self._abbrev(rows[0]['value'])}"})
            except Exception:
                pass
        return items

    @staticmethod
    def _abbrev(n):
        for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
            if abs(n) >= div:
                return f"{n / div:.1f}".rstrip("0").rstrip(".") + suf
        return str(round(n))
