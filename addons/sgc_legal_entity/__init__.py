from . import models

# Project -> owning legal entity, as PGRE books it (2026-11-27 read-only probe: every PGRE
# customer invoice sits in the company that owns the unit - 2685 PRED, 2527 PBR, 500 PRES, 7 PINV).
PROJECT_OWNER = {
    'Park Beach Residence I': 'PARK REAL ESTATE DEVELOPMENT LLC OPC',
    'Park Beach Residence II': 'PBR REAL ESTATE DEVELOPMENT LLC OPC',
    'Park Golf Views': 'AIWA REAL ESTATE DEVELOPMENT LLC',
    'Park Residency': 'PARK RESIDENCY REAL ESTATE DEVELOPMENT LLC',
}


def post_init_hook(env):
    """Seed the owner by exact name; never overwrite a value Finance already set."""
    for project_name, company_name in PROJECT_OWNER.items():
        company = env['res.company'].search([('name', '=', company_name)], limit=1)
        projects = env['property.project'].search([('name', '=', project_name), ('legal_company_id', '=', False)])
        if company and projects:
            projects.legal_company_id = company
