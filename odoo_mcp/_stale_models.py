import os, sys
from pathlib import Path
H=Path(".").resolve()
for line in (H/".env").read_text(encoding="utf-8").splitlines():
    line=line.strip()
    if line and not line.startswith("#") and "=" in line:
        k,v=line.split("=",1); os.environ.setdefault(k.strip(),v.strip())
sys.path.insert(0,str(H))
from pgre_client import get_client
c=get_client()
rows=c.search_read("ir.model.fields",[("relation","=","res.partner")],["model","name"],limit=3000)
models=sorted({r["model"] for r in rows})
print("distinct models:",len(models))
bad=[]
for m in models:
    try:
        c.fields_get(m,["type"])
    except Exception as e:
        bad.append((m,str(e)[:160]))
print("unbound models:",len(bad))
for m,e in bad[:20]: print(" ",m,"|",e)
# which models are missing from ir.model entirely
seen={r["model"] for r in c.search_read("ir.model",[("model","in",models)],["model"],limit=3000)}
print("models absent from ir.model:", sorted(set(models)-seen))
