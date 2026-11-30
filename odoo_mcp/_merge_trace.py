import json, os, sys, urllib.request
from pathlib import Path
H=Path(".").resolve()
env={}
for line in (H/".env").read_text(encoding="utf-8").splitlines():
    line=line.strip()
    if line and not line.startswith("#") and "=" in line:
        k,v=line.split("=",1); env[k.strip()]=v.strip()
payload={"jsonrpc":"2.0","method":"call","params":{"service":"object","method":"execute_kw",
 "args":[env["PGRE_DB"],77,env["PGRE_KEY"],"base.partner.merge.automatic.wizard","action_merge",[[64]]]}}
req=urllib.request.Request(env["PGRE_URL"].rstrip("/")+"/jsonrpc",
    data=json.dumps(payload).encode(),headers={"Content-Type":"application/json"})
try:
    body=urllib.request.urlopen(req,timeout=180).read().decode()
except Exception as e:
    body=getattr(e,"read",lambda:b"")().decode() or str(e)
r=json.loads(body)
err=r.get("error",{})
dbg=(err.get("data") or {}).get("debug") or ""
print("MESSAGE:",err.get("data",{}).get("message") or err.get("message"))
lines=[l for l in dbg.strip().splitlines() if l.strip()]
print("\n".join(lines[-45:]))
