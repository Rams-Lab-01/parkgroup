# Odoo shell, CLONE first. Follow-up to pinv_mirror_pgre.py (owner, 8 Nov 2026: PGRE is the reference, not the truth).
#  1. repost the 4 PRY commission invoices PGRE holds in draft (SPA signed, exactly 12% of the contract price)
#  2. issue the missing unit 401 commission (SC/2026/00438, 12% of 980,974.48), dated today
#  3. match the open 282,466 of PBNK8/2026/00007 ("Profit Share & TM") to the token-money invoice 00078
# X_COMMIT=1 commits; otherwise rolls back.
import os
from odoo import fields

co = env['res.company'].search([('name', '=', 'PARK INV PROPERTIES LLC')]); assert len(co) == 1
env = env(context=dict(env.context, allowed_company_ids=[co.id]))
Move = env['account.move']


def one(name, **kw):
    m = Move.search([('company_id', '=', co.id), ('name', 'in', (name, name + ' [PINV]'))] + [(k, '=', v) for k, v in kw.items()])
    assert len(m) == 1, (name, m.mapped('name'))
    return m


def rec(m, side):
    return m.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable' and l[side] and not l.reconciled)


Contract = env['sale.contract']
# 1. drafts back to posted, each re-checked against its contract first
for n, unit in (('INV/2026/00047', '201'), ('INV/2026/00056', '309'), ('INV/2026/00066', '508'), ('INV/2026/00075', '519')):
    m = one(n, move_type='out_invoice')
    c = Contract.search([('property_id.name', '=like', 'Park Residency - %' + unit), ('state', '=', 'spa_signed')])
    assert m.state == 'draft' and len(c) == 1 and abs(m.amount_untaxed - round(c.sale_price * 0.12, 2)) < 0.05, (n, m.state, len(c))
    m.action_post(); print('%s posted: unit %s, %s + VAT %s (SPA %s)' % (m.name, unit, m.amount_untaxed, m.amount_tax, c.name))

# 2. unit 401: same shape as its neighbour 00062 (unit 402), no unit/contract link like the rest of the batch
c401 = Contract.search([('property_id.name', '=', 'Park Residency - 1 Bedroom 401'), ('state', '=', 'spa_signed')]); assert len(c401) == 1
ref = one('INV/2026/00062', move_type='out_invoice')
dup = Move.search([('company_id', '=', co.id), ('move_type', '=', 'out_invoice'), ('state', '!=', 'cancel'),
                   ('invoice_line_ids.name', 'ilike', 'Unit 401 ')])
assert not dup, dup.mapped('name')
amount = round(c401.sale_price * 0.12, 2)
new = Move.create({
    'move_type': 'out_invoice', 'company_id': co.id, 'partner_id': ref.partner_id.id, 'journal_id': ref.journal_id.id,
    'invoice_date': fields.Date.context_today(Move), 'ref': ref.ref,
    'invoice_line_ids': [(0, 0, {'name': 'Commission for Unit 401 at the Rate of 12%%sold at %s' % '{:,.2f}'.format(c401.sale_price),
                                 'quantity': 1, 'price_unit': amount, 'account_id': ref.invoice_line_ids.account_id.id,
                                 'tax_ids': [(6, 0, ref.invoice_line_ids.tax_ids.ids)]})]})
new.action_post()
print('%s issued: unit 401, %s + VAT %s = %s (%s, %s)' % (new.name, new.amount_untaxed, new.amount_tax, new.amount_total,
                                                          new.invoice_line_ids.account_id.name, new.invoice_line_ids.tax_ids.name))

# 3. the deposit (token money) invoice and the open part of the receipt that paid it
dep, p7 = one('INV/2026/00078', move_type='out_invoice'), one('PBNK8/2026/00007', state='posted')
d, r = rec(dep, 'debit'), rec(p7, 'credit')
assert len(d) == 1 and len(r) == 1 and abs(r.amount_residual + 282466.0) < 0.3, (len(d), len(r), r.amount_residual)
if d.account_id != r.account_id:
    print('NOT MATCHED: deposit invoice is on %s, receipt on %s' % (d.account_id.name, r.account_id.name))
else:
    (d | r).reconcile()
    print('%s %s residual %s; PBNK8/2026/00007 open %s' % (dep.name, dep.payment_state, dep.amount_residual, r.amount_residual))

if os.environ.get('X_COMMIT') == '1':
    env.cr.commit(); print('COMMITTED')
else:
    env.cr.rollback(); print('ROLLED BACK')
