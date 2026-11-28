import { Component, onWillStart, useState } from "@odoo/owl";
import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

export class TenantStatus extends Component {
    static template = "sgc_tenant_state.TenantStatus";
    static props = {};

    setup() {
        this.notification = useService("notification");
        this.info = useState({ data: null });
        onWillStart(async () => {
            try {
                this.info.data = await rpc("/sgc_tenant/state");
            } catch {
                this.info.data = null;
            }
            const data = this.info.data;
            if (data && data.sticky) {
                this.notification.add(data.message, { type: "danger", sticky: true, title: data.label });
            }
        });
    }
}

registry.category("systray").add("sgc_tenant_state.TenantStatus", { Component: TenantStatus }, { sequence: 1 });
