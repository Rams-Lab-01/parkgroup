import pandas as pd, pickle
f="C:/Parkgroup Data/PGD-Bank-Reconciliation-Report-17Nov2026.xlsx"
tabs={'stmt':'Bank Statement Transactions','odoo':'Odoo Bank Journal Transactions','matched':'Matched Transactions','ub':'Unmatched Bank Transactions','uo':'Unmatched Odoo Transactions','disc':'Discrepancies and Duplicates','timing':'Outstanding Timing Differences','final':'Final Reconciliation Summary'}
d={}
for k,t in tabs.items():
    d[k]=pd.read_excel(f,sheet_name=t,header=3) if k not in('disc','final') else pd.read_excel(f,sheet_name=t,header=None)
    print(k,d[k].shape, list(d[k].columns)[:15])
pickle.dump(d,open('rep.pkl','wb'))
