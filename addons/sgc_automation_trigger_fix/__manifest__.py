{
    "name": "Automation Trigger Fix",
    "version": "19.0.1.0.0",
    "summary": "Fixes the intermittent 'Cannot read properties of undefined (reading filter)' error on Automation Rules",
    "description": """
Odoo 19 base_automation bug: the trigger selection field loads the model's
fields asynchronously, and a second record update that arrives before that
load finishes skips the load and passes `undefined` to computeDerivedOptions,
crashing the form (OwlError ... reading 'filter').

This module re-registers the field widget with the same behaviour, but every
update awaits the in-flight fields request instead of skipping it, ignores
results for a model that is no longer selected, and tolerates trigger values
that are not in Odoo's option groups. No Python, no data, no views.
Safe to uninstall once Odoo ships a fix upstream.
""",
    "author": "SGC Tech AI",
    "license": "LGPL-3",
    "category": "Hidden/Tools",
    "depends": ["base_automation"],
    "assets": {
        "web.assets_backend": [
            "sgc_automation_trigger_fix/static/src/trigger_selection_field_fix.js",
        ],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}
