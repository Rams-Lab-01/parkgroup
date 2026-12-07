"""PGRE Sync: field specs, company tags, and config helpers."""

# Company tags from import_moves.py
COMPANY_TAGS = {
    1: 'PHI',
    2: 'PGI',
    3: 'PRED',
    4: 'PBR',
    5: 'AIWA',
    6: 'PRES',
    7: 'PINV',
}

# Models we watch for sync. crm.lead before product.template: a lead in the SPA
# stage is what creates the local sale contract, and the unit applier reads
# those contracts to decide whether a unit is still available.
WATCHED = ['account.move', 'account.payment', 'crm.lead', 'product.template']

# Source fields to read for each model
MOVE_HEADER_FIELDS = [
    'name', 'move_type', 'state', 'date', 'invoice_date', 'invoice_date_due',
    'ref', 'partner_id', 'journal_id', 'currency_id', 'company_id',
    'invoice_line_ids', 'line_ids', 'write_date',
    # The legacy unit (a product.template); see resolve_unit.
    'property_id',
    # Set on the journal entry that a legacy account.payment generated; the
    # payment path already carries it, so the move path must skip it.
    'origin_payment_id',
    # Only used to recognise a local copy of the same installment (find_installment_twin).
    'amount_total',
]

MOVE_LINE_FIELDS = [
    'name', 'quantity', 'price_unit', 'account_id', 'tax_ids', 'product_id',
    'display_type', 'date', 'price_subtotal', 'price_total', 'currency_id', 'write_date',
    # Journal entries carry their value only in debit/credit; an invoice derives
    # it from quantity x price_unit, so these are applied selectively downstream.
    'debit', 'credit',
]

PAYMENT_FIELDS = [
    'name', 'payment_type', 'partner_type', 'partner_id', 'amount', 'currency_id',
    'date', 'journal_id', 'memo', 'company_id', 'state', 'write_date',
    'property_id',
    # who created it, for the voucher's Prepared by
    'create_uid', 'create_date',
    # The counterpart account (a specific payable such as 'Commission Payable');
    # without it Odoo falls back to the partner's default receivable/payable.
    'destination_account_id',
    # Its journal entry; the move path may already have mirrored it.
    'move_id',
    # NOTE: account.payment has no 'ref' field on Odoo 17+ (removed upstream).
    # Requesting it made every payment poll die with "Invalid field 'ref'".
]

#: CRM opportunities. pgre's sale pipeline lives in crm.lead: the unit is
#: property_id (product.template), the money is expected_revenue and the plan
#: is payment_plan_id (account.payment.term). An opportunity in the SPA stage
#: is a sale contract for the local side.
CRM_FIELDS = [
    'name', 'type', 'stage_id', 'partner_id', 'partner_name', 'contact_name',
    'email_from', 'phone', 'mobile', 'function', 'title', 'street', 'street2',
    'city', 'zip', 'country_id', 'state_id', 'website', 'expected_revenue',
    'probability', 'company_id', 'team_id', 'user_id', 'project_id',
    'property_id', 'payment_plan_id', 'date_deadline', 'date_last_stage_update',
    'create_date', 'write_date', 'active', 'won_status', 'lost_reason_id',
    'amount_total', 'date_payment', 'pg_spa_signed', 'pg_spa_generated',
    'pg_reservation_confirmed', 'pg_eoi_submitted',
]

#: A payment plan in pgre is an account.payment.term whose lines are the
#: installments (percent + days after the first payment date).
PAYMENT_TERM_FIELDS = ['name', 'note', 'line_ids', 'write_date']
PAYMENT_TERM_LINE_FIELDS = [
    'value', 'value_amount', 'nb_days', 'delay_type', 'days_next_month',
    'write_date',
]

#: pgre stage name -> local crm.stage name. The local pipeline uses 'Won' for
#: signed SPAs (222 of 223 local leads already sit there) and 'Proposition'
#: for every earlier stage, so mirroring does not invent a parallel pipeline.
CRM_STAGE_MAP = {
    'NEW': 'New',
    'QUALIFIED': 'Qualified',
    'PROPOSITION': 'Proposition',
    'EOI': 'Proposition',
    'SALESOFFER': 'Proposition',
    'RESERVATION': 'Proposition',
    'SPA': 'Won',
    'OQOOD': 'Won',
}

#: pgre stage name -> local sale.contract state, when a contract should exist.
CONTRACT_STAGE_MAP = {
    'SPA': 'spa_signed',
    'OQOOD': 'certificate_issued',
}

#: Journey order used to advance (never downgrade) a mirror contract.
CONTRACT_STATE_RANK = {
    'draft': 0,
    'eoi': 1,
    'booked': 2,
    'confirmed': 3,
    'spa_issued': 4,
    'spa_signed': 5,
    'certificate_issued': 6,
    'in_progress': 7,
    'handover': 8,
}
CONTRACT_CLOSED_STATES = ('cancelled', 'refunded')
CONTRACT_SIGNED_STATES = (
    'spa_signed', 'certificate_issued', 'in_progress', 'handover',
)

#: Models whose first poll must start from the beginning of the source history
#: rather than the financial 30-day cutoff. Without this the first CRM poll
#: would miss every opportunity whose write_date is already older than 30 days
#: (David Vobornik's SPA leads were 40 days old when the sync was added).
START_WRITE_DATES = {
    'crm.lead': '2020-01-01 00:00:00',
    'product.template': '2020-01-01 00:00:00',
}

# A legacy unit is a product.template that carries only its number and building,
# and unit numbers repeat across projects, so the building picks the project.
# Keys are norm_key(building_name); values are local property.project names.
UNIT_FIELDS = [
    'name', 'default_code', 'building_name', 'company_id', 'state',
    'sale_ok', 'net_price', 'price_before_discount', 'bedrooms',
    'property_area', 'floor', 'unit_type', 'project_worksite_id', 'write_date',
]
BUILDING_PROJECTS = {
    'PARKBEACHRESIDENCE': 'Park Beach Residence I',
    'PARKBEACHRESIDENCEII': 'Park Beach Residence II',
    'PARKRESIDENCY': 'Park Residency',
    'PARKGOLFVIEWRESIDENCE': 'Park Golf Views',
}
# Older legacy units have no building: the owning legacy company (ids as in
# COMPANY_TAGS) then gives the project.
COMPANY_PROJECTS = {
    3: 'Park Beach Residence I',
    4: 'Park Beach Residence II',
    5: 'Park Golf Views',
    6: 'Park Residency',
}

# Field mirror whitelists: source field -> VPS field (1:1 by name unless noted)
MOVE_HEADER_MIRROR = {
    'move_type': 'move_type',
    'date': 'date',
    'invoice_date': 'invoice_date',
    'invoice_date_due': 'invoice_date_due',
    'ref': 'ref',
    'partner_id': 'partner_id',
    'journal_id': 'journal_id',
    'currency_id': 'currency_id',
    'company_id': 'company_id',
}

PAYMENT_MIRROR = {
    'payment_type': 'payment_type',
    'partner_type': 'partner_type',
    'partner_id': 'partner_id',
    'amount': 'amount',
    'currency_id': 'currency_id',
    'date': 'date',
    'journal_id': 'journal_id',
    'memo': 'memo',
    'company_id': 'company_id',
}

MOVE_LINE_MIRROR = {
    'name': 'name',
    'quantity': 'quantity',
    'price_unit': 'price_unit',
    'account_id': 'account_id',
    'tax_ids': 'tax_ids',
    'product_id': 'product_id',
    'display_type': 'display_type',
    'date': 'date',
    # price_subtotal and price_total are computed - never write them
}

# Config parameter keys
PARAM_ENABLED = 'pgre_sync.enabled'
PARAM_DRY_RUN = 'pgre_sync.dry_run'
PARAM_URL = 'pgre_sync.url'
PARAM_DB = 'pgre_sync.db'
PARAM_LOGIN = 'pgre_sync.login'
PARAM_API_KEY = 'pgre_sync.api_key'
PARAM_START_WRITE_DATE = 'pgre_sync.start_write_date'
PARAM_ALERT_EMAIL = 'pgre_sync.alert_email'
PARAM_TIMEOUT = 'pgre_sync.timeout'
PARAM_PAGE = 'pgre_sync.page'

# Defaults
# Migration cutoff fallback: if the sync has never run, start 30 days back
# so we don't dump the entire source history on the first poll. Admins can
# override via ir.config_parameter 'pgre_sync.start_write_date'.
import datetime as _dt
DEFAULT_START_WRITE_DATE = ''  # computed dynamically in get_start_write_date()
DEFAULT_URL = 'https://pgre.odoo.com'
DEFAULT_DB = 'pgre-main-23539443'
DEFAULT_TIMEOUT = 60
DEFAULT_PAGE = 500


def legacy_name_matches(legacy_name, move_name, move_ref):
    """True when a migrated local move carries this legacy document name.

    The bulk migration renumbered its moves and kept the legacy name in one of
    three places: as the move name itself, as '<legacy name> [TAG]', or after
    'Old Name: ' in the ref. The lookahead stops 'X/00017' matching 'X/000170'.
    """
    import re
    if not legacy_name:
        return False
    esc = re.escape(str(legacy_name).strip())
    return bool(re.fullmatch(esc + r'(?: \[\w+\])?', move_name or '')
                or re.search(r'Old Name:\s*' + esc + r'(?![\w/])', move_ref or ''))


def plain_ref(ref):
    """Reference without the company tag ('[PBR] ', '[PBR1] ') and without an 'Old Name: ...' tail."""
    import re
    text = re.sub(r'^\[[A-Z0-9]+\]\s*', '', str(ref or '').strip())
    return re.split(r'\s*\|\s*Old Name:', text)[0].strip()


def source_fields(model):
    """Source field list to read from pgre for a watched model."""
    if model == 'account.move':
        return MOVE_HEADER_FIELDS
    if model == 'account.payment':
        return PAYMENT_FIELDS
    if model == 'crm.lead':
        return CRM_FIELDS
    if model == 'product.template':
        return UNIT_FIELDS
    raise ValueError('Not a watched model: %s' % model)


def source_domain(model):
    """Extra source domain for a watched model.

    product.template is a very wide table (services, consumables, ...). A
    property unit always carries a building name; applier skips the towers
    that do not belong to the local inventory (Ajman Creek, GLAM, ...).
    """
    if model == 'product.template':
        return [('building_name', '!=', False)]
    return []


def poll_domain(model):
    """What the poller fetches on top of ``source_domain``.

    Owner, 13 Nov 2026: customer invoicing follows Odoo's own logic (raised
    5 days before due, or early when a payment covers it). The source bills
    installments in advance, so its customer invoices and credit notes are
    never mirrored: not created, updated or cancelled. Kept out of
    ``source_domain`` on purpose: the nightly sweep reads that one to decide
    which source records still exist.
    """
    if model == 'account.move':
        # The one exception (owner, 13 Nov 2026): fee invoices (DLD, Oqood,
        # Admin, Registration). Odoo does not raise fees itself.
        return ['|', ('move_type', 'not in', ('out_invoice', 'out_refund')),
                '&', ('move_type', '=', 'out_invoice'),
                '|', '|', ('ref', 'ilike', 'fee'), ('ref', 'ilike', 'dld'), ('ref', 'ilike', 'oqood')]
    return []


def source_context(model):
    """Read context for a watched model.

    CRM must include archived opportunities: losing a lead is a movement the
    local mirror has to see, otherwise a stale local lead stays active forever.
    """
    if model == 'crm.lead':
        return {'active_test': False}
    return {}


def source_order(model):
    """Source read order. Active CRM opportunities win the local match before
    their archived duplicates do, so a dead duplicate cannot claim the live
    lead and force the active opportunity to create a second local row."""
    if model == 'crm.lead':
        return 'active desc, write_date asc, id asc'
    return 'write_date asc, id asc'


def get_config(env, key: str, default: str = '') -> str:
    """Read config parameter with sudo."""
    return env['ir.config_parameter'].sudo().get_param(key, default)


def get_enabled(env) -> bool:
    return get_config(env, PARAM_ENABLED, 'False') == 'True'


def get_dry_run(env) -> bool:
    return get_config(env, PARAM_DRY_RUN, 'True') == 'True'


def get_start_write_date(env, model=None) -> str:
    configured = get_config(env, PARAM_START_WRITE_DATE, '')
    if configured:
        return configured
    if model and model in START_WRITE_DATES:
        return START_WRITE_DATES[model]
    # default: 30 days before now (migration cutoff fallback)
    return (_dt.datetime.now() - _dt.timedelta(days=30)).strftime('%Y-%m-%d %H:%M:%S')


def get_alert_email(env) -> str:
    return get_config(env, PARAM_ALERT_EMAIL, '')


def get_remote_params(env) -> dict:
    """Return dict of params needed to construct PgreRemote."""
    return {
        'url': get_config(env, PARAM_URL, DEFAULT_URL),
        'db': get_config(env, PARAM_DB, DEFAULT_DB),
        'login': get_config(env, PARAM_LOGIN),
        'api_key': get_config(env, PARAM_API_KEY),
        'timeout': int(get_config(env, PARAM_TIMEOUT, str(DEFAULT_TIMEOUT))),
        'page': int(get_config(env, PARAM_PAGE, str(DEFAULT_PAGE))),
    }