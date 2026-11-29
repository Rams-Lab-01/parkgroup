/** @odoo-module **/
// Heritage allows amount-cell drill down only for the report codes in its frozen
// DRILLDOWN_LINE_RULES map, so this report's rows have to be added here.
import { patch } from "@web/core/utils/patch";
import { EhDynamicReportViewer } from "@eh_account_dynamic_reports/components/dynamic_report/dynamic_report";

const INTERCOMPANY_DRILLABLE = /^(?:(?:aml|glaml|doc|exctype|pair|state|glside)-|exc-\d)/;

patch(EhDynamicReportViewer.prototype, {
    isDrillableLine(line) {
        if (this.reportCode === "intercompany_status") {
            return Boolean(line && typeof line.id === "string" && INTERCOMPANY_DRILLABLE.test(line.id));
        }
        return super.isDrillableLine(line);
    },
});
