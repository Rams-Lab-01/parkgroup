"""Remove the batch-1 drafts this user created so they can be recreated clean (one note, one proof, one To-Do each).
Safety: only account.move in DRAFT, created AND last written by this user, ref containing ' per statement row ',
with every chatter message authored by this user and no activity done/edited by anyone else. Dry run unless --apply."""
import sys
apply = '--apply' in sys.argv
sys.argv = ['x', 'batch1_preview.xlsx'] + (['--apply'] if apply else [])
import pgre_draft as P
P.WRITE_OK |= {('account.move', 'unlink')}
c = P.Client(apply)
me = c.call('res.users', 'read', [c.uid], fields=['partner_id'])[0]['partner_id'][0]
mv = c.call('account.move', 'search_read', [('ref', 'ilike', ' per statement row '), ('create_uid', '=', c.uid)],
            fields=['id', 'ref', 'state', 'write_uid', 'name'])
ids = [m['id'] for m in mv]
msgs = c.call('mail.message', 'search_read', [('model', '=', 'account.move'), ('res_id', 'in', ids)], fields=['res_id', 'author_id', 'message_type'])
acts = c.call('mail.activity', 'search_read', [('res_model', '=', 'account.move'), ('res_id', 'in', ids)], fields=['res_id', 'write_uid'])
others = {m['res_id'] for m in msgs if m['message_type'] == 'comment' and (m['author_id'] or [0])[0] not in (me, 2)}   # 2 = OdooBot system messages
others |= {a['res_id'] for a in acts if a['write_uid'][0] != c.uid}
ok, held = [], []
for m in mv:
    if m['state'] != 'draft' or m['write_uid'][0] != c.uid or m['id'] in others or (m['name'] and m['name'] != '/'):
        held.append((m['id'], m['ref'][:20], m['state'], m['write_uid'][1]))
    else:
        ok.append(m['id'])
print('our drafts', len(mv), '| safe to remove', len(ok), '| held (touched by someone else or not draft)', len(held), held[:10])
if apply and ok:
    for k in range(0, len(ok), 50):
        c.call('account.move', 'unlink', ok[k:k + 50])
    left = c.call('account.move', 'search_count', [('id', 'in', ok)])
    print('removed', len(ok) - left, '| still there', left)
