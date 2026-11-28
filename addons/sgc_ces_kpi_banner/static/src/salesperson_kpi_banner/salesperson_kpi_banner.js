/** @odoo-module **/

import { Component, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { browser } from "@web/core/browser/browser";

const REFRESH_MS = 5 * 60 * 1000;
const COLLAPSED_KEY = "sgc_salesperson_kpi_banner_collapsed";

/** Floating KPI banner. Every number comes from the server. */
export class SalespersonKpiBanner extends Component {
    static template = "sgc_ces_kpi_banner.SalespersonKpiBanner";
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.state = useState({
            data: null,
            collapsed: browser.localStorage.getItem(COLLAPSED_KEY) !== "0",
        });
        onWillStart(() => this.load());
        const timer = setInterval(() => this.load(), REFRESH_MS);
        onWillUnmount(() => clearInterval(timer));
    }

    async load() {
        try {
            const data = await this.orm.silent.call("sgc.salesperson.scorecard", "get_my_banner", []);
            this.state.data = data && data.kpis ? data : null;
        } catch {
            this.state.data = null;
        }
    }

    toggle() {
        this.state.collapsed = !this.state.collapsed;
        browser.localStorage.setItem(COLLAPSED_KEY, this.state.collapsed ? "1" : "0");
        if (!this.state.collapsed) {
            this.load();
        }
    }
}

registry.category("main_components").add("sgc_ces_kpi_banner.Banner", {
    Component: SalespersonKpiBanner,
});
