# R3 merge same-name twins + R2 chart = PGRE (name, code, type), per company. Clone: COMMIT=1 sh r1_clone.sh shell r23_chart.py
# Needs /var/lib/odoo/pgre_chart.json = {"<odoo company>": {"<normalised name>": [name, code, type]}}.
# Keeper of a twin group: the account a bank/cash journal uses, else the one with most lines. Lines, journal fields,
# company fields, defaults and properties move to the keeper; the twin is archived. Then each account takes PGRE's
# name/code/type (codes in two phases so swaps work). Fingerprint by (company, normalised name) must not change.
import collections, json, os, re
cr = env.cr
PG = json.load(open('/var/lib/odoo/pgre_chart.json'))
CO = (1, 58, 64, 65, 66, 67, 68)
norm = lambda s: re.sub(r'[^a-z0-9]', '', (s or '').lower())
fails = []
q = lambda s, a=None: (cr.execute(s, a), cr.fetchall() if cr.description else [])[1]


def gate(name, ok, detail=''):
    print('GATE', 'PASS' if ok else 'FAIL', name, detail)
    if not ok:
        fails.append(name)


FP = """select l.company_id, lower(regexp_replace(a.name->>'en_US','[^a-zA-Z0-9]','','g')), count(*), sum(l.debit), sum(l.credit),
        sum(l.amount_residual) from account_move_line l join account_account a on a.id=l.account_id group by 1,2"""
fp0 = set(q(FP))
fk = q("""select c.conrelid::regclass::text, a.attname from pg_constraint c join pg_attribute a on a.attrelid=c.conrelid and a.attnum=c.conkey[1]
          where c.contype='f' and array_length(c.conkey,1)=1 and c.confrelid='account_account'::regclass and a.attname<>'company_id'
            and exists(select 1 from pg_attribute x where x.attrelid=c.conrelid and x.attname='company_id' and not x.attisdropped)""")
co_cols = [c for t, c in q("""select c.conrelid::regclass::text, a.attname from pg_constraint c join pg_attribute a on a.attrelid=c.conrelid
          and a.attnum=c.conkey[1] where c.contype='f' and c.confrelid='account_account'::regclass and c.conrelid='res_company'::regclass""")]
cd = [(m.replace('.', '_'), f) for m, f in q("select model, name from ir_model_fields where company_dependent and relation='account.account' and store")
      if q("select 1 from information_schema.columns where table_name=%s and column_name=%s", (m.replace('.', '_'), f))]

# ---------------------------------------------------------------- R3 merge twins
rows = q("""select r.res_company_id, a.id, a.name->>'en_US', (select count(*) from account_move_line l where l.account_id=a.id),
            exists(select 1 from account_journal j where j.default_account_id=a.id and j.type in ('bank','cash'))
            from account_account a join account_account_res_company_rel r on r.account_account_id=a.id
            where a.active and r.res_company_id = any(%s)""", (list(CO),))
grp = collections.defaultdict(list)
for co, aid, name, n, jdef in rows:
    grp[(co, norm(name))].append((jdef, n, aid))
merged = 0
for (co, nm), accs in grp.items():
    if len(accs) < 2:
        continue
    accs.sort(reverse=True)               # journal default first, then most lines
    keep = accs[0][2]
    for _, _, twin in accs[1:]:
        for t, c in fk:
            cr.execute(f"update {t} set {c}=%s where {c}=%s and company_id=%s", (keep, twin, co))
        for c in co_cols:
            cr.execute(f"update res_company set {c}=%s where {c}=%s and id=%s", (keep, twin, co))
        cr.execute("""update account_payment_method_line l set payment_account_id=%s from account_journal j
                      where j.id=l.journal_id and l.payment_account_id=%s and j.company_id=%s""", (keep, twin, co))
        cr.execute("""update ir_default d set json_value=%s from ir_model_fields f where f.id=d.field_id and f.relation='account.account'
                      and d.json_value=%s and d.company_id=%s""", (str(keep), str(twin), co))
        for t, c in cd:
            cr.execute(f"""update {t} set {c}=jsonb_set({c}, array[%s], to_jsonb(%s)) where {c}->>%s = %s""", (str(co), keep, str(co), str(twin)))
        cr.execute("update account_account set active=false where id=%s", (twin,))
        merged += 1
print('RES twins merged into their keeper', merged)

# ---------------------------------------------------------------- R2 chart = PGRE
A = env['account.account'].sudo().with_context(active_test=False)
env.invalidate_all()
plan, notin = [], collections.Counter()
for co in CO:
    pg = PG.get(str(co), {})
    for a in A.with_company(co).search([('company_ids', 'in', co), ('active', '=', True)]):
        hit = pg.get(norm(a.name))
        if hit:
            plan.append((co, a, hit))
        else:
            notin[co] += 1
# phase 0: an account with no PGRE name that holds a code PGRE uses in that company gives it up ('X' + code); unused ones are archived
paired = {a.id for _, a, _ in plan}
xcoded = archived = 0
for co in CO:
    pgcodes = {v[1] for v in PG.get(str(co), {}).values() if v[1]}
    for aid, code, n, jref in q("""select a.id, a.code_store->>%s, (select count(*) from account_move_line l where l.account_id=a.id),
            exists(select 1 from account_journal j where %s in (j.default_account_id, j.suspense_account_id))
            from account_account a join account_account_res_company_rel r on r.account_account_id=a.id
            where r.res_company_id=%s and a.active""", (str(co), 'x', co)) if False else q("""select a.id, a.code_store->>%s,
            (select count(*) from account_move_line l where l.account_id=a.id),
            exists(select 1 from account_journal j where a.id in (j.default_account_id, j.suspense_account_id))
            from account_account a join account_account_res_company_rel r on r.account_account_id=a.id
            where r.res_company_id=%s and a.active""", (str(co), co)):
        if aid in paired or code not in pgcodes:
            continue
        cr.execute("update account_account set code_store=jsonb_set(code_store, array[%s], to_jsonb(%s::text)) where id=%s", (str(co), 'X' + code, aid))
        xcoded += 1
        if not n and not jref:
            cr.execute("update account_account set active=false where id=%s", (aid,))
            archived += 1
print('RES unpaired accounts giving up a PGRE code', xcoded, '| of which unused and archived', archived)
# phase 1: move every code that will change out of the way, phase 2: PGRE code (or PGRE code + suffix if taken)
changed_code = renamed = retyped = 0
for co, a, (name, code, typ) in plan:
    a = a.with_company(co)
    if code and a.code != code:
        cr.execute("update account_account set code_store=jsonb_set(code_store, array[%s], to_jsonb(%s::text)) where id=%s",
                   (str(co), f'TMP{a.id}', a.id))
env.invalidate_all()
taken = collections.defaultdict(set)
for co, code in q("""select r.res_company_id, a.code_store->>(r.res_company_id::text) from account_account a
                     join account_account_res_company_rel r on r.account_account_id=a.id"""):
    taken[co].add(code)
suffixed = []
for co, a, (name, code, typ) in plan:
    a = a.with_company(co)
    cur = a.code_store if False else q("select code_store->>%s from account_account where id=%s", (str(co), a.id))[0][0]
    if code and cur and cur.startswith('TMP'):
        c, n = code, 0
        while c in taken[co]:
            n += 1
            c = f'{code}{n}'
        taken[co].discard(cur)
        taken[co].add(c)
        cr.execute("update account_account set code_store=jsonb_set(code_store, array[%s], to_jsonb(%s::text)) where id=%s", (str(co), c, a.id))
        changed_code += 1
        if c != code:
            suffixed.append((co, name, code, c))
    if a.name != name:
        cr.execute("update account_account set name=jsonb_set(name, '{en_US}', to_jsonb(%s::text)) where id=%s", (name, a.id))
        renamed += 1
    if typ and a.account_type != typ:
        try:
            with cr.savepoint():
                a.write({'account_type': typ})
                a.flush_recordset()
            retyped += 1
        except Exception as e:
            print('TYPE_KEPT', co, a.id, a.name, a.account_type, '->', typ, '|', str(e).replace('\n', ' ')[:140])
print('RES PGRE-paired accounts', len(plan), '| codes set', changed_code, '| suffixed (PGRE code taken by an unpaired account)',
      len(suffixed), '| renamed', renamed, '| retyped', retyped, '| active accounts with no PGRE name', dict(notin))
for s in suffixed[:20]:
    print('SUFFIX', s)

# ---------------------------------------------------------------- gates
env.invalidate_all()
fp1 = set(q(FP))
gate('fingerprint per company and account name identical', fp1 == fp0, sorted(fp0 ^ fp1)[:4])
gate('0 unbalanced entries', not q("select move_id from account_move_line where parent_state='posted' group by 1 having round(sum(balance),2)<>0"))
gate('0 posted lines on archived accounts', not q("""select l.id from account_move_line l join account_account a on a.id=l.account_id
     where not a.active and l.company_id = any(%s) limit 1""", (list(CO),)))
gate('0 journals on archived accounts', not q("""select j.id from account_journal j join account_account a on a.id=j.default_account_id
     where not a.active and j.active"""))
gate('0 same-name twins with lines', not q("""select l.company_id, lower(regexp_replace(a.name->>'en_US','[^a-zA-Z0-9]','','g'))
     from account_move_line l join account_account a on a.id=l.account_id where l.company_id = any(%s)
     group by 1,2 having count(distinct a.id)>1""", (list(CO),)))
AA = A.search([])
try:
    for i in range(0, len(AA), 500):
        AA[i:i + 500]._ensure_code_is_unique()
        AA[i:i + 500]._check_company_consistency()
        AA[i:i + 500]._check_account_type_sales_purchase_journal()
    gate('account constraints (codes unique and set, company consistency, sale/purchase journals)', True)
except Exception as e:
    gate('account constraints', False, str(e)[:200])
bj = q("""select count(*) from account_journal j join account_account a on a.id=j.default_account_id
     where a.account_type in ('asset_receivable','liability_payable') and j.type in ('bank','cash')""")[0][0]
gate('no new bank/cash journal on a receivable/payable account (prod has 6: PBR1/PH/IC3 Payable in 1 and 58)', bj <= 6, bj)
for model in ('account.journal', 'account.payment.method.line', 'account.tax.repartition.line', 'account.reconcile.model'):
    try:
        env[model].sudo().with_context(active_test=False).search([])._check_company()
        gate(f'_check_company {model}', True)
    except Exception as e:
        gate(f'_check_company {model}', False, str(e)[:200])
if fails or os.environ.get('COMMIT') != '1':
    cr.rollback(); print('RES ROLLED BACK', fails)
else:
    cr.commit(); print('RES COMMITTED')
