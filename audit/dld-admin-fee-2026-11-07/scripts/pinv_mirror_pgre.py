# Odoo shell, CLONE first. Brings PARK INV PROPERTIES customer invoices in line with PGRE (read 8 Nov 2026).
# Evidence: audit/dld-admin-fee-2026-11-07/pinv_odoo_vs_pgre_20261108.csv, evidence/pgre_pinv_34_detail_20261108.json
#   MATCH=named   -> each 2025 GJ receipt pays the invoice PGRE links it to (its own ref); default
#   MATCH=unmatch -> receipts left unmatched, exactly as PGRE shows them (invoices "not paid")
#   X_COMMIT=1    -> commit; otherwise roll back. Prints a JSON state line for the per-invoice check.
import json, os
from odoo.addons.sgc_pgre_sync.services.pgre_remote import PgreRemote
from odoo.addons.sgc_pgre_sync.services.applier import PgreApplier
from odoo.addons.sgc_pgre_sync.services import specs

MATCH = os.environ.get('MATCH', 'named')
Move, Line, Partial = env['account.move'], env['account.move.line'], env['account.partial.reconcile']
co = env['res.company'].search([('name', '=', 'PARK INV PROPERTIES LLC')])
assert len(co) == 1
env = env(context=dict(env.context, allowed_company_ids=[co.id]))
Move, Line, Partial = env['account.move'], env['account.move.line'], env['account.partial.reconcile']
log = []


def inv(name):
    m = Move.search([('company_id', '=', co.id), ('move_type', '=', 'out_invoice'), ('name', 'in', (name, name + ' [PINV]'))])
    assert len(m) == 1, (name, m.mapped('name'))
    return m


def entry(name):
    m = Move.search([('company_id', '=', co.id), ('state', '=', 'posted'), ('name', 'in', (name, name + ' [PINV]'))])
    assert len(m) == 1, (name, m.mapped('name'))
    return m


def term(m):
    return m.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable' and l.debit)


def credit(m, account=None):
    return m.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable' and l.credit
                               and (not account or l.account_id == account))


def set_lines(m, name, price, tax=None):
    pl = m.invoice_line_ids
    assert len(pl) == 1, (m.name, len(pl))
    vals = {'name': name, 'price_unit': price}
    if tax is not None:
        vals['tax_ids'] = [(6, 0, tax.ids)]
    m.write({'invoice_line_ids': [(1, pl.id, vals)]})


tax5 = env['account.tax'].search([('company_id', '=', co.id), ('name', '=', '5% DU PINV'), ('type_tax_use', '=', 'sale')])
assert len(tax5) == 1
gj = inv('INV/2025/00001').partner_id.commercial_partner_id

# 1. Cancelled in PGRE (unpaid in Odoo too).
for n in ('INV/2026/00035', 'INV/2026/00036', 'INV/2026/00037', 'INV/2026/00038'):
    m = inv(n); assert m.payment_state == 'not_paid', n
    m.button_draft(); m.button_cancel(); log.append('%s cancelled' % n)

# 2. Draft in PGRE. 00047 also takes PGRE's corrected line (unit 201, 12%% of 870,000).
for n in ('INV/2026/00047', 'INV/2026/00056', 'INV/2026/00066', 'INV/2026/00075'):
    m = inv(n); assert m.payment_state == 'not_paid', n
    m.button_draft(); log.append('%s back to draft' % n)
set_lines(inv('INV/2026/00047'), 'Commission for Unit 201 at the rate of 12%sold at  870,000.00', 104400.0)

# 3. 00061: PGRE re-issued it for unit 210 (Odoo still holds the unit 401 version).
m = inv('INV/2026/00061'); assert m.payment_state == 'not_paid'
m.button_draft(); set_lines(m, 'Commission for Unit 210 at the rate of 12%sold at  564,061.00/-', 67687.32); m.action_post()
log.append('INV/2026/00061 -> unit 210, %s' % m.amount_total)

# 4. 00045: PGRE bills it to GJ with 5% VAT, on Profit Share Receivable.
psr = term(inv('INV/2026/00044')).account_id
m = inv('INV/2026/00045'); assert m.payment_state == 'not_paid'
m.button_draft(); set_lines(m, m.invoice_line_ids.name, 5296273.0, tax5)
term(m).account_id = psr
m.action_post()
assert term(m).account_id == psr, term(m).account_id.name
log.append('INV/2026/00045 -> net %s vat %s total %s on %s' % (m.amount_untaxed, m.amount_tax, m.amount_total, psr.name))

# 5. 00021: PGRE moved the 282,466 deposit line to its own invoice (Odoo already has it: 00078, bound to PGRE 00080).
#    Re-match as PGRE: MISC/2026/02/0003 + MISC/2026/03/0002 + PBNK8/2026/00009 + 86,026.75 of PBNK8/2026/00007.
i21 = inv('INV/2026/00021')
r21 = [entry(n) for n in ('MISC/2026/02/0003', 'MISC/2026/03/0002', 'PBNK8/2026/00009', 'PBNK8/2026/00007')]
i21.button_draft()
dep = i21.invoice_line_ids.filtered(lambda l: l.account_id.name == 'Deposit - Token Money')
assert len(dep) == 1 and dep.price_subtotal == 282466.0
i21.write({'invoice_line_ids': [(2, dep.id)]}); i21.action_post()
lines = term(i21) | Line.concat(*[credit(r, psr) for r in r21])
lines.filtered(lambda l: not l.reconciled).reconcile()
log.append('INV/2026/00021 -> total %s residual %s' % (i21.amount_total, i21.amount_residual))

# 6. 00044: paid in PGRE by the two 184,852 PDC cheques (ChqR/2026/09/0006) + 0.25 of PBNK8/2026/00007.
i44, chq, p7 = inv('INV/2026/00044'), entry('ChqR/2026/09/0006'), entry('PBNK8/2026/00007')
cl = credit(chq, psr)
assert len(cl) == 2 and set(cl.mapped('credit')) == {184852.0}, cl.mapped('credit')
cl.filtered(lambda l: not l.partner_id).write({'partner_id': gj.id})
(term(i44) | cl).reconcile()
p7c = credit(p7, psr)
Partial.create({'debit_move_id': term(i44).id, 'credit_move_id': p7c.id, 'amount': 0.25,
                'debit_amount_currency': 0.25, 'credit_amount_currency': 0.25})
log.append('INV/2026/00044 -> residual %s; PBNK8/2026/00007 open %s' % (i44.amount_residual, p7c.amount_residual))

# 7. 2025 GJ commission receipts: Odoo cascaded them FIFO. PGRE links each receipt to the invoice in its ref.
rec_names = ['PBNK8/2025/%05d' % i for i in range(48, 67)] + ['PBNK8/2026/00006']
recs = Move.browse([entry(n).id for n in rec_names]).sorted(lambda r: (r.date, r.name))
rl = Line.concat(*[credit(r) for r in recs])
touched = rl.matched_debit_ids.debit_move_id.move_id
rl.remove_move_reconcile()
if MATCH == 'named':
    for r in recs:
        target = inv(r.ref.replace('[PINV]', '').split('|')[0].strip())
        if target.amount_residual <= 0:
            log.append('SKIP %s: %s already settled' % (r.name, target.name)); continue
        (term(target) | credit(r)).reconcile()
log.append('receipts %s, MATCH=%s, invoices touched: %s' % (len(recs), MATCH, ', '.join(sorted(touched.mapped('name')))))

# 8. PGRE 00078/00079 (AIWA, PGV commission) were parked by the sync: no 'PGV Commission Revenue' in this chart.
if not env['account.account'].search([('company_ids', 'in', co.id), ('name', '=', 'PGV Commission Revenue')]):
    env['account.account'].create({'name': 'PGV Commission Revenue', 'code': '500021', 'account_type': 'income', 'company_ids': [(6, 0, co.ids)]})
    log.append('account PGV Commission Revenue 500021 created')
remote = PgreRemote.from_env(env); remote.authenticate()
rows = remote.search_read('account.move', [('id', 'in', [35605, 35607])] + specs.source_domain('account.move'),
                          specs.source_fields('account.move'), order=specs.source_order('account.move'),
                          context=specs.source_context('account.move'))
log.append('AIWA sync: %s' % PgreApplier(env, remote, dry_run=False).apply_records('account.move', rows))
b = env['pgre.sync.binding'].search([('model', '=', 'account.move'), ('pgre_id', 'in', [35605, 35607])])
for m in Move.browse(b.mapped('vps_id')):
    log.append('  AIWA %s %s net %s vat %s %s' % (m.name, m.state, m.amount_untaxed, m.amount_tax, m.invoice_line_ids.account_id.name))

for x in log: print(x)
state = {(m.name or '#%s' % m.id).replace(' [PINV]', ''): [m.state, m.amount_untaxed, m.amount_tax, m.payment_state, m.amount_residual, m.partner_id.name]
         for m in Move.search([('company_id', '=', co.id), ('move_type', 'in', ('out_invoice', 'out_refund'))])}
print('STATE ' + json.dumps(state))
if os.environ.get('X_COMMIT') == '1':
    env.cr.commit(); print('COMMITTED')
else:
    env.cr.rollback(); print('ROLLED BACK')
