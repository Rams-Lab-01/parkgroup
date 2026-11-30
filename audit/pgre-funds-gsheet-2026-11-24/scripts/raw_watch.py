"""Watch treasury's raw PGD-Funds.xlsx (Drive, owner sarmadseemab, read access only) and log what changed and who saved it
into the private audit book (owner account only): tabs RAW FILE RUNS and RAW FILE CHANGES. Never writes to the raw file.

Every run: Drive metadata (md5, modified time, last saver). Unchanged -> nothing. Changed -> download a copy, compare with
the previous copy:
  account sheets (pgf_checks.SHEETS): line by line (date, description, inflow, outflow) - Added / Removed / Changed
  FUNDS POSITION: values (balances) cell by cell
  every other sheet: typed values and formulas cell by cell (more than CAP changes in one sheet = one 'Bulk' row)
Attention: no date, back-dated (>7 days old), past line edited or removed, large (>= 100,000), typed into a total row.
VPS cron, every 10 min:  */10 * * * * cd /root/n8n-ops/pgd && flock -n /tmp/raw_watch.lock python3 raw_watch.py >> raw_watch.log 2>&1
first run: python3 raw_watch.py --baseline <earlier copy.xlsx> <its Drive modifiedTime>
"""
import glob, gzip, json, os, re, sys, urllib.parse, urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from openpyxl import load_workbook
import audit_trail as A
import pgf_checks as P

RAW = '1zmKkMnPvHdsagOctn1cUPT5vnV-Puw1O'
HERE = os.path.dirname(os.path.abspath(__file__))
STATE, COPIES = os.path.join(HERE, 'raw_watch_state.json.gz'), os.path.join(HERE, 'tfile')
CAP, KEEP, LARGE = 200, 40, 100000
TABS = {'RAW FILE RUNS': ['Checked (Dubai)', 'File saved (Dubai)', 'Saved by', 'Other editors since last check', 'Lines added',
                          'Lines removed', 'Lines changed', 'Other cells changed', 'Funds Available before', 'Funds Available after',
                          'Change', 'Needs attention'],
        'RAW FILE CHANGES': ['Checked (Dubai)', 'Saved by', 'Sheet', 'Row / cell', 'Change', 'Date', 'Description / party',
                             'Inflow', 'Outflow', 'Old -> new', 'Attention']}
UTC = timezone.utc
dub = lambda t: round((t + timedelta(hours=4) - datetime(1899, 12, 30, tzinfo=UTC)).total_seconds() / 86400, 6)
iso = lambda s: datetime.fromisoformat(s.replace('Z', '+00:00'))


def meta():
    return A.api(f'https://www.googleapis.com/drive/v3/files/{RAW}?supportsAllDrives=true&fields='
                 'md5Checksum,modifiedTime,lastModifyingUser(displayName,emailAddress)')


def editors(since, until):
    try:
        r = A.api(f'https://www.googleapis.com/drive/v3/files/{RAW}/revisions?pageSize=200&fields=revisions(modifiedTime,lastModifyingUser(displayName,emailAddress))')
    except Exception:
        return ''
    who = {}
    for x in r.get('revisions', []):
        if since < x['modifiedTime'] <= until:
            u = x.get('lastModifyingUser', {})
            who[u.get('emailAddress') or u.get('displayName') or '?'] = 1
    return ', '.join(who)


def download(mod):
    os.makedirs(COPIES, exist_ok=True)
    path = os.path.join(COPIES, 'raw_' + mod[:16].replace(':', '').replace('-', '').replace('T', '_') + '.xlsx')
    req = urllib.request.Request(f'https://www.googleapis.com/drive/v3/files/{RAW}?alt=media&supportsAllDrives=true',
                                 headers={'Authorization': 'Bearer ' + A.TOK})
    open(path, 'wb').write(urllib.request.urlopen(req, timeout=600).read())
    for old in sorted(glob.glob(os.path.join(COPIES, 'raw_*.xlsx')))[:-KEEP]:
        os.remove(old)
    return path


def txt(v):
    if isinstance(v, datetime):
        return v.strftime('%Y-%m-%d %H:%M') if v.hour or v.minute else v.strftime('%Y-%m-%d')
    if isinstance(v, float):
        return f'{v:.6f}'.rstrip('0').rstrip('.')
    return '' if v is None else str(v)


def snapshot(path):
    lines, broken = [], []
    for sh in P.SHEETS:                      # one sheet at a time, so a renamed / re-laid-out sheet does not stop the rest
        keep, P.SHEETS = P.SHEETS, {sh: None}
        try:
            lines += P.parse(path)
        except Exception as e:
            broken.append(f'{sh}: {str(e)[:80]}')
        finally:
            P.SHEETS = keep
    for x in lines:
        x['date'] = x['date'].strftime('%Y-%m-%d') if x['date'] else ''
    cells, fp, funds = {}, {}, None
    wb = load_workbook(path, read_only=True)                     # typed values + formulas
    for ws in wb.worksheets:
        if ws.title in P.SHEETS:
            continue
        for r, row in enumerate(ws.iter_rows(values_only=True), 1):
            for c, v in enumerate(row, 1):
                if v not in (None, ''):
                    cells[f'{ws.title}!{A.col(c - 1)}{r}'] = txt(v)
    wb.close()
    wb = load_workbook(path, read_only=True, data_only=True)    # FUNDS POSITION as people see it
    if 'FUNDS POSITION' in wb.sheetnames:
        for r, row in enumerate(wb['FUNDS POSITION'].iter_rows(values_only=True), 1):
            for c, v in enumerate(row, 1):
                if v not in (None, ''):
                    fp[f'{A.col(c - 1)}{r}'] = txt(v)
            if funds is None and any(isinstance(v, str) and v.strip().lower().startswith('funds available') for v in row):
                funds = next((v for v in row[4:5] if isinstance(v, (int, float))), None)
    wb.close()
    return {'lines': lines, 'cells': cells, 'fp': fp, 'funds': funds, 'broken': broken}


def attention(x, change, today):
    a = []
    if not x['date']:
        a.append('no date')
    elif change == 'Added' and x['date'] < (today - timedelta(days=7)).strftime('%Y-%m-%d'):
        a.append('back-dated')
    elif change in ('Removed', 'Changed') and x['date'] < (today - timedelta(days=7)).strftime('%Y-%m-%d'):
        a.append('past entry edited' if change == 'Changed' else 'past entry removed')
    if max(x['inflow'], x['outflow']) >= LARGE:
        a.append('large')
    return ', '.join(a)


def compare(old, new, run, who, today):
    out = []
    key = lambda x: (x['sheet'], x['date'], x['net'], re.sub(r'\s+', ' ', x['desc'].lower()))
    left = Counter(key(x) for x in old['lines'])
    add = []
    for x in new['lines']:
        if left[key(x)]:
            left[key(x)] -= 1
        else:
            add.append(x)
    pool = defaultdict(list)
    for x in old['lines']:
        if left[key(x)]:
            left[key(x)] -= 1
            pool[(x['sheet'], x['row'])].append(x)
    line = lambda x, ch, det: [run, who, x['sheet'], x['row'], ch, x['date'], (x['desc'] + (' / ' + x['party'] if x['party'] else ''))[:200],
                               x['inflow'] or '', x['outflow'] or '', det, attention(x, ch, today)]
    n = Counter()
    for x in add:
        o = pool.get((x['sheet'], x['row']))
        if o:                                     # same sheet and row -> an edit of that line
            o = o.pop(0)
            det = '; '.join(f'{k}: {txt(o[k]) or "blank"} -> {txt(x[k]) or "blank"}' for k in ('date', 'desc', 'inflow', 'outflow') if o[k] != x[k])
            ch = 'Changed'
            row = line(x, ch, det)
            row[10] = ', '.join(filter(None, [attention(o, ch, today), row[10]]))
        else:
            ch, row = 'Added', line(x, 'Added', '')
        out.append(row); n[ch] += 1
    for v in pool.values():
        for o in v:
            out.append(line(o, 'Removed', 'line no longer in the file')); n['Removed'] += 1
    other = 0
    for label, a, b in (('', old['cells'], new['cells']), ('FUNDS POSITION (values)!', old['fp'], new['fp'])):
        per = defaultdict(list)
        for k in sorted(set(a) | set(b)):
            if a.get(k, '') != b.get(k, ''):
                sh, ref = (label + k).rsplit('!', 1)
                per[sh].append([run, who, sh, ref, 'Added' if k not in a else 'Cleared' if k not in b else 'Edited', '', '', '', '',
                                f"{a.get(k, '') or 'blank'} -> {b.get(k, '') or 'blank'}"[:500], ''])
        for sh, rows in per.items():
            other += len(rows)
            out += rows if len(rows) <= CAP else [[run, who, sh, '', f'Bulk: {len(rows)} cells', '', '', '', '', 'too many to list one by one (rows inserted / sorted / pasted?)', 'bulk change']]
    return out, n, other


def ensure_tabs(sid):
    have = {s['properties']['title'] for s in A.api(f'https://sheets.googleapis.com/v4/spreadsheets/{sid}?fields=sheets.properties.title')['sheets']}
    for t, h in TABS.items():
        if t in have:
            continue
        r = A.api(f'https://sheets.googleapis.com/v4/spreadsheets/{sid}:batchUpdate',
                  {'requests': [{'addSheet': {'properties': {'title': t, 'gridProperties': {'frozenRowCount': 1}, 'tabColorStyle': {'rgbColor': {'red': .86, 'green': .15, 'blue': .15}}}}}]})
        g = r['replies'][0]['addSheet']['properties']['sheetId']
        put(sid, t, [h], 'A1')
        navy = {'backgroundColor': {'red': .125, 'green': .19, 'blue': .41}, 'textFormat': {'bold': True, 'foregroundColor': {'red': 1, 'green': 1, 'blue': 1}}}
        reqs = [{'repeatCell': {'range': {'sheetId': g, 'startRowIndex': 0, 'endRowIndex': 1}, 'cell': {'userEnteredFormat': navy}, 'fields': 'userEnteredFormat(backgroundColor,textFormat)'}}]
        for c in ([0, 1] if t == 'RAW FILE RUNS' else [0]):
            reqs.append({'repeatCell': {'range': {'sheetId': g, 'startRowIndex': 1, 'startColumnIndex': c, 'endColumnIndex': c + 1},
                                        'cell': {'userEnteredFormat': {'numberFormat': {'type': 'DATE_TIME', 'pattern': 'dd-mmm-yyyy hh:mm'}}}, 'fields': 'userEnteredFormat.numberFormat'}})
        num = [8, 9, 10] if t == 'RAW FILE RUNS' else [7, 8]
        for c in num:
            reqs.append({'repeatCell': {'range': {'sheetId': g, 'startRowIndex': 1, 'startColumnIndex': c, 'endColumnIndex': c + 1},
                                        'cell': {'userEnteredFormat': {'numberFormat': {'type': 'NUMBER', 'pattern': '#,##0.00;[Red](#,##0.00)'}}}, 'fields': 'userEnteredFormat.numberFormat'}})
        w = [130, 130, 170, 200, 90, 90, 90, 110, 140, 140, 120, 110] if t == 'RAW FILE RUNS' else [130, 170, 150, 80, 90, 95, 320, 110, 110, 420, 160]
        reqs += [{'updateDimensionProperties': {'range': {'sheetId': g, 'dimension': 'COLUMNS', 'startIndex': i, 'endIndex': i + 1},
                                                'properties': {'pixelSize': x}, 'fields': 'pixelSize'}} for i, x in enumerate(w)]
        if t == 'RAW FILE CHANGES':
            reqs.append({'addConditionalFormatRule': {'index': 0, 'rule': {'ranges': [{'sheetId': g, 'startRowIndex': 1, 'startColumnIndex': 0, 'endColumnIndex': 11}],
                         'booleanRule': {'condition': {'type': 'CUSTOM_FORMULA', 'values': [{'userEnteredValue': '=$K2<>""'}]}, 'format': {'backgroundColor': {'red': .99, 'green': .89, 'blue': .89}}}}}})
        A.api(f'https://sheets.googleapis.com/v4/spreadsheets/{sid}:batchUpdate', {'requests': reqs})


def put(sid, tab, rows, at=None):
    """RAW input: text from the raw file is stored as text, never run as a formula."""
    q = urllib.parse.quote(f"'{tab}'!{at or 'A1'}")
    if at:
        A.api(f'https://sheets.googleapis.com/v4/spreadsheets/{sid}/values/{q}?valueInputOption=RAW', {'values': rows}, 'PUT')
    else:
        for i in range(0, len(rows), 2000):
            A.api(f'https://sheets.googleapis.com/v4/spreadsheets/{sid}/values/{q}:append?valueInputOption=RAW&insertDataOption=OVERWRITE',
                  {'values': rows[i:i + 2000]})


def main():
    now = datetime.now(UTC).replace(microsecond=0)
    sid = json.load(gzip.open(os.path.join(HERE, 'audit_state.json.gz'), 'rt'))['audit_id']
    st = json.load(gzip.open(STATE, 'rt')) if os.path.exists(STATE) else None
    if '--baseline' in sys.argv:
        path, mod = sys.argv[sys.argv.index('--baseline') + 1], sys.argv[sys.argv.index('--baseline') + 2]
        st = {'md5': '', 'modified': mod, **snapshot(path)}
        print('baseline from', path, 'lines', len(st['lines']), 'cells', len(st['cells']), 'funds', st['funds'], 'broken', st['broken'])
    m = meta()
    if st and m.get('md5Checksum') == st['md5']:
        print(now.isoformat(), 'unchanged'); return
    ensure_tabs(sid)
    path = download(m['modifiedTime'])
    new = snapshot(path)
    u = m.get('lastModifyingUser', {})
    who = u.get('emailAddress') or u.get('displayName') or 'not given by Google'
    run = dub(now)
    if not st:
        put(sid, 'RAW FILE RUNS', [[run, dub(iso(m['modifiedTime'])), who, '', 0, 0, 0, 0, '', new['funds'] or '', '', f"baseline: {len(new['lines'])} lines"]])
    else:
        rows, n, other = compare(st, new, run, who, now.replace(tzinfo=None))
        for b in new['broken']:
            rows.append([run, who, b.split(':')[0], '', 'Unreadable', '', '', '', '', b, 'sheet renamed or layout changed'])
        rows.sort(key=lambda r: (r[2], r[4], str(r[3])))
        fb, fa = st.get('funds'), new['funds']
        att = sum(1 for r in rows if r[10])
        put(sid, 'RAW FILE RUNS', [[run, dub(iso(m['modifiedTime'])), who, editors(st['modified'], m['modifiedTime']), n['Added'], n['Removed'],
                                    n['Changed'], other, fb if fb is not None else '', fa if fa is not None else '',
                                    round(fa - fb, 2) if isinstance(fa, (int, float)) and isinstance(fb, (int, float)) else '', att]])
        if rows:
            put(sid, 'RAW FILE CHANGES', rows)
        print(now.isoformat(), 'saved by', who, dict(n), 'other cells', other, 'attention', att, 'funds', fb, '->', fa)
    st = {'md5': m.get('md5Checksum', ''), 'modified': m['modifiedTime'], **new}
    json.dump(st, gzip.open(STATE + '.tmp', 'wt'))
    os.replace(STATE + '.tmp', STATE)


if __name__ == '__main__':
    main()
