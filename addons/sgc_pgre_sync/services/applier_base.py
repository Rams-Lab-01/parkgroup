"""PGRE Sync applier: shared base.

Holds the pieces every applier path needs: construction, logging, dependency
resolution (partner/journal/account/tax/currency/product), the conflict guard
and the field-diff helper. Model-specific behaviour lives in
``applier_move`` / ``applier_payment``; ``applier`` composes them.
"""

import datetime
import json
import logging
import re
import traceback

from odoo import fields

from . import specs

_logger = logging.getLogger(__name__)

#: Commit progress every N applied records (cron context only).
COMMIT_EVERY = 25

#: pgre emirate tags -> the local UAE chart's ('5% DB' is the local '5% DU').
TAX_EMIRATE_ALIASES = {'DB': 'DU', 'AD': 'AZ'}

#: The business fields the sync mirrors. A conflict means "a human changed one
#: of these after the last apply" - never "the row was touched" (reconciling a
#: payment writes is_reconciled/is_matched and bumps write_date).
#: 'state' is deliberately NOT mirrored for payments: reconciling a receipt
#: moves it in_process -> paid without anyone editing it, and A1 must not read
#: that as a local edit. A source that went back to draft is A2's own guard.
MIRROR_FIELDS = {
    'account.payment': ('partner_id', 'amount', 'date', 'journal_id',
                        'company_id', 'memo'),
    'account.move': ('partner_id', 'amount_total', 'date', 'journal_id',
                     'company_id', 'ref', 'state'),
}


def norm_name(name):
    """Normalized name for partner matching: casefold + collapsed whitespace."""
    return ' '.join(str(name or '').casefold().split())


def name_key(name):
    """Spelling-insensitive key: 'Gj Properties Investments L.L.C' and
    'GJ Properties Investments LLC', or 'Etihad Water & Electricity' and
    'Etihad Water And Electricity', give the same key."""
    return re.sub(r'[^0-9a-z]', '', str(name or '').casefold().replace('&', 'and'))


def source_write_date(record):
    """write_date from a search_read payload -> naive datetime (or None).

    search_read hands back ISO strings ('2026-10-07 08:00:00' or with a
    trailing 'T'/microseconds); Odoo fields store ``datetime`` objects. We
    normalize both sides to naive ``datetime`` so every comparison is
    date-time against date-time, never string against datetime.
    """
    value = record.get('write_date')
    if not value:
        return None
    if isinstance(value, datetime.datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, str):
        text = value.strip()[:19].replace('T', ' ')
        try:
            return datetime.datetime.strptime(text, '%Y-%m-%d %H:%M:%S')
        except ValueError:
            return None
    return None


def source_write_date_str(record):
    """write_date as 'YYYY-MM-DD HH:MM:SS' (the shape Odoo's Datetime field
    accepts), or False."""
    dt = source_write_date(record)
    return dt.strftime('%Y-%m-%d %H:%M:%S') if dt else False


def m2o(value):
    """search_read returns m2o as [id, name]; tolerate plain ids."""
    if isinstance(value, (list, tuple)) and value:
        return value[0]
    return value or False


def parse_write_date(value):
    """Coerce a search_read write_date (ISO string) or a binding datetime to a
    naive datetime for comparison. Returns None when unparseable."""
    if not value:
        return None
    if isinstance(value, datetime.datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, str):
        try:
            return fields.Datetime.from_string(value[:19].replace('T', ' '))
        except Exception:
            return None
    return None


def as_dt(value):
    """Coerce a Datetime-field value (datetime) or an ISO string to a naive
    datetime, for safe ordering comparisons. Returns None when unparseable."""
    if not value:
        return None
    if isinstance(value, datetime.datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, str):
        try:
            return datetime.datetime.strptime(value.strip()[:19].replace('T', ' '),
                                              '%Y-%m-%d %H:%M:%S')
        except ValueError:
            return None
    return None


class DependencyMissing(Exception):
    """A required reference (journal, ...) could not be resolved.

    Raised so the record is *parked* (needs_review) instead of aborting the
    poll or, worse, silently landing in a wrong journal.
    """

    def __init__(self, message, model=None, pgre_id=0):
        super().__init__(message)
        self.model = model
        self.pgre_id = pgre_id


def norm_key(value):
    """Aggressive key for matching legacy labels: 'Cash Decca - PBR 1' and
    'Cash Decca - PBR1' collapse to the same key. pgre and the VPS chart were
    built by different migrations and differ in spacing/casing."""
    return re.sub(r'[^A-Z0-9]', '', str(value or '').upper())


#: Odoo's standard journal names differ between the pgre and the local chart.
JOURNAL_ALIASES = {'CUSTOMERINVOICES': 'SALES', 'VENDORBILLS': 'PURCHASES'}


def journal_key(name):
    key = norm_key(name)
    return JOURNAL_ALIASES.get(key, key)


def _split_code(label):
    """'230006 PBR1 Payable' -> ('230006', 'PBR1 Payable')."""
    label = str(label or '').strip()
    m = re.match(r'^(\d{4,6})\s+(.*)$', label)
    return (m.group(1), m.group(2).strip()) if m else ('', label)


class PgreApplierBase:
    """Construction, logging, dependency resolution and shared diff helpers."""

    def __init__(self, env, remote, dry_run=True, capture=None, bound_only=True):
        self.env = env
        self.remote = remote
        self.dry_run = dry_run
        # Phase B confidence gate (owner, 8 Dec): an allocation is copied only
        # when the local document is the bound mirror of the PGRE document.
        self.bound_only = bound_only
        self.binding_model = env['pgre.sync.binding']
        self.log_model = env['pgre.sync.log']
        # When capture is a list, log rows are buffered in memory instead of
        # written to the DB. Post-test uses this so its whole run can be rolled
        # back and the report persisted afterwards.
        self.capture = capture
        # dependency caches within one batch
        self._partner_by_name = {}
        self._unit_by_template = {}
        self._account_index = {}
        self._pgre_taxes = {}
        # CRM / inventory caches (one poll cycle)
        self._claimed_leads = set()
        self._claimed_contracts = set()
        self._schedule_by_term = {}
        self._schedule_lines_by_term = {}

    # ------------------------------------------------------------------
    # Logging helpers
    # ------------------------------------------------------------------
    def _log(self, action, summary, model=None, pgre_id=0, vps_id=0, payload=None):
        if self.capture is not None:
            self.capture.append({'action': action, 'summary': summary, 'model': model,
                                 'pgre_id': pgre_id, 'vps_id': vps_id,
                                 'payload': payload})
            return None
        return self.log_model.log(
            model=model, pgre_id=pgre_id, vps_id=vps_id, action=action,
            dry_run=self.dry_run, summary=summary, payload=payload)

    def _log_error(self, summary, error, model=None, pgre_id=0, vps_id=0):
        if self.capture is not None:
            self.capture.append({'action': 'error', 'summary': summary, 'model': model,
                                 'pgre_id': pgre_id, 'vps_id': vps_id,
                                 'payload': {'error': str(error)}})
            return None
        tail = '\n'.join(traceback.format_exception_only(type(error), error))
        return self.log_model.log_error(
            model=model, pgre_id=pgre_id, vps_id=vps_id, dry_run=self.dry_run,
            summary=summary, error=error, traceback_tail=tail[-1500:])

    # ------------------------------------------------------------------
    # Dependency resolution
    # ------------------------------------------------------------------
    def _dep_by_binding(self, model, pgre_id):
        binding = self.binding_model.get_binding(model, pgre_id)
        if binding and binding.vps_id:
            record = self.env[model].browse(binding.vps_id)
            if record.exists():
                return record
        return self.env[model].browse()

    def resolve_currency(self, value):
        pgre_id = m2o(value)
        if not pgre_id:
            return self.env.company.currency_id
        record = self._dep_by_binding('res.currency', pgre_id)
        if record:
            return record
        name = value[1] if isinstance(value, (list, tuple)) else None
        if name:
            found = self.env['res.currency'].search([('name', '=', name)], limit=1)
            if found:
                return found
        # last resort: company currency (single-company AED tenant)
        self._log('conflict', 'Unknown currency %s on source record; using company currency.'
                  % (name or pgre_id), model='res.currency', pgre_id=pgre_id)
        return self.env.company.currency_id

    def resolve_partner(self, value):
        pgre_id = m2o(value)
        if not pgre_id:
            return self.env['res.partner'].browse()
        record = self._dep_by_binding('res.partner', pgre_id)
        if record:
            return record
        name = value[1] if isinstance(value, (list, tuple)) else ''
        norm = norm_name(name)
        if norm and norm in self._partner_by_name:
            cached = self._partner_by_name[norm]
            # A previous record's savepoint may have rolled this partner back;
            # never hand out an id that no longer exists.
            if cached.exists():
                return cached
            self._partner_by_name.pop(norm, None)
        found = self.env['res.partner'].search([('name', '=', name)], limit=1) if norm \
            else self.env['res.partner'].browse()
        if not found and norm:
            # pgre stores partner names upper-cased, so a case-sensitive '='
            # never matches the local record and every such partner is
            # auto-created as a duplicate. Fall back to the normalization this
            # method already computes; the exact match above still wins when
            # both rows carry the identical spelling.
            found = self.env['res.partner'].search(
                [('name', '=ilike', norm)], limit=1)
        if not found and norm:
            found = self._partner_by_key(name, pgre_id)
        if found:
            self._partner_by_name[norm] = found
            return found
        if self.dry_run:
            self._log('conflict',
                      'Missing partner %r (pgre #%s): would auto-create minimal record.'
                      % (name, pgre_id), model='res.partner', pgre_id=pgre_id)
            return self.env['res.partner'].browse()
        created = self.env['res.partner'].create({'name': name or 'Unknown (pgre #%s)' % pgre_id})
        self.binding_model.bind('res.partner', pgre_id, created.id, False)
        self.binding_model.get_binding('res.partner', pgre_id).state = 'needs_review'
        self._partner_by_name[norm] = created
        self._log('info', 'Auto-created minimal partner %r (pgre #%s) - needs review.'
                  % (name, pgre_id), model='res.partner', pgre_id=pgre_id, vps_id=created.id)
        return created

    def _partner_by_key(self, name, pgre_id):
        """The one active contact whose name agrees once punctuation, case and
        '&'/'and' are ignored. Several candidates: park the record for a person
        to choose, never guess and never create another duplicate."""
        index = getattr(self, '_partner_key_index', None)
        if index is None:
            index = {}
            # ponytail: one read of all active contacts per run (a few thousand rows)
            for row in self.env['res.partner'].search_read([], ['name']):
                index.setdefault(name_key(row['name']), []).append(row['id'])
            self._partner_key_index = index
        key = name_key(name)
        ids = index.get(key, []) if key else []  # a non-Latin name has no key
        if len(ids) > 1:
            raise DependencyMissing('partner %r (pgre #%s) matches %d local contacts %s; '
                                    'bind the right one' % (name, pgre_id, len(ids), ids),
                                    model='res.partner', pgre_id=pgre_id)
        return self.env['res.partner'].browse(ids).exists()

    def resolve_company(self, value):
        """pgre company id -> VPS company.

        Resolved by NAME first: the legacy companies were migrated as separate
        VPS companies, and a collapsed/stale res.company binding would post
        every entity's money into one company's books. The binding is only a
        fallback, and only when it agrees with the source company name.
        """
        cid = m2o(value)
        if not cid:
            return self.env.company
        name = value[1] if isinstance(value, (list, tuple)) else ''
        if name:
            found = self.env['res.company'].search([('name', '=', name)], limit=1)
            if found:
                return found
        record = self._dep_by_binding('res.company', cid)
        if record:
            return record
        self._log('conflict',
                  'Unmapped company %r (pgre #%s); defaulting to %s.'
                  % (name, cid, self.env.company.display_name),
                  model='res.company', pgre_id=cid)
        return self.env.company

    def resolve_journal(self, value, company=None, jtype=None):
        """pgre journal -> VPS journal.

        A pgre journal m2o carries the journal NAME, and codes mean different
        journals on the two sides (pgre BNK8 is 'RAK Bank Escrow - PBR1', the
        VPS BNK8 is 'PGI Mashreq Bank'), so codes are never used. Resolution:

        1. explicit binding (authoritative)
        2. the one journal of the record's company whose name agrees (case and
           spacing ignored; pgre 'Customer Invoices' is the local 'Sales')
        3. none or several -> DependencyMissing, the record is parked as
           needs_review until the binding is set by hand
        """
        pgre_id = m2o(value)
        if not pgre_id:
            raise DependencyMissing('Source record has no journal', pgre_id=pgre_id)
        record = self._dep_by_binding('account.journal', pgre_id)
        if record:
            return record
        name = (value[1] if isinstance(value, (list, tuple)) else '') or ''
        journals = self.env['account.journal'].search(
            [('company_id', '=', company.id)] if company else [])
        if jtype:
            types = (jtype,) if isinstance(jtype, str) else jtype
            journals = journals.filtered(lambda j: j.type in types)
        found = journals.filtered(lambda j: journal_key(j.name) == journal_key(name))
        if len(found) == 1:
            if not self.dry_run:
                self.binding_model.bind('account.journal', pgre_id, found.id, False)
            self._log('info', 'Journal %r resolved to %s (pgre #%s).'
                      % (name, found.display_name, pgre_id),
                      model='account.journal', pgre_id=pgre_id, vps_id=found.id)
            return found
        raise DependencyMissing(
            '%s VPS journal named %r in %s (pgre #%s) - set the binding by hand'
            % ('Several' if found else 'No', name,
               company.display_name if company else 'any company', pgre_id),
            model='account.journal', pgre_id=pgre_id)

    def resolve_account(self, value, company=None):
        """pgre account -> VPS account.

        Accounts are PER COMPANY (like journals) and the same code/name repeats
        across the 7 mirrored entities, so matching globally pulls a line onto
        another entity's bank account - which Odoo then rejects as a company
        crossover. Matching is done against an index of the target company's
        own accounts, in this order:

            1. an existing binding (company-verified)
            2. exact name, then normalized name (spacing/case drift)
            3. otherwise DependencyMissing - the record is parked, never guessed

        Codes are never matched: they mean different accounts on the two sides
        (pgre 110018 'UBL - Park Residency Corporate' is the VPS 'Petty
        Cash-gt'), and neither is a name merely contained in a longer one
        ('Commission Payable' is not 'Internal Commission Payable').
        """
        pgre_id = m2o(value)
        if not pgre_id:
            return self.env['account.account'].browse()
        record = self._dep_by_binding('account.account', pgre_id)
        # NOTE: Odoo 19 account.account is multi-company (company_ids, m2m).
        if record and (company is None or company in record.company_ids):
            return record

        label = value[1] if isinstance(value, (list, tuple)) else ''
        name = _split_code(label)[1]
        index = self._company_accounts(company)
        found = name and (next((a for a in index if a['name'] == name), None)
                          or next((a for a in index if a['nname'] == norm_key(name)), None))
        if found:
            target = self.env['account.account'].browse(found['id'])
            if not self.dry_run:
                self.binding_model.bind('account.account', pgre_id, target.id, False)
            return target
        raise DependencyMissing(
            'No VPS account %r for company %s (pgre #%s)'
            % (label[:40], company.display_name[:28] if company else '-', pgre_id),
            model='account.account', pgre_id=pgre_id)

    def _company_accounts(self, company):
        """Cached index of one company's accounts, keyed for fuzzy matching."""
        if company is None:
            return []
        cid = company.id
        if cid not in self._account_index:
            rows = self.env['account.account'].search_read(
                [('company_ids', 'in', [cid])],
                fields=['name'], limit=0)
            self._account_index[cid] = [
                {'id': r['id'], 'name': (r['name'] or '').strip(), 'nname': norm_key(r['name'])}
                for r in rows]
        return self._account_index[cid]

    def resolve_taxes(self, values, company=None):
        """Resolve pgre tax ids to taxes the record's company may use.

        pgre sends tax_ids as bare ids (no label), so the pgre tax itself is
        read. An unmatched tax is logged and dropped from the line - which
        posts the line untaxed, hence the conflict.
        """
        out = self.env['account.tax'].browse()
        for value in values or []:
            pgre_id = m2o(value)
            if not pgre_id:
                continue
            record = self._dep_by_binding('account.tax', pgre_id)
            if record and (company is None or record.company_id in company.parent_ids):
                out |= record
                continue
            src = self._pgre_tax(pgre_id)
            found = self._match_tax(src, company) if src and company else None
            if found:
                if not self.dry_run:
                    self.binding_model.bind('account.tax', pgre_id, found.id, False)
                out |= found
            else:
                self._log('conflict', 'No tax %r in %s (pgre #%s); tax dropped from line.'
                          % ((src or {}).get('name', '')[:30],
                             company.display_name[:24] if company else '-', pgre_id),
                          model='account.tax', pgre_id=pgre_id)
        return out

    def _pgre_tax(self, pgre_id):
        if pgre_id not in self._pgre_taxes:
            rows = self.remote.read('account.tax', [pgre_id],
                                    ['name', 'amount', 'amount_type', 'type_tax_use'])
            self._pgre_taxes[pgre_id] = rows[0] if rows else None
        return self._pgre_taxes[pgre_id]

    def _match_tax(self, src, company):
        """Same rate and use, in the company first, then its parents.

        The local UAE chart names taxes differently: the child entities hold
        their own copies tagged with the entity ('5% PRED', '5% DU PRED') and
        use the parent's for the rest ('0%'), and Dubai/Abu Dhabi are 'DU'/'AZ'
        where pgre writes 'DB'/'AD'. Within each pool the name must agree,
        optionally followed by an entity tag ('5%' is '5% PRED', never
        '5% DU PRED').
        """
        name = norm_key(re.sub(r'\b(DB|AD)\b', lambda m: TAX_EMIRATE_ALIASES[m.group(1)],
                               src['name'] or ''))
        tagged = {name + norm_key(tag) for tag in specs.COMPANY_TAGS.values()}
        pool = self.env['account.tax'].search([
            ('company_id', 'in', company.parent_ids.ids),
            ('type_tax_use', '=', src['type_tax_use']),
            ('amount_type', '=', src['amount_type']),
            ('amount', '=', src['amount'])])
        own = pool.filtered(lambda t: t.company_id == company)
        for taxes in (own, pool - own):
            for hits in (taxes.filtered(lambda t: norm_key(t.name) == name),
                         taxes.filtered(lambda t: norm_key(t.name) in tagged)):
                if len(hits) == 1:
                    return hits
        return None

    def resolve_product(self, value, company=None):
        pgre_id = m2o(value)
        if not pgre_id:
            return self.env['product.product'].browse()
        record = self._dep_by_binding('product.product', pgre_id)
        if record:
            return record
        name = value[1] if isinstance(value, (list, tuple)) else ''
        found = self.env['product.product'].search([('name', '=', name)], limit=1) if name \
            else self.env['product.product'].browse()
        if found and not self.dry_run:
            self.binding_model.bind('product.product', pgre_id, found.id, False)
        return found

    def resolve_unit(self, value):
        """Legacy unit (a product.template) -> local property.details.

        The legacy unit carries only its number and building, and numbers repeat
        across projects, so the building picks the project and the number the
        unit. Empty when the building is unmapped or the unit is missing: the
        record still syncs, only its unit and project stay blank.
        """
        Unit = self.env['property.details'].sudo()
        tid = m2o(value)
        if not tid:
            return Unit.browse()
        if tid not in self._unit_by_template:
            row = (self.remote.read('product.template', [tid], specs.UNIT_FIELDS) or [{}])[0]
            project = (specs.BUILDING_PROJECTS.get(norm_key(row.get('building_name')))
                       or specs.COMPANY_PROJECTS.get(m2o(row.get('company_id'))))
            number = row.get('default_code') or row.get('name')
            unit = Unit.search([('project_id.name', '=', project),
                                ('unit_number', '=', number)], limit=1) if project and number \
                else Unit.browse()
            if not unit:
                self._log('conflict', 'Legacy unit %r (building %r, template #%s) has no local '
                          'unit; unit and project left blank.'
                          % (number, row.get('building_name'), tid),
                          model='property.details', pgre_id=tid)
            self._unit_by_template[tid] = unit
        return self._unit_by_template[tid]

    def unit_vals(self, record):
        """Unit values for a source payment or move; {} when the unit is unknown.

        pgre_property_id always follows the legacy record; property_id and
        project_id are the local unit (see fill_blank_unit).
        """
        unit = self.resolve_unit(record.get('property_id'))
        return {'property_id': unit.id, 'project_id': unit.project_id.id,
                'pgre_property_id': unit.id} if unit else {}

    def fill_blank_unit(self, local, vals):
        """Drop unit/project from vals when the local record already has a unit.

        The local unit is derived from the invoice the payment settled, so the
        sync only fills blanks; the legacy unit stays visible in pgre_property_id.
        """
        if local.property_id:
            vals.pop('property_id', None)
            vals.pop('project_id', None)
        return vals

    # ------------------------------------------------------------------
    # Shared helpers
    # ------------------------------------------------------------------
    def company_tag(self, company_value):
        cid = m2o(company_value)
        return specs.COMPANY_TAGS.get(cid, 'PGRE')

    def prefixed(self, tag, text):
        text = str(text or '').strip()
        if not text:
            return False
        if text.startswith('[%s]' % tag):
            return text
        return '[%s] %s' % (tag, text)

    @staticmethod
    def is_applied(move):
        """True when any line of the entry is matched to another entry (an
        invoice paid, a payment allocated, a bank line matched)."""
        lines = move.line_ids
        return bool(lines.matched_debit_ids or lines.matched_credit_ids)

    def adopt_source_number(self, move, source_name, model, pgre_id):
        """Give a posted mirror its PGRE number, so one number means one record in both systems.

        Odoo numbers a posted entry from its own journal sequence under the prefix PGRE uses, so a mirror
        otherwise carries a number PGRE gives to another record (PBNK8/2024/00151 named one customer in Odoo
        and another in PGRE). A number already used in the journal stays as Odoo numbered it, flagged.
        """
        name = (source_name or '').strip()
        if not name or name == '/' or move.state != 'posted' or move.name == name:
            return
        holder = self.env['account.move'].sudo().search(
            [('journal_id', '=', move.journal_id.id), ('name', '=', name), ('id', '!=', move.id)], limit=1)
        if holder:
            self._log('conflict', 'PGRE number %s (pgre #%s) is already used by local move %s; %s keeps '
                      'its Odoo number.' % (name, pgre_id, holder.id, move.name),
                      model=model, pgre_id=pgre_id, vps_id=move.id)
            return
        move.name = name
        if move.origin_payment_id:
            move.origin_payment_id.name = name

    def find_migrated_twin(self, legacy_name, company_id, move_types, partner_id=None,
                           amount=None, date=None):
        """Posted local move that already carries this legacy document, or empty.

        The bulk migration loaded legacy documents as plain moves under new
        local numbers, so the sync cannot find them through its binding table
        and would book them a second time. The legacy name (see
        ``specs.legacy_name_matches``) is the key; company, partner and amount
        or date must agree too, so a native local move that merely reuses a
        number is never mistaken for the legacy one. Moves the sync itself
        created and payment journal entries are never twins.
        """
        Move = self.env['account.move'].sudo()
        if not legacy_name:
            return Move.browse()
        candidates = Move.search([
            ('company_id', '=', company_id), ('move_type', 'in', list(move_types)),
            ('state', '=', 'posted'),
            '|', ('name', 'ilike', legacy_name), ('ref', 'ilike', 'Old Name: %s' % legacy_name),
        ], limit=50)
        for move in candidates:
            if not specs.legacy_name_matches(legacy_name, move.name, move.ref):
                continue
            if partner_id and move.partner_id and move.partner_id.id != partner_id:
                continue
            if amount is not None and abs((move.amount_total or 0.0) - amount) >= 0.01:
                continue
            if date and str(move.date) != str(date)[:10]:
                continue
            if self.binding_model.search_count([('model', '=', 'account.move'),
                                                ('vps_id', '=', move.id)]):
                continue
            if self.env['account.payment'].sudo().search_count([('move_id', '=', move.id)]):
                continue
            return move
        return Move.browse()

    def find_installment_twin(self, ref, company_id, move_types, partner_id, amount):
        """Posted local invoice that already holds this installment/fee under another number.

        The migration and Odoo's own invoicing booked installments under local
        numbers and dates, so find_migrated_twin (legacy name) misses them and
        the sync created second copies (OC/2026/0300 inst 56-62, 7 Nov 2026).
        Same company, type, partner and amount, and the same reference once the
        company tag is stripped. Moves the sync created are never twins.
        """
        Move = self.env['account.move'].sudo()
        key = specs.plain_ref(ref)
        if not key or not partner_id or amount is None:
            return Move.browse()
        candidates = Move.search([
            ('company_id', '=', company_id), ('move_type', 'in', list(move_types)),
            ('state', '=', 'posted'), ('partner_id', '=', partner_id),
            ('ref', 'ilike', key),
        ], limit=20)
        for move in candidates:
            if specs.plain_ref(move.ref) != key:
                continue
            if abs((move.amount_total or 0.0) - amount) >= 0.01:
                continue
            if self.binding_model.search_count([('model', '=', 'account.move'),
                                                ('vps_id', '=', move.id)]):
                continue
            return move
        return Move.browse()

    def mirror_snapshot(self, vps_record):
        """The mirrored business fields of a local record, JSON-safe."""
        values = {}
        for name in MIRROR_FIELDS.get(vps_record._name, ()):
            if name not in vps_record._fields:
                continue
            value = vps_record[name]
            if hasattr(value, 'id'):
                value = value.id
            elif isinstance(value, float):
                value = round(value, 2)
            elif value is not None and not isinstance(value, (int, bool, str)):
                value = str(value)
            values[name] = value or False
        return values

    def mirror_drift(self, binding, vps_record):
        """Mirrored business fields whose local value no longer matches the last
        apply. None when the binding has no snapshot yet (bound before
        19.0.2.0.0), so the caller can fall back to the old rule."""
        if not binding.mirror_snapshot:
            return None
        try:
            snapshot = json.loads(binding.mirror_snapshot)
        except ValueError:
            return None
        current = self.mirror_snapshot(vps_record)
        return [name for name, value in snapshot.items() if current.get(name) != value]

    def conflict_guard(self, binding, vps_record):
        """Detect local edits made after the last sync apply. Source wins; the
        overwrite is recorded as a conflict so nothing forks silently.

        A conflict is a human changing a field the sync mirrors, not a row that
        was merely written (reconciling a payment bumps write_date through the
        stored is_reconciled/is_matched computes)."""
        if not binding.last_applied or not vps_record.write_date:
            return
        if vps_record.write_date <= binding.last_applied:
            return
        drift = self.mirror_drift(binding, vps_record)
        if drift is not None and not drift:
            return
        detail = ' (%s)' % ', '.join(drift) if drift else ''
        binding.state = 'conflict'
        self._log('conflict',
                  'Local edit detected on %s (pgre #%s, vps #%s)%s; source wins and '
                  'the local change will be overwritten.'
                  % (vps_record._name, binding.pgre_id, vps_record.id, detail),
                  model=vps_record._name, pgre_id=binding.pgre_id,
                  vps_id=vps_record.id)

    def changed_fields(self, vps_record, vals):
        """Names of vals keys whose value differs on the VPS record.

        Dates are normalized (search_read delivers date strings while the ORM
        returns date objects) so identical values never show as changed.
        Floats compare with a 0.01 tolerance (monetary rounding).
        """
        changed = []
        for key, value in vals.items():
            current = vps_record[key]
            if key.endswith('_id'):
                if current.id != (value.id if hasattr(value, 'id') else value):
                    changed.append(key)
                continue
            current_norm = current
            if isinstance(current, datetime.datetime):
                current_norm = fields.Datetime.to_string(current)
            elif isinstance(current, datetime.date):
                current_norm = fields.Date.to_string(current)
            if isinstance(current_norm, (list, tuple)) or isinstance(value, (list, tuple)):
                if list(current_norm or []) != list(value or []):
                    changed.append(key)
                continue
            if (current_norm or False) != (value or False):
                if not (isinstance(current_norm, float) and isinstance(value, (int, float))
                        and abs(current_norm - value) < 0.01):
                    changed.append(key)
        return changed

    def delete_line_bindings(self, move):
        """Drop per-line bindings for a move's lines.

        ``move.unlink()`` cascades to the line rows at the DB level, but the
        bindings are a separate model with no FK - without this they would be
        orphaned. Callers must run this BEFORE unlinking the move.
        """
        lines = move.line_ids
        if not lines:
            return 0
        bindings = self.binding_model.search([
            ('model', '=', 'account.move.line'),
            ('vps_id', 'in', lines.ids)])
        count = len(bindings)
        if bindings and not self.dry_run:
            bindings.unlink()
        return count
