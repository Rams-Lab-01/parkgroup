from pgre_env import c
pids = [1859, 1861]
lines = c.search_read("account.move.line", [("partner_id", "in", pids), ("account_id.account_type", "=", "asset_receivable"),
                                             ("parent_state", "=", "posted")], ["id", "move_id", "debit", "credit"])
ids = [l["id"] for l in lines]
nm = {l["id"]: l["move_id"][1] for l in lines}
recs = c.search_read("account.partial.reconcile", ["|", ("debit_move_id", "in", ids), ("credit_move_id", "in", ids)],
                     ["debit_move_id", "credit_move_id", "amount", "max_date"], order="max_date,id")
for r in recs:
    print(f"{r['max_date']} {nm.get(r['debit_move_id'][0], r['debit_move_id'][1]):40} <- {nm.get(r['credit_move_id'][0], r['credit_move_id'][1]):40} {r['amount']:>12,.2f}")
