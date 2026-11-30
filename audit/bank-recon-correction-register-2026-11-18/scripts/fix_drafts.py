"""Act on the review of the batch-1 drafts (day_check.py -> batch1_dup.pkl). Only touches drafts this script's user created.
- duplicate drafts: cancel them (they are still drafts, nothing was posted), close their To-Do, plain note why
- drafts that need a monthly voucher cancelled first: plain note + reference
- day to check by hand: plain note
Dry run by default; --apply to write."""
import sys, pickle, html, pandas as pd
apply = '--apply' in sys.argv
sys.argv = ['x', 'batch1_preview.xlsx'] + (['--apply'] if apply else [])
import pgre_draft as P
P.WRITE_OK |= {('account.move', 'button_cancel'), ('mail.activity', 'action_feedback')}
c = P.Client(apply)
DUP = pickle.load(open('batch1_dup.pkl', 'rb'))
B = pd.read_excel('batch1_preview.xlsx').set_index('register_id')
mv = {m['ref'].split(' ')[0]: m for m in c.call('account.move', 'search_read', [('ref', 'ilike', ' per statement row '), ('create_uid', '=', c.uid)],
                                                fields=['id', 'ref', 'state'])}
note = lambda lines: ''.join(f'<p>{html.escape(l).replace("&lt;b&gt;", "<b>").replace("&lt;/b&gt;", "</b>")}</p>' for l in lines)
log = []
for rid, v in DUP.items():
    m = mv[rid]; x = B.loc[rid]; day = pd.Timestamp(x.date).strftime('%d-%b-%Y')
    if m['state'] != 'draft':
        log.append((rid, m['id'], f"left alone: state is {m['state']}")); continue
    if v['dup']:
        body = note(['<b>Cancelled - not needed (duplicate)</b>',
                     f'After review on 18-Nov-2026: the bank charges of {day} are already recorded in PGRE in {v["pgre"]}. '
                     f'PGRE books them as one line per transaction (charge + 5% VAT together, e.g. AED 1.05) or as one total for the day, '
                     f'while the bank statement shows them as separate lines. Posting this draft would record the same charge twice.',
                     '<b>What to do:</b> nothing. Reconcile the existing PGRE entry to the statement lines of that day.',
                     f'Reconciliation register reference: {rid}.'])
        c.call('account.move', 'message_post', [m['id']], body=body, body_is_html=True, message_type='comment', subtype_xmlid='mail.mt_note')
        acts = c.call('mail.activity', 'search_read', [('res_model', '=', 'account.move'), ('res_id', '=', m['id'])], fields=['id'])
        if acts: c.call('mail.activity', 'action_feedback', [a['id'] for a in acts], feedback='Not needed: duplicate of an entry already in PGRE. Draft cancelled.')
        c.call('account.move', 'button_cancel', [m['id']])
        log.append((rid, m['id'], 'cancelled (duplicate)'))
    elif v['dep']:
        body = note(['<b>Important - post together with a cancellation</b>',
                     f'PGRE also holds a summary entry for bank charges: {", ".join(v["dep"])}. It does not agree with the bank statement, '
                     f'so the reconciliation register cancels it and replaces it with the real statement lines, one of which is this draft.',
                     f'<b>Post this draft only when {", ".join(v["dep"])} is cancelled.</b> Posting it while that entry is still posted would count the charge twice.',
                     f'Reconciliation register reference: {rid}.'])
        c.call('account.move', 'message_post', [m['id']], body=body, body_is_html=True, message_type='comment', subtype_xmlid='mail.mt_note')
        log.append((rid, m['id'], f'note: post with cancel of {", ".join(v["dep"])}'))
    elif v['case'] == 'E':
        body = note(['<b>Check before posting</b>',
                     f'On {day} the bank charges in PGRE ({v["pgre"]}) do not line up with the statement lines one by one. '
                     f'Compare that day on the bank statement with PGRE before posting this draft, so no charge is recorded twice.',
                     f'Reconciliation register reference: {rid}.'])
        c.call('account.move', 'message_post', [m['id']], body=body, body_is_html=True, message_type='comment', subtype_xmlid='mail.mt_note')
        log.append((rid, m['id'], 'note: check by hand'))
    else:
        log.append((rid, m['id'], 'OK - no change'))
L = pd.DataFrame(log, columns=['register_id', 'pgre_move_id', 'action'])
L.to_excel('batch1_fix_applied.xlsx' if apply else 'batch1_fix_dryrun.xlsx', index=False)
print(L.action.str.split(':').str[0].value_counts().to_dict())
