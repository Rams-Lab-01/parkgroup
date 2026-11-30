"""Read-only probe of how PGRE (Odoo 18) handles multi-company / intercompany. No writes (ro.call asserts)."""
import sys, json, collections
sys.path.insert(0, r'C:\Parkgroup Data\audit\pgre-funds-gsheet-2026-11-24\scripts')
import ro

out = {}
cos = ro.call('res.company', 'search_read', [], fields=['name', 'parent_id', 'partner_id', 'currency_id'])
out['companies'] = cos
ALL = [c['id'] for c in cos]
ctx = {'allowed_company_ids': ALL}

mods = ro.call('ir.module.module', 'search_read',
               ['|', '|', ('name', 'ilike', 'inter_company'), ('name', 'ilike', 'intercompany'), ('name', 'ilike', 'consolidation')],
               fields=['name', 'state'])
out['ic_modules'] = [m for m in mods if m['state'] == 'installed']
cf = ro.call('res.company', 'fields_get', attributes=['string', 'type'])
out['company_ic_fields'] = {k: v['string'] for k, v in cf.items() if 'inter' in k or 'rule_type' in k}
if out['company_ic_fields']:
    out['company_ic_values'] = ro.call('res.company', 'read', ALL, list(out['company_ic_fields']), context=ctx)

# intercompany-looking accounts
accs = ro.call('account.account', 'search_read',
               ['|', '|', '|', '|', ('name', 'ilike', 'inter'), ('name', 'ilike', 'IC3'), ('name', 'ilike', 'due to'),
                ('name', 'ilike', 'due from'), ('name', 'ilike', 'related part')],
               fields=['code', 'name', 'account_type', 'company_ids'], context=ctx)
out['ic_accounts'] = accs
acc_ids = [a['id'] for a in accs]
# balance by company x account x partner (posted)
g = ro.call('account.move.line', 'read_group',
            [('account_id', 'in', acc_ids), ('parent_state', '=', 'posted')],
            ['balance:sum', 'debit:sum', 'credit:sum'], ['company_id', 'account_id', 'partner_id'],
            lazy=False, context=ctx)
out['ic_balances'] = [{'company': r['company_id'][1] if r['company_id'] else None,
                       'account': r['account_id'][1] if r['account_id'] else None,
                       'partner': r['partner_id'][1] if r['partner_id'] else None,
                       'n': r['__count'], 'balance': round(r['balance'], 2)} for r in g]
# which journals post to IC accounts, and what the other legs are
gj = ro.call('account.move.line', 'read_group',
             [('account_id', 'in', acc_ids), ('parent_state', '=', 'posted')],
             ['balance:sum'], ['company_id', 'journal_id'], lazy=False, context=ctx)
out['ic_by_journal'] = [{'company': r['company_id'][1], 'journal': r['journal_id'][1], 'n': r['__count'],
                         'balance': round(r['balance'], 2)} for r in gj]
# sample IC moves: full lines of 25 most recent
lines = ro.call('account.move.line', 'search_read', [('account_id', 'in', acc_ids), ('parent_state', '=', 'posted')],
                fields=['move_id'], order='date desc', limit=400, context=ctx)
mids = list(dict.fromkeys(l['move_id'][0] for l in lines))[:40]
ml = ro.call('account.move.line', 'search_read', [('move_id', 'in', mids)],
             fields=['move_id', 'company_id', 'date', 'journal_id', 'account_id', 'partner_id', 'debit', 'credit', 'name'],
             context=ctx)
out['ic_sample_lines'] = ml

# where customer invoices live by company, and the unit's company
inv = ro.call('account.move', 'read_group', [('move_type', '=', 'out_invoice'), ('state', '=', 'posted')],
              ['amount_total:sum'], ['company_id'], lazy=False, context=ctx)
out['invoices_by_company'] = [{'company': r['company_id'][1], 'n': r['__count'], 'amt': round(r['amount_total'], 2)} for r in inv]
pay = ro.call('account.payment', 'read_group', [('state', 'not in', ('draft', 'canceled'))],
              ['amount:sum'], ['company_id', 'payment_type'], lazy=False, context=ctx)
out['payments_by_company'] = [{'company': r['company_id'][1], 'type': r['payment_type'], 'n': r['__count'],
                               'amt': round(r['amount'], 2)} for r in pay]
# invoices whose unit (property_id) belongs to a different company than the invoice
mf = ro.call('account.move', 'fields_get', attributes=['type', 'relation'])
if 'property_id' in mf:
    rows = ro.call('account.move', 'search_read', [('move_type', '=', 'out_invoice'), ('state', '=', 'posted'),
                                                   ('property_id', '!=', False)],
                   fields=['company_id', 'property_id'], context=ctx)
    pids = list({r['property_id'][0] for r in rows})
    pt = {p['id']: p['company_id'] for p in ro.call('product.template', 'read', pids, ['company_id'], context=ctx)}
    c = collections.Counter((r['company_id'][1], (pt.get(r['property_id'][0]) or [0, 'shared'])[1]) for r in rows)
    out['invoice_vs_unit_company'] = [{'invoice_co': k[0], 'unit_co': k[1], 'n': v} for k, v in c.most_common()]
print(json.dumps(out, default=str))
