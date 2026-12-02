import json,csv
exec(open('dup2.py').read().split("res=Counter()")[0])
cand=[int(x) for x in open('cand.txt').read().split(',')];cs=set(cand)
w=csv.writer(open('twins2.csv','w',newline=''))
for e in cand:
    t=[x for x in byk[okey(O[e])] if x not in cs]
    t.sort(key=lambda x:(not O[x]['b'],x))
    assert t,e
    w.writerow([e,t[0],'DUPLICATE'])
print('twins ok',len(cand))
