# Mirror PGRE's PDC register (dp.pdc.batch / dp.pdc.cheque.line) into sgc.pdc.batch / sgc.pdc.cheque.
# odoo shell: COMMIT=1 ... odoo shell -d <db> < pdc_import.py      (needs /var/lib/odoo/pgre_pdc.json from pdc_fetch.py)
# Posts nothing: PGRE did the accounting and the sync mirrored it, so each cheque only links the mirrored
# payment and entries (pgre_sync_binding). Re-runnable: upsert on pgre_id. Rules:
#   cancelled in PGRE                                   -> not imported (fresh DB, keep it clean)
#   draft                                               -> draft
#   confirmed + due entry posted, or payment paid       -> cleared
#   confirmed + payment cancelled and no posted due     -> REVIEW, not imported (PGRE is reference, not truth)
#   confirmed otherwise                                 -> registered (in hand / issued)
# Prints counts and PGRE ids only - no names or amounts.
import collections
from odoo import fields
import json
import os

cr = env.cr
D = json.load(open('/var/lib/odoo/pgre_pdc.json'))
B = env['pgre.sync.binding'].sudo()


def bound(model, pgre_id):
    if not pgre_id:
        return env[model]
    b = B.search([('model', '=', model), ('pgre_id', '=', pgre_id), ('vps_id', '!=', 0)], limit=1)
    return env[model].sudo().browse(b.vps_id).exists() if b else env[model]


def by_name(model, name, extra=()):
    """Exact name, one match only (names must agree; never guess between two)."""
    if not name:
        return env[model]
    for op in ('=', '=ilike'):          # exact, then the same name in other letter case
        recs = env[model].sudo().search([('name', op, name.strip()), *extra], limit=2)
        if recs:
            return recs if len(recs) == 1 else env[model]   # two candidates: never guess
    return env[model]


def company_of(rec):
    return bound('res.company', rec['company_id']) or by_name('res.company', rec.get('company_name'))


def partner_of(rec, *mirrored):
    """Sync binding, else the partner on the mirrored payment / entry, else a unique exact name."""
    p = bound('res.partner', rec['partner_id'])
    for m in mirrored:
        p = p or m.partner_id.commercial_partner_id
    return p or by_name('res.partner', rec.get('partner_name'), (('parent_id', '=', False),))


cur = {c.name: c for c in env['res.currency'].with_context(active_test=False).search([])}
res = collections.Counter()
today = str(fields.Date.today())
review, unmatched, errors = [], [], []
Batch = env['sgc.pdc.batch'].sudo().with_context(tracking_disable=True, mail_create_nolog=True, sgc_pdc_import=True)
Cheque = env['sgc.pdc.cheque'].sudo().with_context(tracking_disable=True, mail_create_nolog=True, sgc_pdc_import=True)


def journal_for(company, j):
    if not j or j.get('type') not in ('bank', 'cash'):
        return env['account.journal']
    return env['account.journal'].sudo().search([('company_id', '=', company.id), ('name', '=', j['name']),
                                                 ('type', 'in', ('bank', 'cash'))], limit=1)


batches = {}
dead_batches = []
for b in D['batches']:
    if b['state'] == 'cancel':
        res['batch skipped (cancelled)'] += 1
        dead_batches.append(b['id'])
        continue
    company, partner = company_of(b), partner_of(b)
    if not company or not partner:
        unmatched.append(('batch', b['id'], 'company' if not company else 'partner'))
        continue
    vals = {'pgre_id': b['id'], 'direction': 'inbound' if b['payment_type'] == 'inbound' else 'outbound',
            'partner_id': partner.id, 'company_id': company.id,
            'currency_id': (cur.get(b['currency']) or company.currency_id).id,
            'journal_id': journal_for(company, b['journal']).id, 'memo': b['memo'] or False,
            'received_date': (b['create_date'] or '')[:10] or False, 'user_id': False}
    rec = Batch.search([('pgre_id', '=', b['id'])], limit=1)
    if rec:
        rec.write({k: v for k, v in vals.items() if k != 'name'})
        res['batch updated'] += 1
    else:
        rec = Batch.create(vals)
        res['batch created'] += 1
    batches[b['id']] = rec



def drop_mirror(pgre_id, why):
    """Fresh DB: a mirror PGRE no longer stands behind is deleted, not kept. Mirrors post nothing."""
    rec = Cheque.search([('pgre_id', '=', pgre_id)], limit=1)
    if not rec:
        return
    try:
        with cr.savepoint():
            rec.write({'state': 'cancelled'})
            rec.unlink()
        res['cheque deleted (%s)' % why] += 1
    except Exception as e:  # report, never half-write
        errors.append(('drop cheque', pgre_id, str(e).splitlines()[0][:120]))


def same_company(rec, company, label):
    if rec and rec.company_id != company:
        res['link dropped (%s in another company)' % label] += 1
        return rec.browse()
    return rec


for l in D['lines']:
    if l['state'] == 'cancel':
        res['cheque skipped (cancelled in PGRE)'] += 1
        drop_mirror(l['id'], 'cancelled in PGRE')
        continue
    cm, dm = l['confirm_move'] or {}, l['due_move'] or {}
    due_posted = dm.get('state') == 'posted'
    if l['state'] == 'draft':
        state = 'draft'
    elif due_posted or l['payment_state'] == 'paid':
        state = 'cleared'
    elif l['payment_state'] == 'canceled':
        review.append(l['id'])
        res['cheque REVIEW (payment cancelled in PGRE, not imported)'] += 1
        drop_mirror(l['id'], 'now under review')
        continue
    else:
        state = 'registered'
    payment = bound('account.payment', l['payment_id'])
    reg = bound('account.move', l['confirm_move_id'] and l['confirm_move_id'][0]) if cm.get('state') == 'posted' else env['account.move']
    clr = bound('account.move', l['due_move_id'] and l['due_move_id'][0]) if due_posted else env['account.move']
    company = company_of(l)
    partner = partner_of(l, payment, reg.line_ids.filtered('partner_id')[:1], clr.line_ids.filtered('partner_id')[:1])
    batch = batches.get(l['batch_id'])
    if not company or not partner:
        unmatched.append(('cheque', l['id'], 'company' if not company else 'partner'))
        continue
    bound_payment = bool(payment)
    payment = same_company(payment, company, 'payment')
    reg = same_company(reg, company, 'holding entry')
    clr = same_company(clr, company, 'clearing entry')
    if batch and batch.company_id != company:
        res['link dropped (batch in another company)'] += 1
        batch = None
    vals = {
        'pgre_id': l['id'], 'direction': 'inbound' if l['payment_type'] == 'inbound' else 'outbound',
        'partner_id': partner.id, 'company_id': company.id,
        'currency_id': (cur.get(l['currency']) or company.currency_id).id,
        'cheque_number': l['cheque_number'], 'bank_name': l['bank_name'] or False,
        'amount': l['amount'], 'cheque_date': l['due_date'],
        'received_date': cm.get('date') or (l['create_date'] or '')[:10] or False,
        'batch_id': batch.id if batch else False,
        'journal_id': batch.journal_id.id if batch else False,
        'payment_id': payment.id or False, 'register_move_id': reg.id or False, 'clear_move_id': clr.id or False,
        'state': state,
        'clear_date': (dm.get('date') if due_posted else l['due_date']) if state == 'cleared' else False,
        'memo': (batch.memo if batch else False) or False,
        'notes': 'PGRE account: %s' % l['account'] if l['account'] else False,
        'user_id': False,
    }
    if payment:     # the role is whatever ledger PGRE's payment booked
        vals['partner_type'] = payment.partner_type
    rec = Cheque.search([('pgre_id', '=', l['id'])], limit=1)
    try:
        with cr.savepoint():
            if rec:
                rec.write(vals)
                res['cheque updated'] += 1
            else:
                # No day-one flood: only a cheque still in hand and not yet due alerts when it matures.
                # Set on create only, so a re-run never re-arms or silences the cron.
                Cheque.create(dict(vals, upcoming_notified=True,
                                   matured_notified=state != 'registered' or str(l['due_date']) <= today))
                res['cheque created'] += 1
            res['state ' + state] += 1
            res['linked payment'] += bool(payment)
            res['linked holding entry'] += bool(reg)
            res['linked clearing entry'] += bool(clr)
            res['pgre entry not mirrored (confirm)'] += bool(cm.get('state') == 'posted' and not reg)
            res['pgre entry not mirrored (due)'] += bool(due_posted and not clr)
            res['pgre payment not mirrored'] += bool(l['payment_id'] and not bound_payment)
    except Exception as e:  # report, never half-write
        errors.append(('cheque', l['id'], str(e).splitlines()[0][:120]))

for bid in dead_batches:
    rec = Batch.search([('pgre_id', '=', bid)], limit=1)
    if rec and not rec.cheque_ids:
        try:
            with cr.savepoint():
                rec.unlink()
            res['batch deleted (cancelled in PGRE)'] += 1
        except Exception as e:  # report, never half-write
            errors.append(('drop batch', bid, str(e).splitlines()[0][:120]))
    elif rec:
        res['batch cancelled in PGRE but still has cheques (check by hand)'] += 1
live = {l['id'] for l in D['lines']}
gone = Cheque.search([('pgre_id', '>', 0), ('pgre_id', 'not in', list(live))])
for k, v in sorted(res.items()):
    print('RES', k, v)
print('RES REVIEW pgre line ids', sorted(review))
print('RES REVIEW no matching company/partner in Odoo (not imported)', unmatched)
print('RES REVIEW mirrored cheques no longer in PGRE (left as is, check by hand)', sorted(gone.mapped('pgre_id')))
print('RES ERRORS', errors)
print('RES totals: mirrored cheques', env['sgc.pdc.cheque'].search_count([('pgre_id', '>', 0)]),
      '| batches', env['sgc.pdc.batch'].search_count([('pgre_id', '>', 0)]))
if os.environ.get('COMMIT') == '1' and not errors:
    cr.commit(); print('RES COMMITTED')
else:
    cr.rollback(); print('RES ROLLED BACK')
