import json, sys, os, datetime
sys.argv = ['x']
import mover
pilot = set()
ids = [i for i in json.load(open(os.environ.get('IDS', 'rest_ids.json'))) if i not in pilot]
print('to process', len(ids), flush=True)
for n in range(0, len(ids), 100):
    log = mover.run(ids[n:n+100], True)
    out = os.path.join('..', 'evidence', f"apply_r7_batch{n//100+1:02d}_{datetime.datetime.now():%H%M%S}.json")
    json.dump(log, open(out, 'w'), indent=1, default=str)
    res = {r: sum(1 for x in log if x['result'] == r) for r in {x['result'] for x in log}}
    print('batch', n//100+1, res, flush=True)
    if any(x['result'] not in ('MOVED', 'SKIPPED') for x in log): print('STOPPED'); break
