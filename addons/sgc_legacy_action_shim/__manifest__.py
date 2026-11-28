# -*- coding: utf-8 -*-
# SGC TECH AI - Legacy Client Action Shim
{
    "name": "SGC Legacy Client Action Shim",
    "version": "19.0.1.0.0",
    "category": "Technical",
    "summary": "Registers client-action tags orphaned by removed modules (e.g. sgc_dfr.report_client_action) so stale URLs redirect instead of raising KeyNotFoundError",
    "description": """
SGC Legacy Client Action Shim
=============================

When a module that registered a JS client action is uninstalled, any
bookmarked / previously visited URL that still points to that action tag
(e.g. ``/web#action=sgc_dfr.report_client_action``) causes the web client
to raise::

    KeyNotFoundError: Cannot find key "..." in the "actions" registry

This technical module registers a lightweight redirect component for each
known legacy tag. Opening a stale link now lands on the Main Menu (and the
stale hash entry is cleared) instead of crashing the web client.

To add another legacy tag, append it to ``LEGACY_TAGS`` in
``static/src/js/legacy_action_shim.js``.
""",
    "author": "SGC TECH AI",
    "website": "https://sgctech.ai",
    "license": "OPL-1",
    "depends": [
        "base",
        "web",
    ],
    "assets": {
        "web.assets_backend": [
            "sgc_legacy_action_shim/static/src/js/legacy_action_shim.js",
            "sgc_legacy_action_shim/static/src/xml/legacy_action_shim.xml",
        ],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}
