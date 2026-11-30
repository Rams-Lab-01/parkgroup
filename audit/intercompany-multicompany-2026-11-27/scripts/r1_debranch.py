# R1 de-branch (REMIRROR_PLAN.md). Run in `odoo shell` on a clone:  COMMIT=1 sh r1_clone.sh shell r1_debranch.py
# Companies 64-68 stop being branches of 58 PGI. Every account, tax and tax group ends up owned by exactly
# one company. A company that used a shared record gets its own copy (same name/code/type), and its rows
# are repointed. Ids of moves, lines, partners and contracts do not change. Commits only if every gate
# passes and COMMIT=1. Prints RES/GATE/WARN lines.
import os
cr = env.cr
B = (64, 65, 66, 67, 68)
FAM = (58,) + B
fails = []


def q(sql, args=None):
    cr.execute(sql, args)
    return cr.fetchall() if cr.description else []


def gate(name, ok, detail=''):
    print('GATE', 'PASS' if ok else 'FAIL', name, detail)
    if not ok:
        fails.append(name)


def fk_cols(target, with_company=True):
    """(table, column) of every single-column FK into `target`; with_company = the table has company_id."""
    return q("""select c.conrelid::regclass::text, a.attname from pg_constraint c
        join pg_attribute a on a.attrelid=c.conrelid and a.attnum=c.conkey[1]
        where c.contype='f' and array_length(c.conkey,1)=1 and c.confrelid=%s::regclass
          and %s = exists(select 1 from pg_attribute x where x.attrelid=c.conrelid
                          and x.attname='company_id' and not x.attisdropped)
          and a.attname <> 'company_id' order by 1,2""", (target, with_company))


def cols(table):
    return [r[0] for r in q("""select column_name from information_schema.columns
        where table_name=%s and column_name<>'id' order by ordinal_position""", (table,))]


def copy_row(table, old_id, overrides):
    """INSERT a copy of table.id=old_id with column overrides {col: sql_value}; returns the new id."""
    cs = cols(table)
    sel = ', '.join(overrides.get(c, c) for c in cs)
    return q(f"insert into {table} ({', '.join(cs)}) select {sel} from {table} where id=%s returning id",
             (old_id,))[0][0]


# ---------------------------------------------------------------- fingerprint before
q("create temp table r1_map (tbl text, old int, co int, new int, primary key (tbl, old, co))")
# trial balance per company and account, the account named by (code in that company, name, type).
# Codes live under the company's root: 58 for 64-68 before, the company itself after.
q("create temp table r1_root as select id co, split_part(parent_path,'/',1)::int root from res_company")
FP = """select l.company_id, a.code_store->>(%s), a.name->>'en_US', a.account_type, coalesce(mt.old, l.tax_line_id),
          count(*), sum(l.debit), sum(l.credit), sum(l.balance), sum(l.amount_residual), sum(l.amount_currency)
        from account_move_line l join account_account a on a.id=l.account_id join r1_root rt on rt.co=l.company_id
        left join r1_map mt on mt.tbl='account_tax' and mt.new=l.tax_line_id and mt.co=l.company_id
        group by 1,2,3,4,5"""
FP_BEFORE, FP_AFTER = FP % 'rt.root::text', FP % 'l.company_id::text'
FPT = """select l.company_id, coalesce(mt.old, r.account_tax_id), count(*), sum(l.balance)
        from account_move_line_account_tax_rel r join account_move_line l on l.id=r.account_move_line_id
        left join r1_map mt on mt.tbl='account_tax' and mt.new=r.account_tax_id and mt.co=l.company_id group by 1,2"""
fp0, fpt0 = set(q(FP_BEFORE)), set(q(FPT))
moves0 = q("select company_id, count(*), sum(amount_total) from account_move group by 1 order by 1")
parts0 = q("select count(*), sum(amount) from account_partial_reconcile")[0]
print('RES lines', sum(r[5] for r in fp0), 'moves', sum(r[1] for r in moves0))

# root company of each company BEFORE the de-branch (account codes are stored under the root)
root0 = {cid: int(path.split('/')[0]) for cid, path in q("select id, parent_path from res_company")}

# ---------------------------------------------------------------- 1. pre-existing journal mismatch
# INV/2026/00001 (move 74219) is a company-67 invoice in PGI's Sales journal 169 (the Oct parent-journal
# defect, 1 left). Move it to company 67's own sale journal so the move is valid once 67 is independent.
for mid, co in q("""select m.id, m.company_id from account_move m join account_journal j on j.id=m.journal_id
                    where m.company_id in %s and j.company_id<>m.company_id""", (B,)):
    j = q("select id from account_journal where company_id=%s and type='sale' and active order by sequence, id limit 1", (co,))[0][0]
    q("update account_move set journal_id=%s where id=%s", (j, mid))
    q("update account_move_line set journal_id=%s where move_id=%s", (j, mid))
    print('WARN journal moved: move', mid, 'company', co, '-> journal', j, '(Finance to confirm)')

# ---------------------------------------------------------------- 2. de-branch
q("update res_company set parent_id=null, parent_path=id||'/' where id in %s", (B,))
print('RES de-branched', B)


# ---------------------------------------------------------------- 3. taxes and tax groups (single company_id owner)
def split_owned(table, extra_use_sql, children=()):
    """Copy every row of `table` used by a company other than its owner. extra_use_sql yields (id, company)."""
    q("create temp table if not exists r1_use (id int, co int)")
    q("truncate r1_use")
    for t, c in fk_cols(table):
        q(f"insert into r1_use select {c}, company_id from {t} where {c} is not null and company_id is not null")
    for sql in extra_use_sql:
        q("insert into r1_use " + sql)
    pairs = q(f"""select distinct u.id, u.co from r1_use u join {table} o on o.id=u.id
                  where o.company_id is distinct from u.co and u.co is not null order by 1,2""")
    for old, co in pairs:
        new = copy_row(table, old, {'company_id': str(co)})
        q("insert into r1_map values (%s,%s,%s,%s)", (table, old, co, new))
        for child, fk in children:  # e.g. repartition lines of a tax
            for (cid,) in q(f"select id from {child} where {fk}=%s", (old,)):
                ncid = copy_row(child, cid, {fk: str(new), 'company_id': str(co)})
                q("insert into r1_map values (%s,%s,%s,%s)", (child, cid, co, ncid))
    print('RES copies', table, len(pairs))
    return pairs


def repoint(table, m2m=()):
    """Point every company-scoped reference to `table` at that company's copy. m2m = (rel, col, owner_sql)."""
    n = 0
    for t, c in fk_cols(table):
        cr.execute(f"""update {t} s set {c}=m.new from r1_map m
                       where m.tbl=%s and s.{c}=m.old and s.company_id=m.co""", (table,))
        n += cr.rowcount
    for rel, col, owner in m2m:   # owner: SQL giving the company of the rel row, alias r
        cr.execute(f"""update {rel} r set {col}=m.new from r1_map m
                       where m.tbl=%s and r.{col}=m.old and m.co=({owner})""", (table,))
        n += cr.rowcount
    print('RES repointed', table, n)


tax_rel = ("account_move_line_account_tax_rel", "account_tax_id",
           "select l.company_id from account_move_line l where l.id=r.account_move_line_id")
filiation = ("account_tax_filiation_rel", "child_tax", "select t.company_id from account_tax t where t.id=r.parent_tax")
split_owned('account_tax', [
    "select r.account_tax_id, l.company_id from account_move_line_account_tax_rel r join account_move_line l on l.id=r.account_move_line_id",
    "select r.child_tax, t.company_id from account_tax_filiation_rel r join account_tax t on t.id=r.parent_tax",
], children=[('account_tax_repartition_line', 'tax_id')])
repoint('account_tax', m2m=[tax_rel, filiation])
repoint('account_tax_repartition_line')
split_owned('account_tax_group', [])
repoint('account_tax_group')

# ---------------------------------------------------------------- 4. accounts (owned through company_ids)
CO_COLS = [c for t, c in fk_cols('account_account', with_company=False) if t == 'res_company']
CD = q("""select f.model, f.name from ir_model_fields f where f.company_dependent and f.relation='account.account'
          and f.store""")
CD_SQL = []
for model, field in CD:
    t = model.replace('.', '_')
    if q("select 1 from information_schema.columns where table_name=%s and column_name=%s", (t, field)):
        CD_SQL.append((t, field))
q("create temp table r1_ause (id int, co int)")
for t, c in fk_cols('account_account'):
    q(f"insert into r1_ause select {c}, company_id from {t} where {c} is not null and company_id is not null")
for c in CO_COLS:
    q(f"insert into r1_ause select {c}, id from res_company where {c} is not null")
q("""insert into r1_ause select l.payment_account_id, j.company_id from account_payment_method_line l
     join account_journal j on j.id=l.journal_id where l.payment_account_id is not null""")
q("""insert into r1_ause select d.json_value::int, d.company_id from ir_default d join ir_model_fields f on f.id=d.field_id
     where f.relation='account.account' and d.company_id is not null and d.json_value ~ '^[0-9]+$'""")
for t, c in CD_SQL:
    q(f"""insert into r1_ause select (e.value#>>'{{}}')::int, e.key::int from {t}, jsonb_each({c}) e
          where jsonb_typeof(e.value)='number'""")
q("insert into r1_ause select r.account_id, t.company_id from account_account_tax_default_rel r join account_tax t on t.id=r.tax_id")
q("insert into r1_ause select account_account_id, res_company_id from account_account_res_company_rel")
q("delete from r1_ause where id is null or co is null or co not in (select id from res_company)")

# keeper = company with the most lines on the account (58 on a tie), so the fewest lines move
use = q("""select u.id, u.co, (select count(*) from account_move_line l where l.account_id=u.id and l.company_id=u.co) n
           from (select distinct id, co from r1_ause) u order by u.id, n desc, (u.co<>58), u.co""")
owners, copies = {}, []
for acc, co, n in use:
    if acc not in owners:
        owners[acc] = co
    else:
        copies.append((acc, co))
code = {}
for acc, cs in q("select id, code_store from account_account"):
    code[acc] = cs or {}


def code_for(acc, co):
    cs = code[acc]
    return cs.get(str(root0.get(co, co))) or cs.get(str(co)) or (next(iter(cs.values())) if cs else None)


name = dict(q("select id, name->>'en_US' from account_account"))
seen = {(co, code_for(acc, co)): acc for acc, co in owners.items()}   # (company, code) -> account
fam = {acc: root0.get(o, o) for acc, o in owners.items()}
copies.sort(key=lambda p: (fam[p[0]] != root0.get(p[1], p[1]), p))   # the company's own chart family first
reused = 0
for acc, co in copies:
    c = code_for(acc, co)
    hit = seen.get((co, c))
    if hit and name[hit] == name[acc]:     # same code and name already in that company: use it
        q("insert into r1_map values ('account_account',%s,%s,%s)", (acc, co, hit))
        reused += 1
        continue
    if hit:
        gate(f'code {c} free in company {co}', False, f'{acc} {name[acc]!r} vs {hit} {name[hit]!r}')
        continue
    new = copy_row('account_account', acc, {'code_store': 'null'})
    q("update account_account set code_store=jsonb_build_object(%s::text, %s::text) where id=%s", (co, c, new))
    q("insert into r1_map values ('account_account',%s,%s,%s)", (acc, co, new))
    q("insert into account_account_account_tag select %s, account_account_tag_id from account_account_account_tag where account_account_id=%s", (new, acc))
    seen[(co, c)] = new
    name[new] = name[acc]
print('RES reused same code+name in target company', reused)
for acc, co in owners.items():
    q("update account_account set code_store=jsonb_build_object(%s::text, %s::text) where id=%s", (co, code_for(acc, co), acc))
q("delete from account_account_res_company_rel")
q("insert into account_account_res_company_rel (account_account_id, res_company_id) select unnest(%s::int[]), unnest(%s::int[])",
  (list(owners), list(owners.values())))
q("""insert into account_account_res_company_rel (account_account_id, res_company_id)
     select distinct new, co from r1_map m where tbl='account_account' and not exists(select 1 from account_account_res_company_rel r
       where r.account_account_id=m.new and r.res_company_id=m.co)""")
print('RES accounts', len(owners), 'copy pairs', len(copies))

repoint('account_account', m2m=[
    ("account_account_tax_default_rel", "account_id", "select t.company_id from account_tax t where t.id=r.tax_id")])
for c in CO_COLS:
    cr.execute(f"update res_company s set {c}=m.new from r1_map m where m.tbl='account_account' and s.{c}=m.old and m.co=s.id")
cr.execute("""update account_payment_method_line l set payment_account_id=m.new from account_journal j, r1_map m
              where j.id=l.journal_id and m.tbl='account_account' and l.payment_account_id=m.old and m.co=j.company_id""")
cr.execute("""update ir_default d set json_value=m.new::text from ir_model_fields f, r1_map m
              where f.id=d.field_id and f.relation='account.account' and m.tbl='account_account'
                and d.json_value=m.old::text and d.company_id=m.co""")
print('RES ir_default repointed', cr.rowcount)
for t, c in CD_SQL:
    cr.execute(f"""update {t} s set {c}=(select jsonb_object_agg(e.key, case when m.new is not null then to_jsonb(m.new) else e.value end)
                       from jsonb_each(s.{c}) e left join r1_map m on m.tbl='account_account'
                         and jsonb_typeof(e.value)='number' and m.old=(e.value#>>'{{}}')::int and m.co=e.key::int)
                   where s.{c} is not null and s.{c} <> '{{}}'::jsonb""")
# tables without company_id that hold an account which now has copies: report, do not guess
for t, c in fk_cols('account_account', with_company=False):
    if t in ('account_account_res_company_rel', 'account_account_account_tag', 'account_account_tax_default_rel', 'res_company',
             'account_payment_method_line') or 'wizard' in t or t.endswith('_report') or t.endswith('_rel'):
        continue
    n = q(f"select count(*) from {t} s where exists(select 1 from r1_map m where m.tbl='account_account' and m.old=s.{c})")[0][0]
    if n:
        print('WARN no-company table holds a split account:', t, c, n)
nb = q("""select count(*) from pgre_sync_binding b where b.model='account.account'
          and exists(select 1 from r1_map m where m.tbl='account_account' and m.old=b.vps_id)""")[0][0]
print('WARN sync bindings on split accounts (rebind by name per company in R5):', nb)

# ---------------------------------------------------------------- gates
env.invalidate_all()
env.registry.clear_cache()
fp1 = set(q(FP_AFTER))
gate('fingerprint per company/account/tax identical', fp1 == fp0, sorted(fp0 ^ fp1)[:6])
gate('tax base fingerprint identical', set(q(FPT)) == fpt0)
gate('moves per company identical', q("select company_id, count(*), sum(amount_total) from account_move group by 1 order by 1") == moves0)
gate('reconcile parts identical', q("select count(*), sum(amount) from account_partial_reconcile")[0] == parts0)
gate('0 accounts in more than one company',
     not q("select account_account_id from account_account_res_company_rel group by 1 having count(*)>1"))
gate('every account has a code in its company', not q("""select a.id from account_account a join account_account_res_company_rel r
     on r.account_account_id=a.id where a.code_store->>r.res_company_id::text is null"""))
bad = q("""select 'line-account', count(*) from account_move_line l where l.account_id is not null and not exists(select 1 from account_account_res_company_rel r
             where r.account_account_id=l.account_id and r.res_company_id=l.company_id)
     union all select 'line-journal', count(*) from account_move_line l join account_journal j on j.id=l.journal_id where j.company_id<>l.company_id
     union all select 'line-tax', count(*) from account_move_line_account_tax_rel r join account_move_line l on l.id=r.account_move_line_id
                join account_tax t on t.id=r.account_tax_id where t.company_id<>l.company_id
     union all select 'line-taxline', count(*) from account_move_line l join account_tax t on t.id=l.tax_line_id where t.company_id<>l.company_id
     union all select 'tax-group', count(*) from account_tax t join account_tax_group g on g.id=t.tax_group_id where g.company_id<>t.company_id
     union all select 'journal-account', count(*) from account_journal j where j.default_account_id is not null and not exists(
                select 1 from account_account_res_company_rel r where r.account_account_id=j.default_account_id and r.res_company_id=j.company_id)""")
gate('no cross-company line/journal/tax refs', all(n == 0 for _, n in bad), bad)
gate('debit = credit per company', not q("select company_id from account_move_line where parent_state='posted' group by 1 having round(sum(debit)-sum(credit),2)<>0"))

# ORM checks: the same constraints Odoo runs on write
A = env['account.account'].with_context(active_test=False).sudo().search([])
for chunk in [A[i:i + 500] for i in range(0, len(A), 500)]:
    try:
        chunk._check_company_consistency()
        chunk._ensure_code_is_unique()
    except Exception as e:
        gate('account constraints', False, str(e)[:300])
        break
else:
    gate('account constraints (company consistency, code set and unique)', True)
for model in ('account.journal', 'account.tax', 'account.tax.repartition.line', 'account.payment', 'account.move', 'account.move.line',
              'account.payment.method.line', 'account.reconcile.model'):
    M = env[model].sudo().with_context(active_test=False)
    dom = [('company_id', 'in', list(FAM))] if 'company_id' in M._fields else []
    recs, err = M.search(dom), None
    for i in range(0, len(recs), 2000):
        try:
            recs[i:i + 2000]._check_company()
        except Exception as e:
            err = str(e).replace('\n', ' ')[:300]
            break
    gate(f'_check_company {model} ({len(recs)})', err is None, err or '')

print('RES map', q("select tbl, count(*) from r1_map group by 1 order by 1"))
if fails or os.environ.get('COMMIT') != '1':
    cr.rollback()
    print('RES ROLLED BACK', fails)
else:
    cr.commit()
    print('RES COMMITTED')
