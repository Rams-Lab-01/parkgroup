# R1 post-commit checks in a fresh registry (clone only). Everything here is rolled back.
B = (58, 64, 65, 66, 67, 68)
ok = True
for co in (1,) + B:
    c = env['res.company'].browse(co)
    E = env(context=dict(env.context, allowed_company_ids=[co]))
    accs = E['account.account'].search([('company_ids', 'in', co)])
    # trial balance the way reports read it: grouped by account, codes resolved in the active company
    tb = E['account.move.line'].read_group([('company_id', '=', co), ('parent_state', '=', 'posted')],
                                           ['balance:sum'], ['account_id'])
    nocode = [a for a in accs if not a.code]
    p = E['res.partner'].search([('customer_rank', '>', 0)], limit=1)
    rec = p.with_company(c).property_account_receivable_id
    line = {'name': 'R1 check', 'quantity': 1, 'price_unit': 100.0}
    try:
        inv = E['account.move'].create({'move_type': 'out_invoice', 'partner_id': p.id, 'company_id': co,
                                        'invoice_line_ids': [(0, 0, line)]})
        inv.action_post()
        pdf, _ = env['ir.actions.report'].with_company(c)._render_qweb_pdf('account.account_invoices', inv.ids)
        res = f'invoice {inv.name} posted, pdf {len(pdf)} bytes, AR {inv.line_ids.filtered(lambda l: l.display_type == "payment_term").account_id.code}'
    except Exception as e:
        ok = False
        res = 'FAIL ' + str(e).replace('\n', ' ')[:200]
    print('RES co', co, c.name[:28], '| root', c.root_id.id, '| accounts', len(accs), 'no code', len(nocode),
          '| tb groups', len(tb), '| partner AR', rec.code, rec.company_ids.ids, '|', res)
print('RES', 'ALL OK' if ok else 'FAILURES')
env.cr.rollback()
