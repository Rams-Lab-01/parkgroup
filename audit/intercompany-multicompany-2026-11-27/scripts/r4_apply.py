# R4 apply REHEARSAL (clone only): COMMIT=1 sh r1_clone.sh shell r4_apply.py   (spec at /mnt/... see SPEC below)
# Order: cancel -> move-to-owner copies -> account and date fixes -> PGRE copies. Every step logs its failures and
# carries on, so one run shows everything that would block the production apply. Prints RES/FAIL lines.
# Clone rehearsal of the copies uses plain journal entries (balances); on prod the copies go through sgc_pgre_sync (R5).
import collections, json, os, re
SPEC = json.load(open('/var/lib/odoo/r4_spec.json'))
cr = env.cr
norm = lambda s: re.sub(r'[^a-z0-9]', '', (s or '').lower())
fails = collections.Counter()
log = []


def fail(kind, ref, err):
    fails[kind] += 1
    log.append(f'FAIL {kind} {ref} {str(err)[:160]}')


M = env['account.move'].sudo().with_context(tracking_disable=True, mail_notrack=True)

# ---------------------------------------------------------------- 1. cancel
done = 0
for mid in SPEC['cancel']:
    mv = M.browse(mid)
    try:
        with cr.savepoint():
            pay = env['account.payment'].sudo().search([('move_id', '=', mid)])
            if pay:      # draft then cancel: Odoo 19 deletes the payment's move (wanted: fresh migrated database, no audit trail)
                pay.action_draft()
                pay.action_cancel()
            else:
                mv.button_cancel()
            if mid not in SPEC['move_to_owner']:   # an instalment pointing at a cancelled copy follows its kept twin
                twin = SPEC.get('relink', {}).get(str(mid))
                env['sale.contract.installment'].sudo().search([('invoice_id', '=', mid)]).write({'invoice_id': twin or False})
        done += 1
    except Exception as e:
        fail('cancel', mid, e)
print('RES cancelled', done, 'of', len(SPEC['cancel']))

# account lookup per company by normalised name; twins -> the one with most lines
acc_by = collections.defaultdict(list)
cr.execute("""select r.res_company_id, a.id, a.name->>'en_US', (select count(*) from account_move_line l where l.account_id=a.id)
              from account_account a join account_account_res_company_rel r on r.account_account_id=a.id where a.active""")
for co, aid, name, n in cr.fetchall():
    acc_by[(co, norm(name))].append((n, aid))
created = []


def acc(co, name):
    """Odoo account of that name in the company; if missing, create PGRE's account (name, code, type) there (R2)."""
    hit = sorted(acc_by.get((co, norm(name)), []), reverse=True)
    if hit:
        return hit[0][1]
    pg = SPEC['pgre_chart'].get(f'{co}|{norm(name)}')
    if not pg:
        return None
    pname, code, typ = pg
    A = env['account.account'].sudo().with_company(co)
    c, n = code, 0
    while A.search_count([('code', '=', c), ('company_ids', 'in', co)]):
        n += 1
        c = f'{code}{n}'
    new = A.create(dict(name=pname, code=c, account_type=typ, company_ids=[(6, 0, [co])]))
    acc_by[(co, norm(name))].append((0, new.id))
    created.append((co, pname, c, typ, c != code))
    return new.id

# ---------------------------------------------------------------- 2. move-to-owner (only copy of an instalment invoice)
own = SPEC['owner_by_project']
moved = 0
for mid in SPEC['move_to_owner']:
    old = M.browse(mid)
    co = own.get(old.project_id.name)
    try:
        with cr.savepoint():
            j = env['account.journal'].sudo().search([('company_id', '=', co), ('type', '=', 'sale')], limit=1)
            lines = []
            for l in old.line_ids:
                a = acc(co, l.account_id.name)
                if not a:
                    raise ValueError(f'no account {l.account_id.name!r} in {co}')
                lines.append((0, 0, dict(account_id=a, partner_id=l.partner_id.id, name=l.name, debit=l.debit, credit=l.credit)))
            new = M.with_company(co).create(dict(move_type='entry', company_id=co, journal_id=j.id, date=old.date,
                                                 ref=f'{old.name} moved from company {old.company_id.id} (R4)', line_ids=lines))
            new.action_post()
            env['sale.contract.installment'].sudo().search([('invoice_id', '=', mid)]).write({'invoice_id': new.id})
        moved += 1
    except Exception as e:
        fail('move_to_owner', mid, e)
print('RES moved to owner', moved, 'of', len(SPEC['move_to_owner']))

# ---------------------------------------------------------------- 3. account fixes (CORR003 route) and date fixes
fix = {}
for f in SPEC['fix_lines']:
    fix[f['line']] = f
ok = unrec = 0
cr.execute("select id, company_id, move_id from account_move_line where id = any(%s)", (list(fix),))
lco = {i: (c, m) for i, c, m in cr.fetchall()}
for lid, f in fix.items():
    co, mid = lco.get(lid, (None, None))
    if co is None:
        fail('fix_account', lid, 'line gone')
        continue
    t = acc(co, f['account'])
    if not t:
        fail('fix_account', lid, f'no account {f["account"]!r} in {co}')
        continue
    try:
        with cr.savepoint():
            cr.execute("""select p.id, case when p.debit_move_id=%s then p.credit_move_id else p.debit_move_id end
                          from account_partial_reconcile p where %s in (p.debit_move_id, p.credit_move_id)""", (lid, lid))
            parts = cr.fetchall()
            other_ok = all(lid2 in fix and acc(lco.get(lid2, (co,))[0], fix[lid2]['account']) == t for _, lid2 in parts)
            if parts and not other_ok:   # the counterpart stays on the old account: unreconcile, list for re-matching
                env['account.move.line'].sudo().browse(lid).remove_move_reconcile()
                unrec += 1
            cr.execute("update account_move_line set account_id=%s where id=%s", (t, lid))
        ok += 1
    except Exception as e:
        fail('fix_account', lid, e)
print('RES account fixes', ok, 'of', len(fix), '| unreconciled for re-matching', unrec)
for mid, d in SPEC['fix_dates'].items():
    cr.execute("update account_move set date=%s where id=%s", (d, int(mid)))
    cr.execute("update account_move_line set date=%s where move_id=%s", (d, int(mid)))
print('RES date fixes', len(SPEC['fix_dates']))

# ---------------------------------------------------------------- 4. copies of PGRE entries (incl. MOVE_CO / RESYNC / REPLACE)
cr.execute("select pgre_id, vps_id from pgre_sync_binding where model='res.partner'")
pbind = dict(cr.fetchall())
copied = 0
for pid, m in SPEC['copy'].items():
    co = m['co']
    try:
        with cr.savepoint():
            j = env['account.journal'].sudo().search([('company_id', '=', co)]).filtered(lambda x: norm(x.name) == norm(m['journal']))[:1] \
                or env['account.journal'].sudo().search([('company_id', '=', co), ('type', '=', 'general')], limit=1)
            lines = []
            for l in m['lines']:
                a = acc(co, l['account'])
                if not a:
                    raise ValueError(f'no account {l["account"]!r} in {co}')
                p = pbind.get(l['partner_pgre']) if l['partner_pgre'] else None
                lines.append((0, 0, dict(account_id=a, partner_id=p, name=l['name'], debit=l['debit'], credit=l['credit'])))
            vals = dict(move_type='entry', company_id=co, journal_id=j.id, date=m['date'],
                        ref=f'{m["name"]} {m["ref"]} (PGRE {pid}, R4 copy)'[:250], line_ids=lines)
            try:
                with cr.savepoint():
                    new = M.with_company(co).create(vals)
                    new.action_post()
            except Exception as e:      # journal sequence already used by a cancelled entry: name it explicitly
                if 'account_move_unique_name' not in str(e):
                    raise
                new = M.with_company(co).create(dict(vals, name=f'R4/{pid}'))
                new.action_post()
            cr.execute("""insert into pgre_sync_binding (model, pgre_id, vps_id, state, note, create_date, write_date)
                          values ('account.move', %s, %s, 'synced', 'R4 copy', now(), now())
                          on conflict (model, pgre_id) do update set vps_id=excluded.vps_id, state='synced', note='R4 copy (rebound)'""",
                       (int(pid), new.id))
        copied += 1
    except Exception as e:
        fail('copy', pid, e)
print('RES copied from PGRE', copied, 'of', len(SPEC['copy']))

print('RES accounts created from PGRE chart', len(created), '| code taken, suffixed:', sum(1 for x in created if x[4]))
for x in created:
    print('NEWACC', x)
print('RES failures', dict(fails))
for x in log[:40]:
    print(x)
open('/var/lib/odoo/r4_apply_failures.txt', 'w').write('\n'.join(log))
if os.environ.get('COMMIT') == '1':
    cr.commit()
    print('RES COMMITTED')
else:
    cr.rollback()
    print('RES ROLLED BACK')
