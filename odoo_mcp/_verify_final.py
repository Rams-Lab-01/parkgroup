import os, sys, json
from pathlib import Path
H=Path(".").resolve()
for line in (H/".env").read_text(encoding="utf-8").splitlines():
    line=line.strip()
    if line and not line.startswith("#") and "=" in line:
        k,v=line.split("=",1); os.environ.setdefault(k.strip(),v.strip())
sys.path.insert(0,str(H))
from pgre_client import get_client
c=get_client()

print("bill:", c.read("account.move",[33164],["name","state","amount_total","partner_id","company_id"])[0])
print("bill lines:", c.search_count("account.move.line",[("move_id","=",33164)]),
      "sum debit:", round(sum(l["debit"] for l in c.search_read("account.move.line",[("move_id","=",33164)],["debit"],limit=100)),2))
print("followers of bill:", json.dumps(c.search_read("mail.followers",[("res_model","=","account.move"),("res_id","=",33164)],["partner_id"])))
print("report view 3001:", c.search_count("account.invoice.report",[("partner_id","=",3001)]),
      "| report view 229:", c.search_count("account.invoice.report",[("partner_id","=",229)]))
for comp in (6,7):
    try:
        r=c.execute_kw("res.partner","search_read",[[("id","=",229)],["id","name","company_id"]],
                       {"context":{"allowed_company_ids":[comp]}})
        print(f"partner 229 visible in company {comp}:", json.dumps(r, ensure_ascii=False))
    except Exception as e:
        print(f"company {comp}: ERR {str(e)[:120]}")
try:
    g=c.execute_kw("account.move","read_group",[[("partner_id","=",229)],["company_id"],["company_id"]])
    print("moves of 229 by company:", json.dumps(g, default=str))
except Exception as e:
    print("read_group err", str(e)[:120])
print("3001 final:", c.read("res.partner",[3001],["id","name","active","company_id"])[0])
