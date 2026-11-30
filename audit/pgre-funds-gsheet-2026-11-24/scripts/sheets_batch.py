"""POST a spreadsheets.batchUpdate body (stdin) with the rclone gdrive OAuth token. usage: sheets_batch.py <spreadsheetId>"""
import json, subprocess, sys, urllib.request, urllib.error
subprocess.run(['rclone', 'about', 'gdrive:'], capture_output=True)          # refreshes the token in rclone.conf
tok = json.loads(json.loads(subprocess.run(['rclone', 'config', 'dump'], capture_output=True, text=True).stdout)['gdrive']['token'])['access_token']
req = urllib.request.Request(f'https://sheets.googleapis.com/v4/spreadsheets/{sys.argv[1]}:batchUpdate', data=sys.stdin.buffer.read(),
                             headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json'})
try:
    r = json.load(urllib.request.urlopen(req, timeout=300))
    print('OK replies', len(r.get('replies', [])))
except urllib.error.HTTPError as e:
    print('HTTP', e.code, e.read().decode()[:1500])
