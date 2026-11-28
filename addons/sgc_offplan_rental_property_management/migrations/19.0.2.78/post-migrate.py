# -*- coding: utf-8 -*-
"""19.0.2.78 — Accounting linkage reconciliation backfill.

Two backfills in one migration:

  A. rent.invoice.payment_state — copies payment_state from the linked
    account.move so historical rent invoices reflect real payment activity.

  B. account.move.sold_id / sold_property_id / project_id — reconnects
    posted customer invoices to their sale_contract and property.unit via
    the escrow.allocation register.  226 allocations already pin a
    contract_id and unit_id; the invoices lost that link during import.
    This migration restores it so the escrow reconciliation engine
    (_compute_ledger_totals, _compute_reconciliation) can find the
    invoices on day one.

Matching strategy for (B):
  1. OC-ref grouping: invoices sharing OC/YYYY/NNNN in their ref field
     belong to one contract.  The highest-amount non-fee invoice in each
     group (the booking/10% installment) is amount-matched against
     sale.contract.installment amounts to pick the contract when the
     buyer has more than one allocation in the same project.
  2. Direct partner + project-suffix → single escrow allocation.
  3. Amount-match to any installment as a last resort.

Idempotent: every UPDATE is guarded by IS DISTINCT FROM / IS NULL.
"""
import logging
import re

_logger = logging.getLogger(__name__)

# suffix extracted from invoice name "[PBR]" → property_project.code values
SUFFIX_TO_PROJ_CODES = {
    'PRES': ['RES'],
    'PBR': ['BR1', 'BR2'],
    'PRED': ['BR1'],
}
AMOUNT_TOLERANCE = 0.5  # AED


def _extract_suffix(text):
    if not text:
        return None
    m = re.search(r'\[([A-Z]{3,5})\]', text)
    return m.group(1) if m else None


def _extract_oc_ref(text):
    if not text:
        return None
    m = re.search(r'OC/(\d{4})/(\d+)', text)
    return f"OC/{m.group(1)}/{m.group(2)}" if m else None


def _is_fee_invoice(ref):
    if not ref:
        return False
    ref_lower = ref.lower()
    return any(kw in ref_lower for kw in (
        'admin fee', 'dld', 'oqood charges', 'registration fee',
        'transfer fee', 'title deed', 'stamp duty', 'reservation fee',
    ))


def _migrate_payment_state(cr):
    """A. Backfill rent.invoice.payment_state from linked account.move."""
    cr.execute("""
        SELECT ri.id, ri.invoice_id, ri.rent_invoice_id
        FROM rent_invoice ri
        WHERE ri.invoice_id IS NOT NULL
           OR ri.rent_invoice_id IS NOT NULL
    """)
    rows = cr.fetchall()
    if not rows:
        _logger.info('19.0.2.78 (A): no rent invoices with linked moves; backfill skipped')
        return

    updated = 0
    for ri_id, invoice_id, rent_invoice_id in rows:
        move_id = invoice_id or rent_invoice_id
        cr.execute(
            "SELECT payment_state FROM account_move WHERE id = %s", (move_id,))
        result = cr.fetchone()
        if result:
            payment_state = result[0] or 'not_paid'
            cr.execute(
                "UPDATE rent_invoice SET payment_state = %s WHERE id = %s",
                (payment_state, ri_id))
            updated += 1

    _logger.info('19.0.2.78 (A): backfilled payment_state for %s rent invoice(s)', updated)


def _load_escrow_allocations(cr):
    """Load escrow allocations as dict[(partner_id, proj_code)] -> list of dicts."""
    # Multi-tenant guard (2026-10-27): the Layer 3 tenant template ships
    # WITHOUT sgc_escrow, so escrow_allocation may not exist in this tenant.
    # Skip the escrow backfill instead of crashing the whole migration.
    cr.execute("SELECT to_regclass('public.escrow_allocation')")
    if not cr.fetchone()[0]:
        return {}
    cr.execute("""
        SELECT ea.partner_id, ea.project_id, ea.contract_id, ea.unit_id,
               pp.code AS proj_code
        FROM escrow_allocation ea
        JOIN property_project pp ON pp.id = ea.project_id
        WHERE ea.contract_id IS NOT NULL
          AND ea.active = true
    """)
    alloc_by_partner_proj = {}
    for partner_id, project_id, contract_id, unit_id, proj_code in cr.fetchall():
        alloc_by_partner_proj.setdefault(
            (partner_id, proj_code), []).append({
                'project_id': project_id,
                'contract_id': contract_id,
                'unit_id': unit_id,
            })
    return alloc_by_partner_proj


def _load_installments(cr):
    """Load installments keyed by contract_id; also a set of amounts per contract."""
    cr.execute("""
        SELECT i.id, i.contract_id, i.name, i.sequence, i.amount, i.due_date
        FROM sale_contract_installment i
        JOIN sale_contract sc ON sc.id = i.contract_id
        WHERE sc.state = 'signed'
    """)
    inst_by_contract = {}
    amounts_by_contract = {}
    for inst_id, contract_id, name, seq, amount, due_date in cr.fetchall():
        inst = dict(id=inst_id, name=name, seq=seq,
                    amount=float(amount), due_date=due_date)
        inst_by_contract.setdefault(contract_id, []).append(inst)
        amounts_by_contract.setdefault(contract_id, set()).add(float(amount))
    return inst_by_contract, amounts_by_contract


def _migrate_contract_linkage(cr):
    """B. Backfill sold_id / sold_property_id / project_id on account.move."""
    alloc_by_partner_proj = _load_escrow_allocations(cr)
    inst_by_contract, amounts_by_contract = _load_installments(cr)

    _logger.info(
        '19.0.2.78 (B): loaded escrow allocations for %d partner+project combos, '
        '%d contracts with installments',
        len(alloc_by_partner_proj), len(inst_by_contract))

    # --- Load all posted out_invoices that are still unlinked ---
    cr.execute("""
        SELECT m.id, m.name, m.ref, m.partner_id, m.amount_total,
               m.invoice_date
        FROM account_move m
        WHERE m.move_type = 'out_invoice'
           AND m.state = 'posted'
           AND m.sold_id IS NULL
        ORDER BY m.partner_id, m.id
    """)
    moves = []
    amount_by_move = {}
    for move_id, name, ref, partner_id, amount, inv_date in cr.fetchall():
        mv = dict(id=move_id, name=name, ref=ref or '',
                  partner_id=partner_id, amount=float(amount), date=inv_date)
        moves.append(mv)
        amount_by_move[move_id] = float(amount)

    _logger.info('19.0.2.78 (B): %d unlinked posted out_invoices', len(moves))

    # --- Build OC-ref groups ---
    oc_groups = {}
    for mv in moves:
        oc = _extract_oc_ref(mv['ref'])
        if oc:
            key = (mv['partner_id'], oc)
            oc_groups.setdefault(key, []).append(mv)

    backfill = {}  # move_id -> dict(sold_id, sold_property_id, project_id)
    stats = dict(oc_single=0, oc_disambig=0, direct=0, amount_fallback=0,
                 fee=0, unmatched=0, skipped=0)

    # --- Phase 1: OC-ref grouping ---
    for (partner_id, oc_ref), group in oc_groups.items():
        suffix = None
        for mv in group:
            suffix = _extract_suffix(mv['name'])
            if not suffix:
                suffix = _extract_suffix(mv['ref'])
            if suffix:
                break

        proj_codes = SUFFIX_TO_PROJ_CODES.get(suffix, []) if suffix else []
        if not proj_codes:
            stats['skipped'] += len(group)
            continue

        candidates = []
        for pc in proj_codes:
            key = (partner_id, pc)
            candidates.extend(alloc_by_partner_proj.get(key, []))

        if not candidates:
            stats['unmatched'] += len(group)
            continue

        if len(candidates) == 1:
            a = candidates[0]
            for mv in group:
                backfill[mv['id']] = dict(
                    sold_id=a['contract_id'],
                    sold_property_id=a['unit_id'],
                    project_id=a['project_id'])
            stats['oc_single'] += len(group)
            stats['fee'] += sum(1 for mv in group if _is_fee_invoice(mv['ref']))
        else:
            # Disambiguate by amount: highest non-fee invoice = booking installment
            non_fee = [mv for mv in group if not _is_fee_invoice(mv['ref'])]
            fee_list = [mv for mv in group if _is_fee_invoice(mv['ref'])]

            matched_alloc = None
            matched_inst = None
            if non_fee:
                highest = max(non_fee, key=lambda x: x['amount'])
                for a in candidates:
                    inst_amounts = amounts_by_contract.get(a['contract_id'], set())
                    for amt in inst_amounts:
                        if abs(amt - highest['amount']) < AMOUNT_TOLERANCE:
                            matched_alloc = a
                            for inst in inst_by_contract.get(a['contract_id'], []):
                                if abs(inst['amount'] - highest['amount']) < AMOUNT_TOLERANCE:
                                    matched_inst = inst
                                    break
                            break
                    if matched_alloc:
                        break

            if matched_alloc:
                for mv in group:
                    backfill[mv['id']] = dict(
                        sold_id=matched_alloc['contract_id'],
                        sold_property_id=matched_alloc['unit_id'],
                        project_id=matched_alloc['project_id'])
                stats['oc_disambig'] += len(group)
                stats['fee'] += len(fee_list)
            else:
                for mv in non_fee:
                    for a in candidates:
                        inst_amounts = amounts_by_contract.get(a['contract_id'], set())
                        for amt in inst_amounts:
                            if abs(amt - mv['amount']) < AMOUNT_TOLERANCE:
                                backfill[mv['id']] = dict(
                                    sold_id=a['contract_id'],
                                    sold_property_id=a['unit_id'],
                                    project_id=a['project_id'])
                                break
                        if mv['id'] in backfill:
                            break
                    if mv['id'] not in backfill:
                        stats['unmatched'] += 1

    # --- Phase 2: Non-OC invoices ---
    for mv in moves:
        if mv['id'] in backfill:
            continue

        suffix = _extract_suffix(mv['name']) or _extract_suffix(mv['ref'])
        if not suffix:
            stats['unmatched'] += 1
            continue

        proj_codes = SUFFIX_TO_PROJ_CODES.get(suffix, [])
        if not proj_codes:
            stats['skipped'] += 1
            continue

        candidates = []
        for pc in proj_codes:
            key = (mv['partner_id'], pc)
            candidates.extend(alloc_by_partner_proj.get(key, []))

        if len(candidates) == 1:
            a = candidates[0]
            backfill[mv['id']] = dict(
                sold_id=a['contract_id'],
                sold_property_id=a['unit_id'],
                project_id=a['project_id'])
            stats['direct'] += 1
        elif len(candidates) > 1:
            for a in candidates:
                inst_amounts = amounts_by_contract.get(a['contract_id'], set())
                for amt in inst_amounts:
                    if abs(amt - mv['amount']) < AMOUNT_TOLERANCE:
                        backfill[mv['id']] = dict(
                            sold_id=a['contract_id'],
                            sold_property_id=a['unit_id'],
                            project_id=a['project_id'])
                        stats['amount_fallback'] += 1
                        break
                if mv['id'] in backfill:
                    break

    matched_count = len(backfill)
    unmatched = len(moves) - matched_count
    _logger.info(
        '19.0.2.78 (B): %d matched / %d unmatched / %d skipped',
        matched_count, unmatched, stats['skipped'])
    _logger.info(
        '19.0.2.78 (B): detail — OC-single=%d OC-disambig=%d direct=%d '
        'amount_fallback=%d fee=%d',
        stats['oc_single'], stats['oc_disambig'], stats['direct'],
        stats['amount_fallback'], stats['fee'])

    # --- Write sold_id / sold_property_id / project_id to account_move ---
    written = 0
    for move_id, bf in backfill.items():
        cr.execute("""
            UPDATE account_move
            SET sold_id = %s,
                sold_property_id = %s,
                project_id = %s
            WHERE id = %s
              AND (sold_id IS DISTINCT FROM %s
                   OR sold_property_id IS DISTINCT FROM %s
                   OR project_id IS DISTINCT FROM %s)
        """, (bf['sold_id'], bf['sold_property_id'], bf['project_id'],
              move_id, bf['sold_id'], bf['sold_property_id'], bf['project_id']))
        if cr.rowcount:
            written += 1

    _logger.info('19.0.2.78 (B): wrote %s account_move updates', written)

    # --- Link installments to invoices by amount match ---
    linked = 0
    for move_id, bf in backfill.items():
        if not bf['sold_id']:
            continue
        inv_amount = amount_by_move.get(move_id, 0)
        insts = inst_by_contract.get(bf['sold_id'], [])
        for inst in insts:
            if abs(inst['amount'] - inv_amount) < AMOUNT_TOLERANCE:
                cr.execute("""
                    UPDATE sale_contract_installment
                    SET invoice_id = %s
                    WHERE id = %s
                      AND (invoice_id IS NULL OR invoice_id != %s)
                """, (move_id, inst['id'], move_id))
                if cr.rowcount:
                    linked += 1
                break

    _logger.info('19.0.2.78 (B): linked %s installment→invoice pairs', linked)
    cr.commit()


def migrate(cr, version):
    _logger.info('19.0.2.78 migration started')
    _migrate_payment_state(cr)
    _migrate_contract_linkage(cr)
    _logger.info('19.0.2.78 migration completed')
