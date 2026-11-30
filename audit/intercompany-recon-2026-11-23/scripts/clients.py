"""Two Odoo clients for the intercompany reconciliation.

pgre.odoo.com  : Odoo 18 (source / production)
parkgroup.sgctech.ai : Odoo 19 (target / new stack)

Credentials are read from the project .env (pgre) and the local MCP
configuration (sgc). Nothing is printed or written to the deliverables.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ODOO_MCP = Path(r"C:\Parkgroup Data\odoo_mcp")
sys.path.insert(0, str(ODOO_MCP))

from pgre_client import OdooClient  # noqa: E402


def _load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def pgre() -> OdooClient:
    _load_env(ODOO_MCP / ".env")
    return OdooClient(timeout=180)


def sgc() -> OdooClient:
    cfg = json.loads(
        Path(r"C:\Users\USER\.config\gencode\opencode.json").read_text(encoding="utf-8")
    )["mcp"]["odoo"]["environment"]
    return OdooClient(
        url=cfg["ODOO_URL"],
        db=cfg["ODOO_DB"],
        login=cfg["ODOO_USER"],
        key=cfg["ODOO_API_KEY"],
        timeout=180,
        transport="jsonrpc",
    )
