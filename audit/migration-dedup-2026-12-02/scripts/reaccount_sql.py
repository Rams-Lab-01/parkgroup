"""Turn reaccount_plan.csv into one SQL transaction: move each line to its target account and reset its open amount
(balance on a reconcilable target, else 0; the plan only holds unreconciled lines). Guards: every line still on its
'from' account and unreconciled, else the whole transaction aborts.
usage: python reaccount_sql.py <reaccount_plan.csv> <out.sql>"""
import csv, sys
R = list(csv.DictReader(open(sys.argv[1], encoding='utf-8')))
vals = ',\n'.join("(%s,%s,%s,%s)" % (r['line_id'], r['from_account'], r['to_account'], 'true' if r['to_reconcile'] == 'True' else 'false') for r in R)
open(sys.argv[2], 'w').write(f"""\set ON_ERROR_STOP on
begin;
create temp table pl (line_id int, from_acc int, to_acc int, rec bool);
insert into pl values
{vals};
do $$ declare n int; begin
  select count(*) into n from pl join account_move_line l on l.id=pl.line_id where l.account_id=pl.from_acc and l.parent_state='posted'
     and not exists (select 1 from account_partial_reconcile p where p.debit_move_id=l.id or p.credit_move_id=l.id);
  if n <> (select count(*) from pl) then raise exception 'only % of % lines still as planned', n, (select count(*) from pl); end if;
end $$;
update account_move_line l set account_id=pl.to_acc,
  amount_residual = case when pl.rec then l.balance else 0 end,
  amount_residual_currency = case when pl.rec then l.amount_currency else 0 end,
  reconciled = false, matching_number = null
from pl where l.id=pl.line_id;
select 'lines moved', count(*) from pl;
commit;
""")
print(len(R), 'lines')
