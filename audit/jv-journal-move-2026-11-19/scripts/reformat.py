"""Repost this job's move note on every moved entry as a plain-text log note, one item per line, and remove the
older one-paragraph versions (only Renbran's own 'Moved from Journal Voucher' notes on these entries).
Nobody is re-notified: the tags and To-Dos were already sent. Usage: py reformat.py plan|apply"""
import json, glob, os, re, sys, datetime, collections
mode = sys.argv[1]; sys.argv = ['x']
from mover import RPC, DB, UID, KEY
ME = 2985


def rpc(model, method, *a, **kw):
    return RPC.execute_kw(DB, UID, KEY, model, method, list(a), kw)


ids = set()
for f in glob.glob(os.path.join('..', 'evidence', 'apply_*.json')) + glob.glob(os.path.join('..', 'evidence', 'rematch_apply_*.json')):
    ids |= {x['id'] for x in json.load(open(f)) if x['result'] in ('MOVED', 'MOVED+REMATCHED')}
ids = sorted(ids)
log, c = [], collections.Counter()
for n in range(0, len(ids), 200):
    chunk = ids[n:n + 200]
    msgs = rpc('mail.message', 'search_read', [('model', '=', 'account.move'), ('res_id', 'in', chunk), ('author_id', '=', ME),
                                               ('message_type', 'in', ['notification', 'comment'])], fields=['id', 'res_id', 'body'], order='id')
    by = collections.defaultdict(list)
    for m in msgs:
        if 'Moved from Journal Voucher' in (m['body'] or ''): by[m['res_id']].append(m)
    for i in chunk:
        mine = by.get(i, [])
        done = [m for m in mine if '<br>' in m['body'] and 'Proof from the bank lines' in m['body']]
        src = [m for m in mine if 'Proof from the bank lines' in m['body']]
        if not src: c['no proof note found'] += 1; log.append(dict(id=i, result='NO PROOF NOTE')); continue
        keep = done[-1]['id'] if done else None
        if mode == 'apply' and not keep:
            text = re.sub(r'^<p>|</p>$', '', src[-1]['body'].strip())  # already HTML-escaped by Odoo
            keep = rpc('account.move', 'message_post', [i], body='<br>'.join(text.split('\n')), body_is_html=True,
                       message_type='comment', subtype_xmlid='mail.mt_note')
        drop = [m['id'] for m in mine if m['id'] != keep]
        if mode == 'apply' and drop and keep: rpc('mail.message', 'unlink', drop)
        c['entries'] += 1; c['old notes removed' if mode == 'apply' else 'old notes to remove'] += len(drop)
        log.append(dict(id=i, kept=keep, removed=drop))
print(dict(c))
out = os.path.join('..', 'evidence', f"reformat_{mode}_{datetime.datetime.now():%H%M%S}.json")
json.dump(log, open(out, 'w'), indent=1); print(out)
