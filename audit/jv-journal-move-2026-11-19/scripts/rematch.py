"""Move entries whose lines are fully matched one-to-one (e.g. a commission payment matched to its bill),
then re-match exactly the same line pairs and check the other entry (the bill) ends in the same state.
Pairs come from rematch_plan.json {move_id: [[our_line, their_line], ...]} (built live 19-Nov).
Usage: py rematch.py plan|apply <id,id,...|all>"""
import json, sys, os, datetime
mode, which = sys.argv[1], sys.argv[2]; sys.argv = ['x']
from mover import call, RPC, DB, UID, KEY, target, snap, fingerprint, MOVES, note, requirement

PLAN = {int(k): v for k, v in json.load(open('rematch_plan.json')).items()}
ALLOWED_PAIRS = {tuple(sorted(p)) for v in PLAN.values() for p in v}


def reconcile(pair):
    assert tuple(sorted(pair)) in ALLOWED_PAIRS, pair  # only the exact pairs recorded before the move
    return RPC.execute_kw(DB, UID, KEY, 'account.move.line', 'reconcile', [list(pair)])


def pair_state(pair):
    ls = call('account.move.line', 'read', list(pair), fields=['move_id', 'matching_number', 'full_reconcile_id', 'amount_residual', 'reconciled'])
    return ls


def other_moves(pairs):
    ids = sorted({l['move_id'][0] for p in pairs for l in pair_state(p)})
    return {m['id']: m for m in call('account.move', 'read', ids, fields=['name', 'state', 'payment_state', 'amount_residual'])}


def run(ids, apply):
    log = []
    for mid in ids:
        pairs = PLAN[mid]; t, kind = target(mid); m, ls = snap(mid)
        before_pairs = [pair_state(p) for p in pairs]
        ok_before = all(len({l['matching_number'] for l in s}) == 1 and all(l['full_reconcile_id'] for l in s) for s in before_pairs)
        theirs = {k: v for k, v in other_moves(pairs).items() if k != mid}
        rec = dict(id=mid, old_name=m['name'], to=t['name'] if t else None, pairs=pairs,
                   other_entries_before={v['name']: [v['payment_state'], v['amount_residual']] for v in theirs.values()})
        if not (t and m['state'] == 'posted' and m['journal_id'][1] == 'Journal Voucher' and ok_before):
            rec['result'] = 'SKIPPED'; log.append(rec); print('SKIP', mid, m['name']); continue
        if not apply:
            rec['result'] = 'PLAN'; log.append(rec)
            print('PLAN', m['name'], '->', t['name'], '| re-match', len(pairs), 'pair(s) with', ', '.join(rec['other_entries_before'])); continue
        fp0, new_ref = fingerprint(ls), f"Was {m['name']}" + (f" - {m['ref']}" if m['ref'] else '')
        try:
            call('account.move', 'button_draft', [mid])
            call('account.move', 'write', [mid], {'name': '/', 'journal_id': t['id'], 'ref': new_ref})
            call('account.move', 'action_post', [mid])
        except Exception as e:  # restore journal/number, repost, re-match
            m2, _ = snap(mid)
            if m2['state'] == 'draft':
                if m2['journal_id'][0] != m['journal_id'][0] or m2['name'] != m['name']:
                    call('account.move', 'write', [mid], {'name': m['name'], 'journal_id': m['journal_id'][0], 'ref': m['ref'] or False})
                call('account.move', 'action_post', [mid])
            for p in pairs:
                if not all(l['full_reconcile_id'] for l in pair_state(p)): reconcile(p)
            rec.update(result='FAILED-RESTORED', error=str(e)[-400:]); log.append(rec); print('FAIL', m['name'], str(e)[-200:]); break
        errs = []
        for p in pairs:
            try:
                reconcile(p)
            except Exception as e:  # result marshalling can fail after commit: the read-back below decides
                errs.append(str(e)[-200:])
        m2, ls2 = snap(mid)
        after_pairs = [pair_state(p) for p in pairs]
        theirs2 = {k: v for k, v in other_moves(pairs).items() if k != mid}
        checks = dict(posted=m2['state'] == 'posted', journal=m2['journal_id'][0] == t['id'], new_number=m2['name'] not in ('/', m['name']),
                      ref=m2['ref'] == new_ref, lines_identical=fingerprint(ls2) == fp0,
                      rematched=all(len({l['matching_number'] for l in s}) == 1 and all(l['full_reconcile_id'] and l['reconciled'] for l in s) for s in after_pairs),
                      other_entries_same={v['name']: [v['payment_state'], v['amount_residual']] for v in theirs2.values()} == rec['other_entries_before'])
        good = all(checks.values())
        rec.update(new_name=m2['name'], checks=checks, reconcile_errors=errs, result='MOVED+REMATCHED' if good else 'CHECK-FAILED',
                   other_entries_after={v['name']: [v['payment_state'], v['amount_residual']] for v in theirs2.values()})
        if good:
            body, legs = note(MOVES[mid], t['name'], m['message_attachment_count'])
            body.insert(1, "Matching: this entry was matched to " + ', '.join(rec['other_entries_before']) +
                        ". Moving it removed the matching; the same lines were re-matched straight after and that entry's paid status is unchanged.")
            call('account.move', 'message_post', [mid], body='\n'.join(body))
        log.append(rec); print(rec['result'], m['name'], '->', m2['name'], '' if good else checks, errs or '')
        if not good: break
    return log


ids = sorted(PLAN) if which == 'all' else [int(x) for x in which.split(',')]
log = run(ids, mode == 'apply')
out = os.path.join('..', 'evidence', f"rematch_{mode}_{datetime.datetime.now():%H%M%S}.json")
json.dump(log, open(out, 'w'), indent=1, default=str); print(out)
