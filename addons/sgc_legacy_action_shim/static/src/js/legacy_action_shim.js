/** @odoo-module **/

import { registry } from "@web/core/registry";
import { Component } from "@odoo/owl";

/**
 * Tags left behind by uninstalled modules. When a user opens a stale link
 * such as /web#action=sgc_dfr.report_client_action the web client looks the
 * tag up in the "actions" registry and raises KeyNotFoundError when absent.
 * Registering a redirect component keeps those links harmless.
 */
const LEGACY_TAGS = [
    "sgc_dfr.report_client_action",
];

export class LegacyActionRedirect extends Component {
    static template = "sgc_legacy_action_shim.LegacyActionRedirect";

    setup() {
        // Defer the redirect: this component is instantiated while the router
        // state is loading, so navigating synchronously would re-enter the
        // router. A microtask lets the current render settle first.
        Promise.resolve().then(() => this._redirectToMainMenu());
    }

    _redirectToMainMenu() {
        // Drop the dead action from the URL hash so a refresh cannot loop back.
        try {
            if (window.location.hash.includes("action=")) {
                history.replaceState(
                    null,
                    "",
                    window.location.pathname + window.location.search
                );
            }
        } catch (e) {
            console.warn("[sgc_legacy_action_shim] could not clean URL", e);
        }

        try {
            this.env.services.action.doAction("menu");
        } catch (e) {
            console.warn(
                "[sgc_legacy_action_shim] fallback to Main Menu failed, reloading",
                e
            );
            window.location.assign("/odoo");
        }
    }
}

const actionsRegistry = registry.category("actions");

for (const tag of LEGACY_TAGS) {
    let alreadyRegistered = true;
    try {
        actionsRegistry.get(tag);
    } catch (e) {
        alreadyRegistered = false;
    }
    if (!alreadyRegistered) {
        actionsRegistry.add(tag, LegacyActionRedirect);
        console.log(`[sgc_legacy_action_shim] shim registered for ${tag}`);
    }
}
