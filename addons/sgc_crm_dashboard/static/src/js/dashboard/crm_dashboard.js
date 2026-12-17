/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { Component, onMounted, onPatched, onWillUnmount, useRef, useState } from "@odoo/owl";
import { loadJS } from "@web/core/assets";

export class CrmDashboard extends Component {
    static template = "sgc_crm_dashboard.Dashboard";
    static props = { ...standardActionServiceProps };
    // Positional keys matching the fixed bucket order dashboard.py's
    // pipeline_aging always returns them in (0-7d, 8-30d, 31-60d, 61-90d,
    // 90d+), so the label at index i maps to backend bucket key i here.
    static AGING_BUCKET_KEYS = ["0-7", "8-30", "31-60", "61-90", "90p"];

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.action = useService("action");
        this.state = useState({
            kpi: {},
            funnel: [],
            stages: [],
            salesperson: [],
            monthly: [],
            pipeline_aging: [],
            owner_pipeline: [],
            pipeline_by_source: [],
            qualification: {},
            loading: true,
            selectedSalesperson: null,
            salespersonDetail: null,
            detailLoading: false,
            isAdmin: false,
            allUsers: [],
            selectedUserId: null,
            currentUserId: null,
            selectedDateRange: "all",
            tv: false,
            rev: 0,
            entered: false,
            refreshInterval: 60,
            ticker: [],
            property: { kpi: {}, projects: [], brokers: [], rms: [] },
            market: { kpi: {}, rows: [], movement: { months: [], series: [] } },
            funnelBox: { w: 440, h: 560 },
        });
        this.funnelBox = useRef("funnelBox");
        this.chartRefs = {
            projectChart: useRef("projectChart"),
            projectSalesChart: useRef("projectSalesChart"),
            movementLineChart: useRef("movementLineChart"),
            wonLostChart: useRef("wonLostChart"),
            funnelChart: useRef("funnelChart"),
            agingChart: useRef("agingChart"),
            sourceChart: useRef("sourceChart"),
            sourceConversionChart: useRef("sourceConversionChart"),
            marketChart: useRef("marketChart"),
            marketMoveChart: useRef("marketMoveChart"),
        };
        this.root = useRef("root");
        this.charts = {};
        this._chartCanvas = {};
        this._chartsReady = false;
        this._timers = [];
        this._tickerKey = null;
        // The count-up is an entrance effect. Re-running it on every refresh
        // makes the wallboard restart its numbers every minute, which reads
        // as a flicker, so it only ever runs for the first paint.
        this._animateNext = true;

        // Charts and count-up must run after OWL has put the final data in the DOM,
        // never on a timer (timers fire before the render in throttled tabs).
        onPatched(() => {
            this._observeFunnel();
            if (!this._afterPatch) return;
            this._afterPatch = false;
            this._cancelCountAnimations();
            this.renderCharts();
            if (this._animateNext) {
                this._animateNext = false;
                this.animateCounts();
            }
            if (!this._entered) {
                this._entered = true;
                // Let the entrance animation play once, then freeze it so that
                // no later refresh can replay it.
                setTimeout(() => {
                    this.state.entered = true;
                }, 1200);
            }
        });

        onWillUnmount(() => {
            this._funnelRo?.disconnect();
            this.stopTv();
            this.destroyCharts();
        });

        onMounted(async () => {
            this._observeFunnel();
            await this.loadDashboard();
            if (this.constructor.autoTv) {
                await this.toggleTv();
            }
        });
    }

    async loadDashboard(userId, dateRange = this.state.selectedDateRange, silent = false) {
        if (!silent) {
            this.state.loading = true;
        }
        try {
            const params = userId ? [userId] : [];
            const data = await this.orm.call("crm.dashboard", "get_dashboard_data", params, { date_range: dateRange });
            this.state.kpi = data.kpi;
            this.state.funnel = data.funnel;
            this.state.stages = data.stages;
            this.state.salesperson = data.salesperson;
            this.state.monthly = data.monthly;
            this.state.pipeline_aging = data.pipeline_aging || [];
            this.state.owner_pipeline = data.owner_pipeline || [];
            this.state.pipeline_by_source = data.pipeline_by_source || [];
            this.state.qualification = data.qualification || {};
            this.state.isAdmin = data.is_admin;
            this.state.allUsers = data.all_users || [];
            this.state.selectedUserId = data.selected_user_id || null;
            this.state.currentUserId = data.current_user_id;
            this.state.selectedSalesperson = null;
            this.state.salespersonDetail = null;
            if (data.refresh_interval) {
                this.state.refreshInterval = data.refresh_interval;
            }
        } catch (e) {
            // A background refresh must never flash an error over a working
            // wallboard. The numbers already on screen are the last known good
            // ones, so keep them and only log the failure.
            if (silent) {
                console.warn("[crm_dashboard] refresh failed, keeping last data:", e);
            } else {
                this.notification.add("Failed to load dashboard data", { type: "danger" });
            }
        } finally {
            this.state.loading = false;
        }

        // Non-fatal: property/developer block needs the property module.
        try {
            const p = await this.orm.call("crm.dashboard", "get_property_overview", [this.state.selectedUserId], { date_range: dateRange });
            this.state.property = { kpi: {}, projects: [], brokers: [], rms: [], ...p };
        } catch (e) {
            this.state.property = { kpi: {}, projects: [], brokers: [], rms: [] };
        }
        try {
            const m = await this.orm.call("crm.dashboard", "get_market_data", [this.state.selectedUserId], { date_range: dateRange });
            this.state.market = { kpi: {}, rows: [], movement: { months: [], series: [] }, ...m };
        } catch (e) {
            this.state.market = { kpi: {}, rows: [], movement: { months: [], series: [] } };
        }

        let ticker = [];
        try {
            ticker = await this.orm.call("crm.dashboard", "get_ticker", [this.state.selectedUserId]);
        } catch (e) { /* ticker is optional */ }

        await this._ensureChartJs();
        // Only touch the ticker when its content actually changed. Re-assigning
        // it restarts the CSS scroll animation, so the ticker would jump back
        // to the left on every refresh.
        const tickerKey = ticker.map(t => `${t.kind}:${t.text}`).join("|");
        if (tickerKey !== this._tickerKey) {
            this._tickerKey = tickerKey;
            this.state.ticker = ticker;
        }
        // Last state write. `rev` is always read by the template, so this forces a patch
        // (state.ticker alone is only read in screen mode) and triggers onPatched above.
        this._afterPatch = true;
        this.state.rev++;
    }

    /** Screen mode: fullscreen, auto-refresh, slow auto-scroll, ticker. */
    async toggleTv() {
        if (this.state.tv) {
            this.stopTv();
            if (document.fullscreenElement) {
                document.exitFullscreen().catch(() => {});
            }
            return;
        }
        this.state.tv = true;
        try {
            await this.root.el.requestFullscreen();
        } catch (e) { /* kiosk browsers may refuse; screen mode still works */ }
        // Refresh cadence comes from the server (ir.config_parameter
        // sgc_crm_dashboard.refresh_interval) so a wallboard can be slowed
        // down without a redeploy.
        const refreshMs = Math.max(15, Number(this.state.refreshInterval) || 60) * 1000;
        this._timers.push(setInterval(() => this.loadDashboard(this.state.selectedUserId, this.state.selectedDateRange, true), refreshMs));
        let dir = 1, pausedUntil = 0;
        const pause = () => { pausedUntil = Date.now() + 15000; };
        this.root.el.addEventListener("wheel", pause);
        this.root.el.addEventListener("touchstart", pause);
        this._timers.push(setInterval(() => {
            const el = this.root.el;
            if (!el || Date.now() < pausedUntil) return;
            el.scrollTop += dir;
            if (el.scrollTop + el.clientHeight >= el.scrollHeight - 1 || el.scrollTop <= 0) {
                dir = -dir;
                pausedUntil = Date.now() + 5000;
            }
        }, 40));
        this._onFsChange = () => { if (!document.fullscreenElement && this.state.tv) this.stopTv(); };
        document.addEventListener("fullscreenchange", this._onFsChange);
    }

    stopTv() {
        this.state.tv = false;
        this._timers.forEach(clearInterval);
        this._timers = [];
        if (this._onFsChange) {
            document.removeEventListener("fullscreenchange", this._onFsChange);
        }
    }

    /** Ticker scroll time scales with text length so speed stays constant. */
    get tickerSeconds() {
        const chars = this.state.ticker.reduce((n, t) => n + t.text.length + 8, 0);
        return Math.max(30, Math.round(chars * 0.25));
    }

    /** Count KPI numbers up from zero ("1,234", "12.5%", "3.2M" keep their affixes). */
    animateCounts() {
        this._cancelCountAnimations();
        this._countAnims = [];
        this.root.el?.querySelectorAll(".o_kpi_value").forEach((el) => {
            const original = el.textContent.trim();
            const m = /^([^\d-]*)(-?[\d,]*\.?\d+)(.*)$/.exec(original);
            if (!m) return;
            const target = parseFloat(m[2].replace(/,/g, ""));
            const decimals = (m[2].split(".")[1] || "").length;
            const node = el.firstChild; // mutate OWL's own text node; replacing it would orphan OWL's reference
            if (!node) return;
            const start = performance.now();
            const anim = { node, raf: 0, original, last: null };
            const tick = (now) => {
                const t = Math.min((now - start) / 900, 1);
                const v = target * (1 - Math.pow(1 - t, 3));
                const text = m[1] + v.toLocaleString("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals }) + m[3];
                anim.last = text;
                node.nodeValue = text;
                if (t < 1) {
                    anim.raf = requestAnimationFrame(tick);
                } else {
                    anim.raf = 0;
                    this._countAnims = (this._countAnims || []).filter(a => a !== anim);
                }
            };
            anim.raf = requestAnimationFrame(tick);
            this._countAnims.push(anim);
        });
    }

    /**
     * Stop a running count-up.
     *
     * The animation writes straight into OWL's text node, so it has to be
     * stopped before the next render, and the real number has to go back on
     * screen. The node is only rewritten when it still holds the value the
     * animation put there: if OWL has already written a fresh value, that one
     * is the correct one and must be kept.
     */
    _cancelCountAnimations() {
        (this._countAnims || []).forEach(a => {
            if (a.raf) {
                cancelAnimationFrame(a.raf);
            }
            if (a.node && a.node.nodeValue === a.last) {
                a.node.nodeValue = a.original;
            }
        });
        this._countAnims = [];
    }

    async _ensureChartJs() {
        if (typeof Chart === "undefined") {
            await loadJS("/web/static/lib/Chart/Chart.js");
        }
        // Dashboard is dark: Chart.js defaults (dark text, light grid) are unreadable on it.
        Chart.defaults.color = "#A7B4C6";
        Chart.defaults.borderColor = "rgba(255,255,255,0.08)";
    }

    /** KPI scorecards: one flat list per row so every card renders identically. */
    get salesCards() {
        const k = this.state.kpi;
        const pct = (v) => (v === null || v === undefined ? "N/A" : v + "%");
        // Property tenants book through sale.contract, not sale.order: prefer those figures when present.
        const pk = this.state.property.kpi;
        const hasP = pk.total_units != null;
        return [
            { label: "Open Pipeline", value: this.formatNumber(k.pipeline), icon: "fa-line-chart", color: "#C7A23A", kind: "kpi_pipeline" },
            { label: "Pending Bookings", value: this.formatAbbrev(hasP ? pk.draft_value : k.revenue_proposal), sub: "AED · draft contracts", icon: "fa-money", color: "#4DA3FF", kind: "kpi_revenue" },
            { label: "Deals Won", value: this.formatNumber(k.won), icon: "fa-trophy", color: "#F4B740", kind: "kpi_won" },
            { label: "Revenue Closed", value: this.formatAbbrev(hasP ? pk.sales_value : k.revenue_converted), sub: "AED · signed contracts", icon: "fa-check-circle", color: "#1EC198", kind: "kpi_revenue" },
            { label: "Win Rate", value: pct(k.conversion_rate), sub: "won / all leads", icon: "fa-bullseye", color: "#7D7EAF", kind: "kpi_won" },
            { label: "Avg Days to Close", value: k.avg_dom != null ? k.avg_dom + "d" : "N/A", sub: "lead created → won", icon: "fa-clock-o", color: "#BD85BA" },
        ];
    }

    get opsCards() {
        const k = this.state.kpi;
        const pk = this.state.property.kpi;
        const hasP = pk.total_units != null;
        const pct = (v) => (v === null || v === undefined ? "N/A" : v + "%");
        return [
            { label: "Speed to Lead", value: k.response_time_hours != null ? k.response_time_hours + "h" : "N/A", sub: "created → first activity", icon: "fa-bolt", color: "#F4B740" },
            { label: "Activities / Lead", value: k.activities_per_lead != null ? k.activities_per_lead : "N/A", sub: "calls, visits, follow-ups", icon: "fa-tasks", color: "#4DA3FF" },
            { label: "Stalled Rate", value: pct(k.stalled_deal_rate), sub: "no activity 14+ days", icon: "fa-pause-circle", color: "#FF5A5F" },
            { label: "Avg Deal Size", value: this.formatAbbrev(hasP && pk.sold_units ? pk.sales_value / pk.sold_units : k.avg_sale_price), sub: "AED · per signed contract", icon: "fa-tag", color: "#C7A23A" },
            { label: "Balance Due", value: hasP ? this.formatAbbrev(pk.balance_due) : pct(k.quota_attainment), sub: hasP ? "AED · left to collect" : "revenue vs team target", icon: "fa-hourglass-half", color: "#1EC198" },
            { label: "Collection Rate", value: pct(this.state.property.kpi.collection_pct != null ? Math.round(this.state.property.kpi.collection_pct * 10) / 10 : null), sub: "collected ÷ sales value", icon: "fa-credit-card", color: "#7D7EAF" },
        ];
    }

    /** Developer scorecard from the property module. */
    get propertyCards() {
        const k = this.state.property.kpi;
        const n = (v) => this.formatNumber(v);
        const ok = k.total_units != null;
        return [
            { label: "Total Units", value: ok ? n(k.total_units) : "N/A", sub: "inventory", icon: "fa-building", color: "#4DA3FF" },
            { label: "Units Sold", value: ok ? n(k.sold_units) : "N/A", sub: ok ? `${n(k.available_units)} available` : "", icon: "fa-key", color: "#1EC198" },
            { label: "Sell-through", value: ok ? Math.round(k.sell_through_pct * 10) / 10 + "%" : "N/A", sub: "sold ÷ total units", icon: "fa-tachometer", color: "#F4B740" },
            { label: "Sales Value", value: ok ? this.formatAbbrev(k.sales_value) : "N/A", sub: "AED · sold contracts", icon: "fa-money", color: "#C7A23A" },
            { label: "Collected", value: ok ? this.formatAbbrev(k.collected) : "N/A", sub: ok ? `AED · ${this.formatAbbrev(k.balance_due)} due` : "", icon: "fa-credit-card", color: "#1EC198" },
            { label: "Avg Price / sqft", value: ok ? this.formatNumber(Math.round(k.avg_psf_sold)) : "N/A", sub: "AED · sold units", icon: "fa-area-chart", color: "#BD85BA" },
        ];
    }

    /**
     * Funnel layers for the sticky SVG sales funnel (technique ported from
     * pg_crm_dashboard). Counts are cumulative ("reached this stage or
     * beyond"), so conversion is measured against the previous stage's
     * cumulative total — matches the header copy "leads that reached
     * each stage".
     */
    get funnelLayers() {
        // Leads currently in each stage (same number as Odoo's pipeline). Every
        // stage is shown, empty ones as 0, so the funnel is the whole pipeline.
        // Share = % of all funnel leads.
        const f = this.state.funnel || [];
        const n = f.length;
        if (!n) return [];
        const total = f.reduce((a, s) => a + (s.count || 0), 0);
        // Fill the measured box edge to edge: layer height and type scale with
        // the space the column gives the funnel.
        const { w: W, h: Hb } = this.state.funnelBox;
        const G = 6, padTop = 10, padBottom = 2;
        const H = Math.max(40, (Hb - padTop - padBottom - G * (n - 1)) / n);
        const cx = W / 2, top = W / 2 - 2, bottom = Math.max(70, W * 0.18);
        const RAMP = ["#86b6ef", "#5598e7", "#2a78d6", "#1c5cab", "#104281", "#0d366b"];
        const half = (i) => top - ((top - bottom) * i) / n;
        const fsNum = Math.round(Math.min(44, Math.max(18, H * 0.34)));
        const fsName = Math.round(Math.min(17, Math.max(11, H * 0.17)));
        const fsConv = Math.round(Math.min(15, Math.max(10, H * 0.15)));
        const three = H >= 62;
        const cap = fsNum * 0.72;
        const block = fsName + 4 + cap + (three ? 6 + fsConv : 0);
        return f.map((s, i) => {
            const y0 = padTop + i * (H + G), y1 = y0 + H, a = half(i), b = half(i + 1), y = y0 + H / 2;
            const color = RAMP[n <= 1 ? RAMP.length - 1 : Math.round((i * (RAMP.length - 1)) / (n - 1))];
            const yTop = y - block / 2 + 2;
            const yNum = yTop + fsName + 4 + cap;
            return {
                ...s, id: s.id != null ? s.id : i, count: s.count || 0, color,
                ids: s.id != null ? [s.id] : [],
                ink: RAMP.indexOf(color) >= 2 ? "#ffffff" : "#0b0b0b",
                points: `${cx - a},${y0} ${cx + a},${y0} ${cx + b},${y1} ${cx - b},${y1}`,
                rim: { cx, cy: y0, rx: a, ry: Math.min(9, H * 0.12) },
                fsNum, fsName, fsConv,
                yName: yTop + fsName * 0.8, yNum, yConv: three ? yNum + 6 + fsConv * 0.85 : null,
                share: total ? (100 * (s.count || 0)) / total : 0,
            };
        });
    }

    /** Keep state.funnelBox equal to the funnel area's size (column height, card width). */
    _observeFunnel() {
        const el = this.funnelBox.el;
        if (!el || el === this._funnelEl || typeof ResizeObserver === "undefined") return;
        this._funnelRo?.disconnect();
        this._funnelEl = el;
        this._funnelRo = new ResizeObserver(([entry]) => {
            const w = Math.round(entry.contentRect.width), h = Math.round(entry.contentRect.height);
            const cur = this.state.funnelBox;
            if (w > 0 && h > 0 && (w !== cur.w || h !== cur.h)) this.state.funnelBox = { w, h };
        });
        this._funnelRo.observe(el);
    }

    /** Market KPIs: where buyers and convertible leads come from (real CRM + contract data). */
    get marketTiles() {
        const k = this.state.market.kpi || {};
        const top = k.top_market, best = k.best_conv, loc = k.located || {};
        const pct = (v) => (v === null || v === undefined ? "N/A" : v + "%");
        return [
            { label: "Top Buyer Market", value: top ? top.name : "N/A", text: true, icon: "fa-globe", color: "#1EC198",
              sub: top ? `AED ${this.formatAbbrev(top.value)} · ${top.value_share}% of sales` : "no buyer nationality yet",
              kind: top ? "market_contracts" : null, params: top ? { code: top.code } : {} },
            { label: "Best-Converting Market", value: best ? best.name : "N/A", text: true, icon: "fa-line-chart", color: "#4DA3FF",
              sub: best ? `${best.conv_pct}% of ${best.leads} leads bought` : "needs 10+ leads in one market",
              kind: best ? "market_leads" : null, params: best ? { code: best.code } : {} },
            { label: "International Sales", value: pct(k.intl_value_pct), icon: "fa-plane", color: "#C7A23A",
              sub: "of sales from non-UAE buyers" },
            { label: "Buyer Nationalities", value: k.buyer_markets != null ? k.buyer_markets : "N/A", icon: "fa-flag", color: "#BD85BA",
              sub: "markets with sold contracts" },
            { label: "Lead → Sale", value: pct(k.located_leads ? Math.round((1000 * (k.converted || 0)) / k.located_leads) / 10 : null),
              icon: "fa-exchange", color: "#1EC198", sub: `${k.converted || 0} of ${k.located_leads || 0} located leads bought` },
            { label: "Lead Location Known", value: pct(k.located_pct), icon: "fa-map-marker", color: "#4DA3FF",
              sub: `${loc.lead || 0} lead · ${loc.contact || 0} contact · ${loc.phone || 0} phone code` },
        ];
    }

    /** Trimmed scorecard: exactly six KPIs, no overlap with the old three rows. */
    get scoreCards() {
        const k = this.state.kpi || {}, pk = this.state.property?.kpi || {};
        const hasP = pk.total_units != null;
        const who = this.state.selectedUserId || !this.state.isAdmin ? "salesperson" : "company";
        const pct = (v) => (v === null || v === undefined ? "N/A" : v + "%");
        return [
            { label: "Win Rate", value: pct(k.conversion_rate), sub: "won ÷ all leads", icon: "fa-bullseye", color: "#C7A23A", kind: "kpi_won" },
            { label: "Avg Days to Close", value: k.avg_dom != null ? k.avg_dom + "d" : "N/A", sub: "created → won", icon: "fa-clock-o", color: "#BD85BA" },
            { label: "Activities / Lead", value: k.activities_per_lead != null ? k.activities_per_lead : "N/A", sub: "calls, visits, follow-ups", icon: "fa-tasks", color: "#4DA3FF" },
            { label: "Revenue Closed", value: this.formatAbbrev(hasP ? pk.sales_value : k.revenue_converted), sub: hasP ? `AED · sold contracts · ${who}, all-time` : "AED · confirmed orders", icon: "fa-check-circle", color: "#1EC198", kind: hasP ? "kpi_contract_value" : "kpi_revenue" },
            { label: "Collection Rate", value: pct(pk.collection_pct != null ? Math.round(pk.collection_pct * 10) / 10 : null), sub: `collected ÷ sales value · ${who}`, icon: "fa-credit-card", color: "#C7A23A" },
            { label: "Balance Due", value: hasP ? this.formatAbbrev(pk.balance_due) : "N/A", sub: `AED · left to collect · ${who}`, icon: "fa-hourglass-half", color: "#4DA3FF" },
        ];
    }

    /** Salesperson ranking table: top 10 by deals won, ties broken by volume. */
    get salespersonRanking() {
        return [...(this.state.salesperson || [])]
            .sort((a, b) => (b.won || 0) - (a.won || 0) || (b.leads || 0) - (a.leads || 0))
            .slice(0, 10)
            .map((p, i) => ({ ...p, rank: i + 1, rate: p.leads ? (100 * p.won) / p.leads : 0 }));
    }

    /** Playbook qualification tiles (only shown when sgc_sales_playbook is installed). */
    get qualTiles() {
        const q = this.state.qualification;
        const pct = (v) => (v === null || v === undefined ? "N/A" : v + "%");
        const num = (v) => (v === null || v === undefined ? "N/A" : this.formatNumber(v));
        return [
            { label: "Gate Pass Rate", value: pct(q.gate_pass_rate), sub: `n=${this.formatNumber(q.gate_pass_rate_n)}`, kind: "qual_gate_pass_rate" },
            { label: "Stalled 3+ Weeks", value: num(q.stalled_deals_count), kind: "qual_stalled" },
            { label: "Objection → Meeting", value: pct(q.objection_conversion_rate), sub: `n=${this.formatNumber(q.objection_conversion_rate_n)}`, kind: "qual_objection_conversion" },
            { label: "Stale, Pending Cleanup", value: num(q.stale_lead_count), kind: "qual_stale" },
        ];
    }

    get detailCards() {
        const l = this.state.salespersonDetail.leads;
        const a = this.state.salespersonDetail.activities;
        const s = this.state.salespersonDetail.sales || {};
        const n = (v) => this.formatNumber(v);
        return [
            { label: "Total Leads", value: n(l.total) }, { label: "Won", value: n(l.won) },
            { label: "Lost", value: n(l.lost) }, { label: "Avg Days to Close", value: l.avg_days_to_close + "d" },
            { label: "Last 7 Days", value: n(l.last_7d) }, { label: "Last 30 Days", value: n(l.last_30d) },
            { label: "Contracts", value: n(s.contracts || 0) },
            { label: "Confirmed Sales", value: n(s.confirmed || 0) },
            { label: "Sales Value (AED)", value: this.formatAbbrev(s.value || 0) },
            { label: "Activities Done", value: n(a.done) }, { label: "Overdue", value: n(a.overdue) },
        ];
    }

    async onFilterChange(ev) {
        // The selector is admin-only; keep the client honest as well.
        if (!this.state.isAdmin) return;
        const val = ev.target.value;
        const userId = val ? parseInt(val) : null;
        await this.loadDashboard(userId, this.state.selectedDateRange);
    }

    async onDateRangeChange(ev) {
        const val = ev.target.value;
        this.state.selectedDateRange = val;
        // Reset custom date inputs if not custom
        if (val !== 'custom') {
            // Clear custom inputs
            try {
                document.getElementById('date_range_from').value = '';
                document.getElementById('date_range_to').value = '';
            } catch(e) {}
        }
        await this.loadDashboard(this.state.selectedUserId, val);
    }

    async onCustomDateRangeChange(type) {
        const input = document.getElementById(`date_range_${type}`);
        if (input && input.value) {
            // Update the state but don't reload yet
            if (type === 'from') {
                this.state.customDateFrom = input.value;
            } else {
                this.state.customDateTo = input.value;
            }
            // If both are set, apply the range
            if (this.state.customDateFrom && this.state.customDateTo) {
                const customRange = `${this.state.customDateFrom},${this.state.customDateTo}`;
                this.state.selectedDateRange = customRange;
                await this.loadDashboard(this.state.selectedUserId, customRange);
            }
        }
    }

    async onCustomDateRangeApply() {
        if (this.state.customDateFrom && this.state.customDateTo) {
            const customRange = `${this.state.customDateFrom},${this.state.customDateTo}`;
            this.state.selectedDateRange = customRange;
            await this.loadDashboard(this.state.selectedUserId, customRange);
        }
    }

    async selectSalesperson(ev) {
        const userId = parseInt(ev.currentTarget.dataset.userId);
        if (!userId) return;
        // A salesperson's table only ever contains their own row; this guard
        // keeps a manually-crafted click from requesting another rep's card.
        if (!this.state.isAdmin && userId !== this.state.currentUserId) return;
        this.state.selectedSalesperson = userId;
        this.state.detailLoading = true;
        this.state.salespersonDetail = null;
        try {
            const detail = await this.orm.call("crm.dashboard", "get_salesperson_detail", [userId]);
            this.state.salespersonDetail = detail;
        } catch (e) {
            this.notification.add("Failed to load salesperson detail", { type: "danger" });
        } finally {
            this.state.detailLoading = false;
        }
    }

    closeDetail() {
        this.state.selectedSalesperson = null;
        this.state.salespersonDetail = null;
    }

    /**
     * Open the crm.lead (or sale.order / sgc.lead.objection) records behind
     * a KPI card, qualification tile, or chart segment. `kind`/`params`
     * are forwarded to crm.dashboard.open_records, which builds the exact
     * domain the displayed number came from — see the comment on that
     * method for why the domains live server-side rather than being
     * rebuilt here from state.
     */
    async openRecords(kind, params) {
        try {
            const action = await this.orm.call(
                "crm.dashboard", "open_records", [kind, params || {}, this.state.selectedUserId, this.state.selectedDateRange]
            );
            await this.action.doAction(action);
        } catch (e) {
            this.notification.add(
                e?.data?.message || "Couldn't open the records behind this number",
                { type: "danger" }
            );
        }
    }

    /** Space/Enter on a keyboard-focused clickable card/tile triggers the same click. */
    onClickableKeydown(ev, kind, params) {
        if (ev.key === "Enter" || ev.key === " ") {
            ev.preventDefault();
            this.openRecords(kind, params);
        }
    }

    destroyCharts() {
        Object.values(this.charts).forEach(c => c?.destroy());
        this.charts = {};
        this._chartCanvas = {};
    }

    /**
     * Create a chart, or update the live one in place.
     *
     * The wallboard refreshes itself every minute. Destroying the chart and
     * building a new one empties the canvas for a second and re-animates
     * every bar from zero, which reads as a flicker. Updating the live
     * instance keeps the picture on screen and only the numbers move.
     */
    _applyChart(key, canvas, config, meta) {
        const existing = this.charts[key];
        if (existing && this._chartCanvas[key] === canvas) {
            existing.data = config.data;
            existing.update("none");
            if (meta) {
                existing.$meta = meta;
            }
            return existing;
        }
        if (existing) {
            existing.destroy();
            delete this.charts[key];
        }
        this._chartCanvas[key] = canvas;
        this.charts[key] = new Chart(canvas, config);
        if (meta) {
            this.charts[key].$meta = meta;
        }
        return this.charts[key];
    }

    /** Chart.js v4 onHover: swap the cursor to a pointer over a clickable segment. */
    _chartCursorHover(evt, elements) {
        if (evt.native?.target) {
            evt.native.target.style.cursor = elements.length ? "pointer" : "default";
        }
    }

    renderCharts() {
        // Isolated: one failing chart must not blank the others.
        for (const fn of [
            this.renderProjectCharts, this.renderMovementLineChart, this.renderWonLostChart, this.renderFunnelChart,
            this.renderAgingChart, this.renderSourceChart, this.renderSourceConversionChart, this.renderMarketChart, this.renderMarketMoveChart,
        ]) {
            try {
                fn.call(this);
            } catch (e) {
                console.error("[crm_dashboard] chart failed:", fn.name, e);
            }
        }
    }

    // Developer view: inventory and sales/collections per project.
    renderProjectCharts() {
        const rows = this.state.property.projects;
        if (!rows.length) return;
        const labels = rows.map(r => r.name);
        const stacked = { x: { stacked: true, grid: { display: false } }, y: { stacked: true, beginAtZero: true } };
        const make = (key, ref, datasets, scales, fmt) => {
            const canvas = this.chartRefs[ref]?.el;
            if (!canvas) return;
            this._applyChart(key, canvas, {
                type: "bar",
                data: { labels, datasets },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    scales,
                    plugins: {
                        legend: { labels: { usePointStyle: true, padding: 14 } },
                        tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${fmt(c.raw)}` } },
                    },
                },
            });
        };
        make("project", "projectChart", [
            { label: "Sold", data: rows.map(r => r.sold), backgroundColor: "#1EC198", borderRadius: 4 },
            { label: "Available", data: rows.map(r => r.available), backgroundColor: "#4DA3FF", borderRadius: 4 },
        ], stacked, (v) => this.formatNumber(v) + " units");
        make("projectSales", "projectSalesChart", [
            { label: "Sales value", data: rows.map(r => r.sales_value), backgroundColor: "#C7A23A", borderRadius: 4 },
            { label: "Collected", data: rows.map(r => r.collected), backgroundColor: "#1EC198", borderRadius: 4 },
        ], {
            x: { grid: { display: false } },
            y: { beginAtZero: true, ticks: { callback: (v) => this.formatAbbrev(v) } },
        }, (v) => "AED " + this.formatAbbrev(v));
    }

    // Monthly leads movement: intake vs closure. Two flows of leads in the
    // same unit, so one axis is honest and the gap between the lines is the
    // number that matters - leads created that have not converted yet.
    renderMovementLineChart() {
        const canvas = this.chartRefs.movementLineChart?.el;
        if (!canvas || !this.state.monthly.length) return;
        const labels = this.state.monthly.map(m => this.monthLabel(m.month));
        this._applyChart("movementLine", canvas, {
            type: "line",
            data: {
                labels,
                datasets: [
                    { label: "Leads created", data: this.state.monthly.map(m => m.created),
                      borderColor: "#7D7EAF", backgroundColor: "rgba(125,126,175,0.15)",
                      borderWidth: 2, pointRadius: 3, pointHoverRadius: 5, tension: 0.3, fill: true },
                    { label: "Deals won", data: this.state.monthly.map(m => m.won),
                      borderColor: "#1EC198", backgroundColor: "rgba(30,193,152,0.15)",
                      borderWidth: 2, pointRadius: 3, pointHoverRadius: 5, tension: 0.3, fill: true },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: "index", intersect: false },
                scales: {
                    y: { beginAtZero: true, grid: {}, ticks: { callback: v => v.toLocaleString() } },
                    x: { grid: { display: false } },
                },
                plugins: {
                    legend: { labels: { usePointStyle: true, padding: 14 } },
                    tooltip: { callbacks: { label: c => `${c.dataset.label}: ${Number(c.raw).toLocaleString()}` } },
                },
                onHover: (evt, elements) => this._chartCursorHover(evt, elements),
                onClick: (evt, elements) => {
                    if (!elements.length) return;
                    const idx = elements[0].index;
                    const month = this.state.monthly[idx];
                    const series = ["created", "won"][elements[0].datasetIndex];
                    if (series && month) this.openRecords("chart_monthly", { month: month.month, series });
                },
            },
        });
    }

    // Monthly won vs lost: the balance of closed deals. Same unit, same axis,
    // so the crossing point of the two lines is the month the team turned.
    renderWonLostChart() {
        const canvas = this.chartRefs.wonLostChart?.el;
        if (!canvas || !this.state.monthly.length) return;
        const labels = this.state.monthly.map(m => this.monthLabel(m.month));
        this._applyChart("wonLost", canvas, {
            type: "line",
            data: {
                labels,
                datasets: [
                    { label: "Won", data: this.state.monthly.map(m => m.won),
                      borderColor: "#1EC198", backgroundColor: "rgba(30,193,152,0.15)",
                      borderWidth: 2, pointRadius: 3, pointHoverRadius: 5, tension: 0.3, fill: true },
                    { label: "Lost", data: this.state.monthly.map(m => m.lost),
                      borderColor: "#FF5A5F", backgroundColor: "rgba(255,90,95,0.12)",
                      borderWidth: 2, pointRadius: 3, pointHoverRadius: 5, tension: 0.3, fill: true },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: "index", intersect: false },
                scales: {
                    y: { beginAtZero: true, grid: {}, ticks: { callback: v => v.toLocaleString() } },
                    x: { grid: { display: false } },
                },
                plugins: {
                    legend: { labels: { usePointStyle: true, padding: 14 } },
                    tooltip: { callbacks: { label: c => `${c.dataset.label}: ${Number(c.raw).toLocaleString()}` } },
                },
                onHover: (evt, elements) => this._chartCursorHover(evt, elements),
                onClick: (evt, elements) => {
                    if (!elements.length) return;
                    const idx = elements[0].index;
                    const month = this.state.monthly[idx];
                    const series = ["won", "lost"][elements[0].datasetIndex];
                    if (series && month) this.openRecords("chart_monthly", { month: month.month, series });
                },
            },
        });
    }

    // Markets — share of sales value against share of leads (both %), top 8.
    renderMarketChart() {
        const canvas = this.chartRefs.marketChart?.el;
        const rows = (this.state.market.rows || []).slice(0, 8);
        if (!canvas || !rows.length) return;
        this._applyChart("market", canvas, {
            type: "bar",
            data: {
                labels: rows.map((r) => r.name),
                datasets: [
                    { label: "Share of sales value %", data: rows.map((r) => r.value_share), backgroundColor: "#1EC198", borderRadius: 4 },
                    { label: "Share of leads %", data: rows.map((r) => r.lead_share), backgroundColor: "#7D7EAF", borderRadius: 4 },
                ],
            },
            options: {
                indexAxis: "y",
                responsive: true,
                maintainAspectRatio: false,
                scales: { x: { beginAtZero: true, ticks: { callback: (v) => v + "%" } }, y: { grid: { display: false } } },
                plugins: {
                    tooltip: { callbacks: {
                        label: (c) => `${c.dataset.label.replace(" %", "")}: ${c.raw}%`,
                        afterBody: (items) => {
                            const r = rows[items[0].dataIndex];
                            const sig = { invest: "Invest more", review: "Review spend", hold: "Hold" }[r.signal];
                            return [`${r.leads} leads · ${r.buyers} buyers · ${this.formatAbbrev(r.value)} AED`,
                                    `Lead → sale: ${r.conv_pct === null ? "—" : r.conv_pct + "%"}`, `Signal: ${sig}`];
                        },
                    } },
                },
                onHover: (evt, elements) => this._chartCursorHover(evt, elements),
                onClick: (evt, elements) => {
                    if (!elements.length) return;
                    const r = (this.state.market.rows || [])[elements[0].index];
                    if (r) this.openRecords(elements[0].datasetIndex ? "market_leads" : "market_contracts", { code: r.code });
                },
            },
        });
    }

    // Markets — leads created per month for the 5 busiest markets. Click a
    // point to open that market's leads of that month.
    renderMarketMoveChart() {
        const canvas = this.chartRefs.marketMoveChart?.el;
        const mv = this.state.market.movement || { months: [], series: [] };
        if (!canvas || !mv.series.length) return;
        const colors = ["#38BDF8", "#1EC198", "#F4B740", "#BD85BA", "#FF5A5F"];
        this._applyChart("marketMove", canvas, {
            type: "line",
            data: {
                labels: mv.months.map((m) => this.monthLabel(m)),
                datasets: mv.series.map((s, i) => ({
                    label: s.name, data: s.data, borderColor: colors[i], backgroundColor: colors[i],
                    borderWidth: 2, pointRadius: 3, pointHoverRadius: 5, tension: 0.3, fill: false,
                })),
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: "nearest", intersect: false },
                scales: {
                    y: { beginAtZero: true, ticks: { precision: 0 } },
                    x: { grid: { display: false } },
                },
                plugins: {
                    legend: { labels: { usePointStyle: true, padding: 14 } },
                    tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${c.raw} leads` } },
                },
                onHover: (evt, elements) => this._chartCursorHover(evt, elements),
                onClick: (evt, elements) => {
                    if (!elements.length) return;
                    const s = mv.series[elements[0].datasetIndex];
                    const month = mv.months[elements[0].index];
                    if (s && month && s.data[elements[0].index]) this.openRecords("market_leads", { code: s.code, month });
                },
            },
        });
    }

    // Pipeline Aging — bar chart of how many active leads sit in each
    // age bucket. Surfaces "rotting pipeline" before stage breakdowns.
    renderAgingChart() {
        const canvas = this.chartRefs.agingChart?.el;
        if (!canvas || !this.state.pipeline_aging.length) return;
        const labels = this.state.pipeline_aging.map(b => b.bucket);
        const counts = this.state.pipeline_aging.map(b => b.count);
        const colors = counts.map((v, i) => {
            // Red for stale (>60d), amber for warm (8-30d), green for fresh
            if (i >= 3) return "#FF5A5F";
            if (i === 2) return "#FFA48E";
            if (i === 1) return "#FFCA71";
            return "#1EC198";
        });
        this._applyChart("aging", canvas, {
            type: "bar",
            data: {
                labels,
                datasets: [{
                    label: "Active Leads",
                    data: counts,
                    backgroundColor: colors,
                    borderRadius: 6,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                scales: {
                    y: { beginAtZero: true, grid: {}, ticks: { callback: v => v.toLocaleString() } },
                    x: { grid: { display: false } },
                },
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: (ctx) => {
                                const v = ctx.raw;
                                // Read the live dataset so the share stays
                                // correct after an in-place refresh.
                                const live = ctx.chart.data.datasets[0].data;
                                const total = live.reduce((a, b) => a + b, 0) || 1;
                                const pct = ((v / total) * 100).toFixed(1);
                                return `${v.toLocaleString()} leads (${pct}% of open pipeline)`;
                            },
                        },
                    },
                },
                onHover: (evt, elements) => this._chartCursorHover(evt, elements),
                onClick: (evt, elements) => {
                    if (!elements.length) return;
                    const bucket = CrmDashboard.AGING_BUCKET_KEYS[elements[0].index];
                    if (bucket) this.openRecords("chart_aging", { bucket });
                },
            },
        });
    }

    // Pipeline by Source — donut. Empty data → empty state, no chart.
    renderSourceChart() {
        const canvas = this.chartRefs.sourceChart?.el;
        if (!canvas || !this.state.pipeline_by_source.length) return;
        const labels = this.state.pipeline_by_source.map(s => s.name);
        const counts = this.state.pipeline_by_source.map(s => s.count);
        this._applyChart("source", canvas, {
            type: "doughnut",
            data: {
                labels,
                datasets: [{
                    data: counts,
                    backgroundColor: ["#7D7EAF","#BD85BA","#F78EAD","#FFA48E","#FFCA71","#CEA716","#1EC198","#0dcaf0","#a0a0a0","#6C63FF"],
                    borderWidth: 0,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: "55%",
                plugins: { legend: { position: "right", labels: { padding: 10, usePointStyle: true } } },
                onHover: (evt, elements) => this._chartCursorHover(evt, elements),
                onClick: (evt, elements) => {
                    if (!elements.length) return;
                    const source = this.state.pipeline_by_source[elements[0].index];
                    if (source) this.openRecords("chart_source", { source_name: source.name });
                },
            },
        });
    }

    renderSourceConversionChart() {
        const canvas = this.chartRefs.sourceConversionChart?.el;
        const data = this.state.kpi?.source_conversion;
        if (!canvas || !data || !data.length) return;
        const labels = data.map(d => d.source);
        const rates = data.map(d => d.rate);
        const totals = data.map(d => d.total);
        const colors = rates.map((r, i) => {
            // Green for high conversion, amber for medium, red for low
            if (r >= 20) return "#1EC198";
            if (r >= 10) return "#FFCA71";
            return "#FF5A5F";
        });
        this._applyChart("sourceConversion", canvas, {
            type: "bar",
            data: {
                labels,
                datasets: [{
                    label: "Conversion %",
                    data: rates,
                    backgroundColor: colors,
                    borderRadius: 4,
                    barThickness: 24,
                }],
            },
            options: {
                indexAxis: "y",
                responsive: true,
                maintainAspectRatio: false,
                scales: {
                    x: { beginAtZero: true, max: 100, grid: {}, ticks: { callback: v => v + "%" } },
                    y: { grid: { display: false } },
                },
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: (ctx) => {
                                const i = ctx.dataIndex;
                                // Live values, so a refresh cannot leave a
                                // stale percentage or lead count behind.
                                const liveRates = ctx.chart.data.datasets[0].data;
                                const liveTotals = (ctx.chart.$meta || {}).totals || [];
                                const source = (ctx.chart.$meta || {}).rows || [];
                                return `${liveRates[i]}% conversion (${liveTotals[i] || 0} leads, ${(source[i] || {}).won || 0} won)`;
                            },
                        },
                    },
                },
                onHover: (evt, elements) => this._chartCursorHover(evt, elements),
                onClick: (evt, elements) => {
                    if (!elements.length) return;
                    const source = this.state.kpi?.source_conversion?.[elements[0].index];
                    if (source) this.openRecords("chart_source", { source_name: source.source });
                },
            },
        }, { totals, rows: data });
    }

    renderFunnelChart() {
        const canvas = this.chartRefs.funnelChart?.el;
        if (!canvas || !this.state.funnel.length) return;
        const labels = this.state.funnel.map(s => s.name);
        const data = this.state.funnel.map(s => s.count);
        const maxVal = Math.max(...data, 1);
        const colors = data.map((v) => {
            const ratio = v / maxVal;
            if (ratio > 0.5) return "#7D7EAF";
            if (ratio > 0.2) return "#BD85BA";
            if (ratio > 0.05) return "#F78EAD";
            return "#FFA48E";
        });
        this._applyChart("funnel", canvas, {
            type: "bar",
            data: {
                labels,
                datasets: [{ data, backgroundColor: colors, borderRadius: 4, barThickness: 28 }],
            },
            options: {
                indexAxis: "y",
                responsive: true,
                maintainAspectRatio: false,
                scales: {
                    x: { beginAtZero: true, grid: {}, ticks: { callback: v => v.toLocaleString() } },
                    y: { grid: { display: false } },
                },
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: (ctx) => {
                                const v = ctx.raw;
                                // Live dataset: the share must follow the
                                // refreshed numbers, not the first render.
                                const live = ctx.chart.data.datasets[0].data;
                                const first = live[0] || 0;
                                const pct = first > 0 ? ((v / first) * 100).toFixed(1) : 0;
                                return `${v.toLocaleString()} leads (${pct}% of total)`;
                            },
                        },
                    },
                },
                onHover: (evt, elements) => this._chartCursorHover(evt, elements),
                onClick: (evt, elements) => {
                    if (!elements.length) return;
                    const stage = this.state.funnel[elements[0].index];
                    if (stage) this.openRecords("chart_funnel", { stage_name: stage.name });
                },
            },
        });
    }

    formatCurrency(val) {
        return new Intl.NumberFormat("en-US", { style: "currency", currency: "AED", maximumFractionDigits: 0 }).format(val || 0);
    }

    formatNumber(val) {
        return new Intl.NumberFormat("en-US").format(val || 0);
    }

    formatAbbrev(val) {
        // 1.2K / 49K / 15M / 1.2B. Drops the trailing .0 only when redundant.
        const n = Number(val) || 0;
        const abs = Math.abs(n);
        if (abs >= 1e9) return (n / 1e9).toFixed(abs >= 1e10 ? 0 : 1).replace(/\.0$/, "") + "B";
        if (abs >= 1e6) return (n / 1e6).toFixed(abs >= 1e7 ? 0 : 1).replace(/\.0$/, "") + "M";
        if (abs >= 1e3) return (n / 1e3).toFixed(abs >= 1e4 ? 0 : 1).replace(/\.0$/, "") + "K";
        return String(Math.round(n));
    }

    /** "2026-08" -> "Aug 26" so the month axis is readable on a wallboard. */
    monthLabel(key) {
        const [y, m] = (key || "").split("-");
        const d = new Date(`${y}-${m}-01`);
        return isNaN(d.getTime()) ? key : d.toLocaleDateString("en-GB", { month: "short", year: "2-digit" });
    }

    daysColor(days) {
        if (days === null || days === undefined) return "#a0a0a0";
        if (days <= 3) return "#1EC198";
        if (days <= 7) return "#FFCA71";
        if (days <= 14) return "#FFA48E";
        return "#E74C3C";
    }

    daysLabel(days) {
        if (days === null || days === undefined) return "No activity";
        return days + "d";
    }
}

export class CrmDashboardScreen extends CrmDashboard {
    static autoTv = true;
}

registry.category("actions").add("crm_dashboard", CrmDashboard);
registry.category("actions").add("crm_dashboard_screen", CrmDashboardScreen);
