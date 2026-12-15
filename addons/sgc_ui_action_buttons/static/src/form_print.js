import { useSubEnv } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { append, createElement } from "@web/core/utils/xml";
import { ActionMenus } from "@web/search/action_menus/action_menus";
import { FormCompiler } from "@web/views/form/form_compiler";
import { FormController } from "@web/views/form/form_controller";
import { KanbanController } from "@web/views/kanban/kanban_controller";
import { ListController } from "@web/views/list/list_controller";
import { _t } from "@web/core/l10n/translation";

/**
 * The list view's Print dropdown, in the form header. Lists the reports bound
 * to the model (same items and same action as the list view), plus the form's
 * own print buttons (e.g. "Print Invoice"), which are moved into it.
 */
export class SgcPrintMenus extends ActionMenus {
    static template = "sgc_ui_action_buttons.PrintMenus";
    static props = ["*"];

    printPage() {
        // let the dropdown close before the browser's print dialog opens
        setTimeout(() => window.print(), 100);
    }
}

patch(FormController.prototype, {
    setup() {
        super.setup(...arguments);
        useSubEnv({
            // the class travels in env: form renderer subclasses (e.g. invoices)
            // copy their components list early, so registering it there fails
            sgcPrintMenuClass: SgcPrintMenus,
            // header present => Print lives in the header, not in the gear menu
            sgcHeaderPrint: !!this.props.archInfo?.xmlDoc?.querySelector(":scope > header"),
            sgcPrintMenuProps: () => ({
                ...this.cogMenuProps,
                items: { action: [], print: this.props.info.actionMenus?.print || [] },
                // every form gets Print, even with no report; not in pop-ups
                sgcPage: !this.env.inDialog,
            }),
        });
    },
});

// List and kanban: with rows ticked, Odoo's own Print button shows the
// reports. With nothing ticked, this Print button stands in its place.
// a function, not a shared object: patch() wires `super` through the object
// it is given, so one object patched into two classes mixes up their setup
const listPrint = () => ({
    setup() {
        super.setup(...arguments);
        useSubEnv({ sgcPrintMenuClass: SgcPrintMenus });
    },
    get sgcListPrintProps() {
        return {
            ...this.actionMenuProps,
            items: { action: [], print: [] },
            sgcPage: true,
            sgcHint: this.props.info.actionMenus?.print?.length
                ? _t("Tick rows to print their reports")
                : "",
        };
    },
});
patch(ListController.prototype, listPrint());
patch(KanbanController.prototype, listPrint());

// A header button counts as a print button when its label starts with "Print",
// or its method name mentions print (but not send: "Send & Print" stays).
function isPrintButton(node) {
    if (node.tagName !== "ViewButton") {
        return false;
    }
    const label = (node.getAttribute("string") || "").replace(/^["'`]|["'`]$/g, "");
    let name = "";
    try {
        name = JSON.parse(node.getAttribute("clickParams") || "{}").name || "";
    } catch {
        // keep name empty
    }
    return /^print\b/i.test(label) || (/print/i.test(name) && !/send/i.test(name));
}

patch(FormCompiler.prototype, {
    compileHeader(el, params) {
        const statusBar = super.compileHeader(el, params);
        const buttonsNode = [...statusBar.children].find((c) => c.tagName === "StatusBarButtons");
        if (!buttonsNode) {
            return statusBar;
        }
        const printMenu = createElement("t", {
            "t-component": "__comp__.env.sgcPrintMenuClass",
            "t-props": "__comp__.env.sgcPrintMenuProps()",
        });
        const extra = createElement("t", { "t-set-slot": "extra" });
        for (const slot of [...buttonsNode.children]) {
            const button = slot.firstElementChild;
            if (button && isPrintButton(button)) {
                slot.remove();
                append(extra, button);
            }
        }
        if (extra.children.length) {
            append(printMenu, extra);
        }
        const printSlot = createElement("t", {
            "t-set-slot": "button_sgc_print",
            isVisible: "!!__comp__.env.sgcPrintMenuProps",
        });
        const guard = createElement("t", { "t-if": "__comp__.env.sgcPrintMenuProps" });
        append(guard, printMenu);
        append(printSlot, guard);
        append(buttonsNode, printSlot);
        return statusBar;
    },
});
