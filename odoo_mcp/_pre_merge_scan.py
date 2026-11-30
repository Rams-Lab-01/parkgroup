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
SRC=3001
f=get_client().search_read("ir.model.fields",
  [("relation","=","res.partner"),("ttype","in",["many2one","many2many"]),("store","=",True)],
  ["model","name","ttype","related"],limit=3000)
print("stored partner FKs:",len(f))
print("with related:",sum(1 for x in f if x.get("related")))
print("children of 3001:",c.search_count("res.partner",[("parent_id","=",SRC)]))
print("messages about 3001 as record:",c.search_count("mail.message",[("model","=","res.partner"),("res_id","=",SRC)]))
print("ir.model.data rows:",c.search_read("ir.model.data",[("model","=","res.partner"),("res_id","=",SRC)],["module","name"],limit=20))
ref={}
mrefs=c.search_read("ir.model.fields",[("ttype","=","reference"),("store","=",True)],["model","name"],limit=500)
print("reference fields:",len(mrefs))
for r in mrefs:
    try:
        n=c.search_count(r["model"],[(r["name"],"=","res.partner,%d"%SRC)])
    except Exception: n=0
    if n: ref[f'{r["model"]}.{r["name"]}']=n
print("ref-field hits:",ref)
