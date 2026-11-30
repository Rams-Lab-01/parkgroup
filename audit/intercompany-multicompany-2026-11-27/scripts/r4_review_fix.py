# R4 follow-up (clone): the two REVIEW entries, decided by the PGRE FUNDS sheet + PGRE (27 Nov).
#  31530 PBNK12/2026/00112 PRY-408 5,486.60: second copy of PGRE PBNK12/2026/00114 (Odoo 00145); bank agrees with PGRE -> cancel.
#  29111 MISC/2026/05/0025 [PRES] Noqodi 43,362.30: PGRE cancelled it and re-booked (TA/2026/05/0008, 1187(A)/2026/79) -> cancel.
import os
M = env['account.move'].sudo()
for mid in (31530, 29111):
    m = M.browse(mid)
    print('BEFORE', m.name, m.state, m.amount_total)
    pay = m.origin_payment_id
    if pay:
        pay.action_draft(); pay.action_cancel()   # deletes the payment's move, as in r4_apply
    else:
        m.button_cancel()
    print('AFTER', mid, m.exists() and m.state or 'removed with its cancelled payment', pay and pay.state)
env.cr.execute("""select a.name->>'en_US', round(sum(l.balance),2) from account_move_line l join account_account a on a.id=l.account_id
                  where l.parent_state='posted' and l.company_id=1 and a.name->>'en_US' in ('UBL - Park Residency Corporate','Noqodi Wallet- IC3') group by 1""")
print('RES', env.cr.fetchall(), '| PGRE: UBL - Park Residency Corporate 166114.87, Noqodi Wallet- IC3 29760.57')
env.cr.execute("select name, amount_residual, payment_state from account_move where name='INV/2026/00567 [PRES]'")
print('RES PRY-408 Sep invoice', env.cr.fetchall())
if os.environ.get('COMMIT') == '1':
    env.cr.commit(); print('RES COMMITTED')
else:
    env.cr.rollback(); print('RES ROLLED BACK')
