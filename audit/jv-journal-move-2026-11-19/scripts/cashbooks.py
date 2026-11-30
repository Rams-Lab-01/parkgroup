"""Cash-book rows from PGD-Funds (4).xlsx for an existence check of PGRE cash lines (amount, date within 7 days)."""
import openpyxl, datetime, warnings, collections
warnings.filterwarnings('ignore')
SHEETS = ['Cash Account', 'Cash-Deca-PBR1', 'Cash-Deca-PBR2', 'CASH_PGS_HO', 'PGS Cash-Accounts', 'Cash-Camille', 'PII-Cash', 'Cash-Umer', 'PI June to Aug 24']
def _d(v):
    if isinstance(v, datetime.datetime): return v.date()
    try: return datetime.date.fromisoformat(str(v)[:10])
    except Exception: return None
def _n(v): return float(v) if isinstance(v, (int, float)) else 0.0
def load():
    wb = openpyxl.load_workbook(r"C:/Parkgroup Data/PGD-Funds (4).xlsx", read_only=True, data_only=True); rows = []
    for sh in SHEETS:
        hdr = None
        for k, r in enumerate(wb[sh].iter_rows(values_only=True), 1):
            if hdr is None:
                if r and any(str(x).strip().lower() == 'description' for x in r if x): hdr = {str(x).strip().lower(): j for j, x in enumerate(r) if x}
                continue
            g = lambda *ns: next((r[hdr[n]] for n in ns if n in hdr and hdr[n] < len(r)), None)
            dt = _d(g('trx date', 'date', 'accounting date', 'value date', 'transaction date'))
            a = g('amount')
            amt = _n(a) if isinstance(a, (int, float)) else (_n(g('inflows')) - _n(g('outflows', 'outflows (pgd)', 'outflows (pgs)')) or _n(g('debit')) - _n(g('credit')))
            if dt and amt: rows.append(dict(sheet=sh, row=k, date=dt, amt=round(abs(amt), 2), desc=str(g('description') or '')[:60]))
    return rows
