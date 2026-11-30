# Intercompany evidence-backed fixes. Run in `odoo shell`; APPLY=1 commits, otherwise rolls back.
import os, re
from markupsafe import Markup

APPLY = os.environ.get('APPLY') == '1'
PINV, PRY = env['res.company'].browse(68), env['res.company'].browse(1)
COMMISSION_RECV = env['account.account'].browse(2128)
Doc, Move = env['intercompany.document'], env['account.move']
handler = env['eh.account.dynamic.report.handler.intercompany_status'].with_context(allowed_company_ids=[68, 1, 65, 66])


def gl_diff():
    res = handler.compute(dict(handler.build_default_options(), company_ids=[68, 1]))
    return res['totals']['gl_difference']


print('R before gl_difference', gl_diff())

# A. The 258 disputed documents: the PGRE receipt is already reconciled with an invoice of its own
#    company, never with the Park Residency invoice the document names -> not intercompany.
archived = skipped = 0
for doc in Doc.search([('agreement_state', '=', 'disputed'), ('origin_move_id', '=', False),
                       ('counterpart_move_id', '=', False)]):
    receipt = Move.search([('name', '=', doc.origin_reference), ('company_id', '=', doc.company_id.id),
                           ('state', '=', 'posted')], limit=1)
    recv = receipt.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable')
    invoices = (recv.matched_debit_ids.debit_move_id | recv.matched_credit_ids.credit_move_id).move_id
    own = invoices.filtered(lambda m: m.company_id == doc.company_id)
    if not own or doc.counterpart_reference in invoices.mapped('name'):
        skipped += 1
        continue
    doc.message_post(body=Markup(
        "Closed as not intercompany: receipt %s is already reconciled in %s with %s, "
        "not with %s.") % (receipt.name, doc.company_id.name, ', '.join(own.mapped('name')),
                           doc.counterpart_reference))
    doc.active = False
    archived += 1
print('R A archived', archived, 'skipped', skipped)

# B. PINV commission invoices to PRY <-> PRY bills from PINV: one-to-one on amount, unit number breaks ties.
unit = lambda text: (re.search(r'Unit\s+(\S+)', text or '') or [None, None])[1]
invoices = Move.search([('company_id', '=', 68), ('partner_id', '=', 1), ('move_type', '=', 'out_invoice'),
                        ('state', '=', 'posted')], order='date, name')
bills = Move.search([('company_id', '=', 1), ('partner_id', '=', 1636), ('move_type', '=', 'in_invoice'),
                     ('state', '=', 'posted')], order='date, name')
linked = Doc.with_context(active_test=False).search([]).mapped('origin_move_id') | \
         Doc.with_context(active_test=False).search([]).mapped('counterpart_move_id')
free = list(bills - linked)
created = Doc
for inv in invoices - linked:
    inv_unit = unit(' '.join(inv.invoice_line_ids.mapped('name')))
    same = [b for b in free if inv.currency_id.is_zero(b.amount_total - inv.amount_total)]
    match = [b for b in same if unit(b.ref) == inv_unit] or (same if len(same) == 1 else [])
    if len(match) != 1:
        print('R B no single bill for', inv.name, inv.amount_total, 'candidates', len(same))
        continue
    bill = match[0]
    free.remove(bill)
    doc = Doc.create({
        'group_id': 1, 'company_id': 68, 'counterpart_company_id': 1,
        'origin_partner_id': 1, 'counterpart_partner_id': 1636, 'transaction_type_id': 1,
        'date': inv.invoice_date or inv.date, 'amount_untaxed': inv.amount_untaxed,
        'amount_tax': inv.amount_tax, 'amount_total': inv.amount_total,
        'origin_move_id': inv.id, 'counterpart_move_id': bill.id,
        'origin_reference': inv.name, 'counterpart_reference': bill.name,
        'agreement_state': 'both_posted',
    })
    doc._check_agreement()
    created |= doc
print('R B created', len(created), 'states', sorted(set(created.mapped('agreement_state'))),
      'bills left', [b.name for b in free])

# C. INV/2026/00081: receivable on Accounts Receivable (102011); the other 31 PINV->PRY invoices use
#    Commission Receivable (120006), the group's intercompany receivable.
inv81 = Move.search([('company_id', '=', 68), ('name', '=like', 'INV/2026/00081%')])
line = inv81.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable')
if inv81.payment_state == 'not_paid' and line.account_id != COMMISSION_RECV:
    name = inv81.name
    inv81.button_draft()
    line.with_context(check_move_validity=False).account_id = COMMISSION_RECV
    inv81.action_post()
    line = inv81.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable')
    print('R C', inv81.name, 'same name', inv81.name == name, 'state', inv81.state,
          'account', line.account_id.code, line.account_id.name)

env.flush_all()
print('R after gl_difference', gl_diff())
if APPLY:
    env.cr.commit()
    print('R COMMITTED')
else:
    env.cr.rollback()
    print('R rolled back')
