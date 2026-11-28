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

# Models we watch for sync
WATCHED = ['account.move', 'account.payment']

# Source fields to read for each model
MOVE_HEADER_FIELDS = [
    'name', 'move_type', 'state', 'date', 'invoice_date', 'invoice_date_due',
    'ref', 'partner_id', 'journal_id', 'currency_id', 'company_id',
    'invoice_line_ids', 'line_ids', 'write_date',
    # Read only, for the locally-billed guard (see find_locally_billed).
    'amount_total',
    # The legacy unit (a product.template); see resolve_unit.
    'property_id',
    # Set on the journal entry that a legacy account.payment generated; the
    # payment path already carries it, so the move path must skip it.
    'origin_payment_id',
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
    # The counterpart account (a specific payable such as 'Commission Payable');
    # without it Odoo falls back to the partner's default receivable/payable.
    'destination_account_id',
    # Its journal entry; the move path may already have mirrored it.
    'move_id',
    # NOTE: account.payment has no 'ref' field on Odoo 17+ (removed upstream).
    # Requesting it made every payment poll die with "Invalid field 'ref'".
]

# A legacy unit is a product.template that carries only its number and building,
# and unit numbers repeat across projects, so the building picks the project.
# Keys are norm_key(building_name); values are local property.project names.
UNIT_FIELDS = ['name', 'default_code', 'building_name', 'company_id']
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


def source_fields(model):
    """Source field list to read from pgre for a watched model."""
    if model == 'account.move':
        return MOVE_HEADER_FIELDS
    if model == 'account.payment':
        return PAYMENT_FIELDS
    raise ValueError('Not a watched model: %s' % model)


def get_config(env, key: str, default: str = '') -> str:
    """Read config parameter with sudo."""
    return env['ir.config_parameter'].sudo().get_param(key, default)


def get_enabled(env) -> bool:
    return get_config(env, PARAM_ENABLED, 'False') == 'True'


def get_dry_run(env) -> bool:
    return get_config(env, PARAM_DRY_RUN, 'True') == 'True'


def get_start_write_date(env) -> str:
    configured = get_config(env, PARAM_START_WRITE_DATE, '')
    if configured:
        return configured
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