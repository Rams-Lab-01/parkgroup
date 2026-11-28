# -*- coding: utf-8 -*-
# Copyright 2025 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.

"""SgcAuditInternalService — the single audit-capture gateway (design §4.4, §5.2).

Every audit row (event, field-change child, chain head, tenant) is created
through this service.  Responsibilities:

* Fail-closed event capture in the SAME transaction as the business change
  [C1]: event + redacted field rows + chain-head advance commit or roll back
  together; any failure bubbles to the caller and aborts the business op.
* The P0-2 creation boundary: it holds the module-internal bypass token
  (``SGC_AUDIT_INTERNAL_TOKEN``) and passes it as a Python-only method keyword
  to the protected ``create()``/``write()`` overrides — never via
  ``env.context`` (forgeable over RPC) [C8].
* A narrow superuser environment built for exactly the audit models; the
  caller environment is never reused for audit-row creation [§4.4].
* Redaction BEFORE hashing [§7]: per-field policy resolution (fail-closed
  REDACTED_FULL for unknown observed critical fields, P0-10), value-dependent
  commission rule, secret-pattern masking, display-name PII policy (P0-11).
* In-process capture guards and per-transaction duplicate suppression (P0-5):
  Channel-1 wrappers set ``guard_begin/guard_end`` so the mixin does not
  double-capture; repeated ``(operation, model, res_id, correlation_uuid)``
  keys in one transaction coalesce to the existing event.
* Reason support for Tier-1 ops: ``register_reason`` (wizard), ``has_reason``
  / ``consume_reason`` (mixin unlink pre-flight / post-delete), sanitized via
  §8.8 (control-char strip, secret masking) before storage.

Module-level ``canonical_payload_for_event`` / ``row_hash`` are the shared
hashing primitives used both here and by ``CriticalAuditChain.verify_chain``
(which imports this module, not the class — both must stay in sync).
"""

import hashlib
import json
import logging
import re
import uuid as uuid_lib

from odoo import SUPERUSER_ID, fields
from odoo.exceptions import UserError, ValidationError

from ..models.core.critical_audit_event import SGC_AUDIT_INTERNAL_TOKEN
from ..models.core.critical_audit_chain import CriticalAuditChain, _GENESIS_HASH
from ..models.core.critical_audit_tenant import CriticalAuditTenant
from ..models.core.redaction_policy import (
    NOT_REDACTED,
    POLICY_VERSION,
    REDACTED_FULL,
    REDACTED_PARTIAL,
    SECRET_SCAN,
)

_logger = logging.getLogger('sgc_audit_failure')

# Value-dependent availability rule (§11 baseline): commission_percentage is
# REDACTED_FULL only when ABOVE the per-company threshold; at/below threshold
# the value is not confidential and stored raw.  Mirrors the mixin's T1 set.
_COMMISSION_MODELS = frozenset({
    'property.commission.line',
    'rent.commission.line',
    'property.vendor.commission.line',
})
_COMMISSION_PERCENT_FIELDS = frozenset({'commission_percentage'})

# Source choices mirror the event Selection — keep in sync with
# models/core/critical_audit_event.py.
_SOURCE_CHOICES = frozenset({
    'ui', 'channel', 'import', 'rpc', 'cron', 'server_action',
    'copy', 'archive', 'unarchive', 'unlink', 'wizard', 'system',
})
_TIER_CHOICES = frozenset({'1', '2', '3'})

_SCHEMA_VERSION = 2

# D12-MARKER: stored in place of a redacted scalar value.
REDACTED_FIELD_MARKER = '[REDACTED-FIELD]'

# In-process, per-transaction state (P0-5).  Keyed by (registry-id, txid) so a
# stale guard/reason from a previous request can never leak into a new one.
# txid is None until the first write on a cursor, so id(cr) (one per request)
# is the stable fallback.
_SGC_CAPTURE_ACTIVE = {}   # tx_key -> set of (model_name, res_id)
_REASON_REGISTRY = {}      # tx_key -> {(model_name, res_id): reason dict}
_DUP_REGISTRY = {}         # tx_key -> {(operation, model, res_id, correlation_uuid): event_id}

# Compiled secret regexes are cached per pattern string (unbounded patterns
# from ir.config_parameter stay small; a compile error is skipped, never fatal).
_SECRET_RX_CACHE = {}

# Entry-38: per-transaction Channel-1 guard state (head snapshot, correlation
# id, and whether any attested field actually changed).
_GUARD_REGISTRY = {}


# ---------------------------------------------------------------------------
# Hashing primitives (design §7) — module-level on purpose: the chain
# verification path imports this module and calls these functions directly.
# ---------------------------------------------------------------------------
def canonical_payload_for_event(ev):
    """Sorted-key compact JSON of an event row, excluding structural fields.

    DIAGNOSTICS ONLY -- not used by verification.  Reconstructing the payload
    cannot be byte-identical to what the writer hashed: the field-change
    entries differ in key count and carry Python values (e.g. None) that a
    round-trip through the row does not preserve.  ``verify_chain`` therefore
    hashes the persisted ``canonical_payload`` instead.  Do not reintroduce
    this function into a verification path.

    Exact §7 field list: tier, operation, model, res_id, tenant_uuid,
    company_id, chain_no, timestamp, reason (already masked), old/new
    (already redacted), per-field changes, policy_version, redaction_applied,
    source, correlation_uuid, schema_version.  Excludes id, chatter_message_id
    and the hashes themselves.
    """
    changes = [{'field_name': fc.field_name,
                'old_value': fc.old_value,
                'new_value': fc.new_value}
               for fc in ev.field_changes]
    problem = _payload_dict(
        tier=str(ev.tier),
        operation=ev.operation,
        model=ev.model,
        res_id=ev.res_id,
        tenant_uuid=ev.tenant_uuid,
        company_id=ev.company_id.id if ev.company_id else False,
        chain_no=ev.chain_no,
        timestamp=ev.timestamp.isoformat() if ev.timestamp else '',
        reason=ev.reason or '',
        old_value=ev.old_value,
        new_value=ev.new_value,
        field_changes=changes,
        policy_version=ev.policy_version,
        redaction_applied=bool(ev.redaction_applied),
        source=ev.source,
        correlation_uuid=ev.correlation_uuid or '',
        schema_version=ev.schema_version,
    )
    return json.dumps(problem, sort_keys=True, separators=(',', ':'))


def row_hash(prev_hash, payload):
    """SHA-256(prev_hash + '|' + canonical_payload) — shared with capture."""
    return hashlib.sha256(
        ('%s|%s' % (prev_hash, payload)).encode('utf-8')
    ).hexdigest()


def _payload_dict(tier, operation, model, res_id, tenant_uuid, company_id,
                  chain_no, timestamp, reason, old_value, new_value,
                  field_changes, policy_version, redaction_applied, source,
                  correlation_uuid, schema_version):
    """Single source of truth for the §7 canonical payload shape."""
    return {
        'tier': tier,
        'operation': operation,
        'model': model,
        'res_id': res_id,
        'tenant_uuid': tenant_uuid,
        'company_id': company_id,
        'chain_no': chain_no,
        'timestamp': timestamp,
        'reason': reason,
        'old_value': old_value,
        'new_value': new_value,
        'field_changes': sorted(field_changes, key=lambda c: c.get('field_name') or ''),
        'policy_version': policy_version,
        'redaction_applied': bool(redaction_applied),
        'source': source,
        'correlation_uuid': correlation_uuid,
        'schema_version': schema_version,
    }


def _mask_secrets(value, secret_patterns):
    """Recursively mask secret shapes -> [REDACTED-SECRET] [C5].

    Returns (masked_value, hit).  Patterns are the effective list from the
    redaction policy (baseline or config override).  A malformed custom regex
    is skipped (traced) rather than crashing the capture path.
    """
    if isinstance(value, str):
        masked = value
        hit = False
        for pattern in secret_patterns:
            rx = _SECRET_RX_CACHE.get(pattern)
            if rx is None:
                try:
                    rx = re.compile(pattern)
                except re.error as err:
                    _logger.warning('Invalid audit secret pattern %r skipped: %s', pattern, err)
                    rx = False  # cache the failure so we do not re-try every value
                _SECRET_RX_CACHE[pattern] = rx
            if not rx:
                continue
            new = rx.sub('[REDACTED-SECRET]', masked)
            if new != masked:
                hit = True
                masked = new
        return masked, hit
    if isinstance(value, dict):
        out, hit = {}, False
        for key, item in value.items():
            masked, item_hit = _mask_secrets(item, secret_patterns)
            out[key] = masked
            hit = hit or item_hit
        return out, hit
    if isinstance(value, (list, tuple)):
        out, hit = [], False
        for item in value:
            masked, item_hit = _mask_secrets(item, secret_patterns)
            out.append(masked)
            hit = hit or item_hit
        return out, hit
    return value, False


class SgcAuditInternalService:
    """Fail-closed audit capture gateway (design §4.4, §5.2).

    Instantiate per call site with the CALLER's env: ``env`` is used only to
    learn the acting user and the source record's company; audit rows are
    created in an internal superuser env restricted by code to the audit
    models.
    """

    def __init__(self, env):
        self.env = env
        # env(user=SUPERUSER_ID) shares the caller's cursor (same dbname,
        # same in-flight transaction) [C1], so audit rows commit atomically
        # with the caller's operation.
        self._audit_env = env(user=SUPERUSER_ID)

    # ------------------------------------------------------------------ state
    @staticmethod
    def _tx_key(env):
        cr = env.cr
        txid = getattr(cr, 'txid', None)
        return (id(env.registry), txid if txid is not None else id(cr))

    @classmethod
    def _prune(cls, tkey):
        """Bound the in-process registries to the current transaction."""
        for registry in (_SGC_CAPTURE_ACTIVE, _GUARD_REGISTRY, _REASON_REGISTRY,
                         _DUP_REGISTRY):
            if len(registry) > 128:
                for stale in [k for k in registry if k != tkey]:
                    del registry[stale]

    # -------------------------------------------------------- guards (P0-5)
    def guard_begin(self, model_name, res_id):
        """Open a Channel-1 guard and snapshot the chain head (Entry-38 fix).

        A guard that merely SUPPRESSED Channel-2 capture let a Tier-1 change be
        written with no event at all. Now the guard records the chain head and a
        correlation id, Channel 2 still captures (using that id, so a wrapper's
        own capture coalesces rather than duplicating - R17), and guard_end
        refuses the transaction if nothing was audited.
        """
        tkey = self._tx_key(self.env)
        env = self._audit_env
        _tid, tenant_uuid = CriticalAuditTenant._ensure_tenant(env)
        company_id = env.company.id or False
        head = CriticalAuditChain.head(env, tenant_uuid, company_id)[0] if company_id else 0
        _SGC_CAPTURE_ACTIVE.setdefault(tkey, set()).add((model_name, res_id))
        _GUARD_REGISTRY.setdefault(tkey, {})[(model_name, res_id)] = {
            'correlation_uuid': uuid_lib.uuid4().hex,
            'head': (tenant_uuid, company_id, head),
            'changed': False,
        }
        self._prune(tkey)
        return True

    def guard_correlation(self, model_name, res_id):
        entry = _GUARD_REGISTRY.get(self._tx_key(self.env), {}).get((model_name, res_id))
        return entry['correlation_uuid'] if entry else None

    def guard_note_change(self, model_name, res_id, changed):
        """Record whether any attested field actually changed under the guard."""
        entry = _GUARD_REGISTRY.get(self._tx_key(self.env), {}).get((model_name, res_id))
        if entry and changed:
            entry['changed'] = True
        return bool(entry)

    def guard_end(self, model_name, res_id):
        """Close the guard; refuse the transaction if the write went unaudited.

        Same transaction as the business write, so raising rolls the write back -
        that rollback is the point (the inverse of the verifier's separate-cursor
        design). A legitimate no-op does not raise: if no attested field changed,
        there is nothing to audit.
        """
        tkey = self._tx_key(self.env)
        guards = _SGC_CAPTURE_ACTIVE.get(tkey)
        if guards:
            guards.discard((model_name, res_id))
        entry = _GUARD_REGISTRY.get(tkey, {}).pop((model_name, res_id), None)
        if not entry or not entry['changed']:
            return True
        env = self._audit_env
        tenant_uuid, company_id, head_before = entry['head']
        advanced = False
        if company_id:
            advanced = CriticalAuditChain.head(env, tenant_uuid, company_id)[0] > head_before
        correlated = env['sgc.critical.audit.event'].sudo().search_count(
            [('correlation_uuid', '=', entry['correlation_uuid'])])
        if not advanced and not correlated:
            raise UserError(
                'Refusing %s #%s: a Tier-1 guarded write changed an attested field '
                'but wrote no audit event (chain head did not advance and no event '
                'carries correlation id %s). The write is rolled back.'
                % (model_name, res_id, entry['correlation_uuid']))
        return True

    def guard_active(self, model_name, res_id):
        """True while a Channel-1 wrapper owns the capture path.

        ``res_id=None`` guards whole-model paths (e.g. user creation), so a
        create on a not-yet-known id is covered too.
        """
        tkey = self._tx_key(self.env)
        guards = _SGC_CAPTURE_ACTIVE.get(tkey, ())
        return (model_name, res_id) in guards or (model_name, None) in guards

    # ------------------------------------------------------------- reasons
    def register_reason(self, model_name, res_id, reason):
        """Registers a Tier-1 operator reason for a record (wizard, §5.5).

        Sanitizes §8.8 and returns the sanitized values so the wrapper can
        reuse the EXACT same string for the business record field (P0-12).
        """
        sanitized, secret = self._sanitize_reason(reason)
        self._validate_reason(sanitized)
        tkey = self._tx_key(self.env)
        bucket = _REASON_REGISTRY.setdefault(tkey, {})
        entry = {
            'reason': sanitized,
            'correlation_uuid': uuid_lib.uuid4().hex,
            'reason_secret_detected': secret,
        }
        bucket[(model_name, res_id)] = entry
        self._prune(tkey)
        return dict(entry)

    def has_reason(self, model_name, res_id):
        tkey = self._tx_key(self.env)
        return (model_name, res_id) in _REASON_REGISTRY.get(tkey, {})

    def get_reason(self, model_name, res_id):
        """Peek at the registered reason WITHOUT consuming it.

        The write path must attach the reason to the event and consume it only
        after the capture succeeds; consuming first would lose the reason if the
        write rolled back, and never attaching it left a governed write recorded
        with an empty reason (the residual found by the R2 regression assertion).
        """
        tkey = self._tx_key(self.env)
        entry = _REASON_REGISTRY.get(tkey, {}).get((model_name, res_id))
        return dict(entry) if entry else None

    def consume_reason(self, model_name, res_id):
        """Pop the registered reason (called AFTER a successful op)."""
        tkey = self._tx_key(self.env)
        bucket = _REASON_REGISTRY.get(tkey)
        if not bucket:
            return None
        return bucket.pop((model_name, res_id), None)

    # ------------------------------------------------------ reason sanitize
    def _sanitize_reason(self, reason):
        """§8.8: control-char strip + secret masking + trim.

        Idempotent: re-sanitizing the wizard's already-sanitized value yields
        the same result, so the service remains the enforcement point while
        the wizard still stores ONE shared sanitized value (P0-12).
        """
        if reason is None:
            return None, False
        policy = self._audit_env['sgc.critical.audit.redaction.policy']
        reason = policy.control_char_re().sub('', str(reason)).strip()
        masked, hit = _mask_secrets(reason, policy.secret_patterns(self._audit_env))
        return masked or None, hit

    def _validate_reason(self, sanitized):
        if not sanitized or not (5 <= len(sanitized) <= 500):
            raise ValidationError(
                'A Tier-1 audit reason between 5 and 500 characters is required '
                'after sanitization.')

    # -------------------------------------------------------------- capture
    def capture_event(self, tier='2', operation=None, operation_label=None,
                      model=None, res_id=None, res_display_name=None,
                      field_changes=None, source='ui', reason=None,
                      company_id=None,
                      correlation_uuid=None, request_id=None,
                      observed_fields=True):
        """Create ONE audit event + redacted field rows + advance the chain.

        :param observed_fields: True for business records (unknown critical
            field -> REDACTED_FULL, P0-10).  False for audit-policy metadata
            (e.g. redaction overrides) where values are not critical fields.
        :returns: the new event id (or the coalesced existing id, P0-5).
        """
        env = self._audit_env
        tkey = self._tx_key(self.env)
        self._prune(tkey)

        # -- validate inputs (fail-closed) ---------------------------------
        tier = str(tier or '2')
        if tier not in _TIER_CHOICES:
            raise ValidationError('Invalid audit tier %r.' % tier)
        if not operation or not str(operation).strip():
            raise ValidationError('Audit capture requires an operation.')
        operation = str(operation)[:128]
        if not model or env.get(model) is None:
            raise ValidationError('Audit capture requires an installed model, got %r.' % model)
        try:
            res_id = int(res_id or 0)
        except (TypeError, ValueError):
            raise ValidationError('Audit capture requires a numeric res_id.')
        if not res_id:
            raise ValidationError('Audit capture requires a positive res_id.')
        if source not in _SOURCE_CHOICES:
            raise ValidationError('Invalid audit source %r.' % source)

        # -- reason: Tier 1 only, sanitized §8.8 ---------------------------
        reason_sanitized, reason_secret = None, False
        if tier == '1':
            reason_sanitized, reason_secret = self._sanitize_reason(reason)
            self._validate_reason(reason_sanitized)
        else:
            reason_sanitized = None  # Tier 2/3: no reason on the event (§4)

        # -- correlation ----------------------------------------------------
        # Coalescing is for a CALLER that supplies a correlation uuid: a
        # Channel-1 wrapper captures the operation, then the ordinary write
        # path fires underneath it, and both must collapse into ONE event.
        # With no caller uuid there is nothing to coalesce on.  Keying on None
        # anyway made every later change to the same (operation, model,
        # res_id) inside one transaction return the FIRST event id and create
        # nothing, so the second and subsequent changes of a record were
        # silently dropped while the chain still verified (Entry 28).
        dup_bucket = _DUP_REGISTRY.setdefault(tkey, {})
        if correlation_uuid:
            dup_key = (operation, model, int(res_id), correlation_uuid)
            existing = dup_bucket.get(dup_key)
            if existing is not None:
                ev = env['sgc.critical.audit.event'].browse(existing)
                if ev:
                    return ev.id
        else:
            correlation_uuid = uuid_lib.uuid4().hex
            dup_key = (operation, model, int(res_id), correlation_uuid)
        request_id = self._sanitize_request_id(request_id)

        # -- tenant + company (record company wins; default company fallback) --
        tenant_id, tenant_uuid = CriticalAuditTenant._ensure_tenant(env)
        source_model = env[model]
        # A caller may pass the company explicitly.  The destructive-unlink
        # path captures the event AFTER the record is deleted, so browsing it
        # here raises MissingError on every relational field (found by the
        # Wave 1.1 negative test).  Only look the record up when it still
        # exists; company is otherwise unresolvable after a delete.
        if company_id:
            company_id = int(company_id)
        if res_id and not company_id:
            rec = source_model.browse(res_id)
            if rec.exists() and 'company_id' in rec._fields and rec.company_id:
                company_id = rec.company_id.id
        if not company_id:
            company_id = env.company.id or False
        if not company_id:
            raise ValidationError('Audit capture requires a company.')

        # -- redact values (P0-10) + build rows -----------------------------
        policy = env['sgc.critical.audit.redaction.policy']
        policy_version = policy.validate_policy_version(None)
        secret_patterns = policy.secret_patterns(env)
        child_rows, old_map, new_map = [], {}, {}
        redaction_applied = False
        secret_detected = False
        for chg in (field_changes or []):
            fname = chg.get('field_name') or ''
            model_fields = source_model._fields
            ftype = model_fields[fname].type if fname in model_fields else None
            label = model_fields[fname].string if fname in model_fields else fname
            old_raw, new_raw = chg.get('old_value'), chg.get('new_value')
            cls, _ver = policy.resolve_class(model, fname, company_id,
                                             observed=observed_fields)
            if (cls == REDACTED_FULL and observed_fields
                    and model in _COMMISSION_MODELS
                    and fname in _COMMISSION_PERCENT_FIELDS):
                # Value-dependent rule: percentage at/below the per-company
                # threshold is not confidential (baseline threshold = 0.0).
                threshold = policy.commission_threshold(env, company_id) or 0.0
                numeric = self._numeric(new_raw)
                if numeric is not None and numeric <= threshold:
                    cls = NOT_REDACTED
            old_v, old_r, old_s = self._redact_value(cls, old_raw, secret_patterns)
            new_v, new_r, new_s = self._redact_value(cls, new_raw, secret_patterns)
            row_redacted = old_r or new_r
            row_secret = old_s or new_s
            child_rows.append({
                'field_name': fname[:128],
                'field_label': (label or fname)[:256],
                'old_value': self._textify(old_v),
                'new_value': self._textify(new_v),
                'redacted': row_redacted,
                'secret_detected': row_secret,
            })
            old_map[fname] = old_v
            new_map[fname] = new_v
            redaction_applied = redaction_applied or row_redacted
            secret_detected = secret_detected or row_secret

        # -- display-name policy (P0-11) ------------------------------------
        display_hit = False
        if res_display_name is not None:
            if observed_fields and policy.is_pii_model(model):
                res_display_name = '[REDACTED-PII] %s #%s' % (model, res_id)
            else:
                res_display_name, display_hit = _mask_secrets(
                    res_display_name, secret_patterns)
            res_display_name = str(res_display_name)[:256] if res_display_name else False
        redaction_applied = redaction_applied or display_hit or reason_secret
        secret_detected = secret_detected or reason_secret

        # -- chain capture (same tx; redacted values hashed) [C1][C9] -------
        chain_row = CriticalAuditChain._bootstrap(env, tenant_uuid, company_id)
        chain_no = chain_row['last_chain_no'] + 1
        prev_hash = chain_row['last_hash'] or _GENESIS_HASH
        timestamp = fields.Datetime.now()
        payload = json.dumps(_payload_dict(
            tier=tier, operation=operation, model=model, res_id=res_id,
            tenant_uuid=tenant_uuid, company_id=company_id, chain_no=chain_no,
            timestamp=timestamp.isoformat(), reason=reason_sanitized or '',
            old_value=old_map, new_value=new_map, field_changes=child_rows,
            policy_version=policy_version, redaction_applied=redaction_applied,
            source=source, correlation_uuid=correlation_uuid,
            schema_version=_SCHEMA_VERSION,
        ), sort_keys=True, separators=(',', ':'))
        token_hash = row_hash(prev_hash, payload)

        event_vals = {
            'tier': tier,
            'operation': operation,
            'operation_label': (operation_label or '')[:256],
            'model': model,
            'res_id': res_id,
            'res_display_name': res_display_name,
            'user_id': self.env.user.id or SUPERUSER_ID,
            'tenant_uuid': tenant_uuid,
            'company_id': company_id,
            'timestamp': timestamp,
            'correlation_uuid': correlation_uuid,
            'request_id': request_id,
            'reason': reason_sanitized,
            'reason_secret_detected': reason_secret,
            'secret_pattern_detected': secret_detected,
            'old_value': old_map,
            'new_value': new_map,
            'field_changes': [(0, 0, row) for row in child_rows],
            'chain_no': chain_no,
            'prev_hash': prev_hash,
            'row_hash': token_hash,
            # Persist the exact bytes that were hashed, so verification does
            # not have to reconstruct them (see canonical_payload help).
            'canonical_payload': payload,
            'policy_version': policy_version,
            'source': source,
            'redaction_applied': redaction_applied,
            'schema_version': _SCHEMA_VERSION,
        }
        event = env['sgc.critical.audit.event'].create(
            [event_vals], _sgc_internal_token=SGC_AUDIT_INTERNAL_TOKEN)
        # Advance the head in the same transaction — fail-closed on collision.
        CriticalAuditChain.advance(env, tenant_uuid, company_id, chain_no, token_hash)
        dup_bucket[dup_key] = event.id
        return event.id

    def capture_override_change(self, override=None, operation='create',
                                old_values=None, new_values=None):
        """Audit a redaction-override change (event operation per §11).

        Override metadata (company/model/field/class) is policy data, not a
        critical business field: stored raw (observed_fields=False).
        """
        if not override:
            return False
        keys = sorted(set(list((old_values or {}).keys()) + list((new_values or {}).keys())))
        changes = [{'field_name': key,
                    'old_value': (old_values or {}).get(key),
                    'new_value': (new_values or {}).get(key)}
                   for key in keys]
        labels = {'create': 'Redaction override created',
                  'write': 'Redaction override updated',
                  'unlink': 'Redaction override deleted'}
        return self.capture_event(
            tier='2',
            operation='redaction_override_change',
            operation_label=labels.get(operation, 'Redaction override changed'),
            model=override._name,
            res_id=override.id,
            res_display_name=override.field_name,
            field_changes=changes,
            source='ui',
            observed_fields=False,
        )

    # ---------------------------------------------------------------- helpers
    def _sanitize_request_id(self, request_id):
        if not request_id:
            return None
        policy = self._audit_env['sgc.critical.audit.redaction.policy']
        request_id = policy.control_char_re().sub('', str(request_id)).strip()
        return request_id[:128] or None

    def _redact_value(self, cls, value, secret_patterns):
        """Apply one redaction class to a single value.

        Returns (stored_value, redacted, secret_detected).  REDACTED_FULL
        stores null (P0-10); REDACTED_PARTIAL keeps the last 4 chars; any
        stored value is still secret-scanned [C5].
        """
        if value is None:
            return None, False, False
        # D12-MARKER: an explicit marker instead of null, so a redacted field
        # is visible in the stored payload and the shape is stable (a string)
        # rather than a null that a reader cannot tell from 'no value'.
        if cls == REDACTED_FULL:
            return REDACTED_FIELD_MARKER, True, False
        if cls == REDACTED_PARTIAL:
            text = str(value)
            return ('****' + text[-4:]) if len(text) > 4 else '****', True, False
        masked, hit = _mask_secrets(value, secret_patterns)
        if hit:
            return masked, True, True
        return value, False, False

    @staticmethod
    def _textify(value):
        """Child-column value: strings verbatim, primitives as compact JSON."""
        if value is None:
            return None
        if isinstance(value, str):
            return value
        return json.dumps(value, sort_keys=True, ensure_ascii=False)

    @staticmethod
    def _numeric(value):
        """Best-effort numeric extraction for the commission rule."""
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value)
            except (TypeError, ValueError):
                return None
        return None