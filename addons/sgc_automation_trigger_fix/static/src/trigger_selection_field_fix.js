// Fix for Odoo 19 base_automation TriggerSelectionField race condition.
// Upstream (19.0) caches `lastRelatedModelId` before the async searchRead
// resolves; an observer call that lands in between skips the fetch and hands
// `undefined` to computeDerivedOptions -> "reading 'filter'" OwlError.
// Here every call awaits the same in-flight promise for the current model.

import { useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useRecordObserver } from "@web/model/relational_model/utils";
import { selectionField, SelectionField } from "@web/views/fields/selection/selection_field";
import { useService } from "@web/core/utils/hooks";
import { TRIGGER_FILTERS } from "@base_automation/utils";
// Load the original registration first, so our { force: true } override always wins.
import "@base_automation/base_automation_trigger_selection_field";

const OPT_GROUPS = [
    {
        group: { sequence: 10, key: "values", label: _t("Values Updated") },
        triggers: ["on_stage_set", "on_user_set", "on_tag_set", "on_state_set", "on_priority_set", "on_archive", "on_unarchive"],
    },
    { group: { sequence: 20, key: "mail", label: _t("Email Events") }, triggers: ["on_message_sent", "on_message_received"] },
    { group: { sequence: 30, key: "timing", label: _t("Timing Conditions") }, triggers: ["on_time", "on_time_created", "on_time_updated"] },
    { group: { sequence: 40, key: "custom", label: _t("Custom") }, triggers: ["on_create", "on_create_or_write", "on_unlink", "on_change"] },
    { group: { sequence: 50, key: "external", label: _t("External") }, triggers: ["on_webhook"] },
    { group: { sequence: 60, key: "deprecated", label: _t("Deprecated (do not use)") }, triggers: ["on_write"] },
];
// Triggers added by other modules are not in Odoo's list; show them instead of crashing.
const OTHER_GROUP = { group: { sequence: 55, key: "other", label: _t("Other") }, triggers: [] };

function computeDerivedOptions(options, fields, currentSelection, { excludeGroups = [] } = {}) {
    const derivedOptions = [];
    for (const [value, label] of options || []) {
        const { group, triggers } = OPT_GROUPS.find((g) => g.triggers.includes(value)) || OTHER_GROUP;
        if ((group.key === "deprecated" && !triggers.includes(currentSelection)) || excludeGroups.includes(group.key)) {
            continue;
        }
        const filterFn = TRIGGER_FILTERS[value];
        if (filterFn && (fields || []).filter(filterFn).length === 0) {
            continue;
        }
        derivedOptions.push({ group, value, label });
    }
    return derivedOptions;
}

export class TriggerSelectionFieldFixed extends SelectionField {
    static template = "base_automation.TriggerSelectionField";
    setup() {
        super.setup();
        this.groupedOptions = useState([]);
        const orm = useService("orm");
        let lastRelatedModelId;
        let fieldsPromise = Promise.resolve([]);

        useRecordObserver(async (record) => {
            const { data, fields } = record;
            const modelId = data.model_id?.id;
            if (lastRelatedModelId !== modelId) {
                lastRelatedModelId = modelId;
                fieldsPromise = modelId
                    ? orm.searchRead("ir.model.fields", [["model_id", "=", modelId]], ["field_description", "name", "ttype", "relation"])
                    : Promise.resolve([]);
            }
            const relatedModelFields = (await fieldsPromise) || [];
            if (lastRelatedModelId !== modelId) {
                return; // the model changed while loading; a newer call will render
            }

            const derivedOptions = computeDerivedOptions(
                fields[this.props.name].selection,
                relatedModelFields,
                data[this.props.name],
                { excludeGroups: data.model_is_mail_thread ? [] : ["mail"] }
            );

            this.groupedOptions.length = 0;
            for (const option of derivedOptions) {
                const group = this.groupedOptions.find((g) => g.key === option.group.key) ?? { ...option.group, choices: [] };
                delete option.group;
                group.choices.push(option);
                if (!this.groupedOptions.includes(group)) {
                    this.groupedOptions.push(group);
                }
            }
            this.groupedOptions.sort((a, b) => a.sequence - b.sequence);
        });
    }

    get groups() {
        return this.groupedOptions.map(({ label, choices }) => ({ label, choices }));
    }
}

registry.category("fields").add(
    "base_automation_trigger_selection",
    {
        ...selectionField,
        component: TriggerSelectionFieldFixed,
        fieldDependencies: [{ name: "model_is_mail_thread", type: "boolean" }],
    },
    { force: true }
);
