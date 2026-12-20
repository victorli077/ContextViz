"""Offline secondary analysis. No invented responses or cross-task identity links."""
from collections import defaultdict, Counter
from pathlib import Path
from hashlib import sha256,sha1
import csv,json,random,statistics,math
import openpyxl
D=Path(__file__).parent
repo=json.loads((D/'tree.json').read_text('utf8'))
path='Raw-Data/perTask_Ranking/ranking.xls'
if not (D/'ranking.xls').exists():
    import urllib.request
    raw=urllib.request.urlopen(f"https://raw.githubusercontent.com/gtvalab/ChartsEffectiveness/{repo['sha']}/{path}",timeout=180).read()
else:
    raw=(D/'ranking.xls').read_bytes()
assert sha1(b'blob '+str(len(raw)).encode()+b'\x00'+raw).hexdigest()==next(x['sha'] for x in repo['tree'] if x['path']==path)
from io import BytesIO
book=openpyxl.load_workbook(BytesIO(raw),read_only=True,data_only=True)
users=defaultdict(dict)
for row in book['Extremum'].values:
    if not row[0]:continue
    ranks={v.strip():row[i+1] for i,v in enumerate(row[:-1]) if isinstance(v,str) and v.strip() in ('Table','Bar Chart','Line Chart','Scatterplot','Pie Chart')}
    assert sorted(ranks.values())==[1,2,3,4,5]
    key=(row[2],row[4])
    pid=sha256(('ContextViz42/'+str(row[0])).encode()).hexdigest()
    assert key not in users[pid]
    users[pid][key]=ranks
assert len(users)==18 and all(len(x)==6 for x in users.values())
attrs=['Nominal','Numerical','Ordinal']
def preference(x,a,d):
    r=x[a,d]
    return int(r['Line Chart']<r['Bar Chart'])
def mean(x):return statistics.mean(x)
def vote(x):return int(mean(x)>.5)
def experiment(count,train,test,save=False):
    people=[users[h] for h in sorted(users)[:count]]
    profiles=[[preference(x,a,train) for a in attrs] for x in people]
    default=vote([v for profile in profiles for v in profile])
    contextual=[vote([p[i] for p in profiles]) for i in range(3)]
    rows=[]
    for j,(user,profile) in enumerate(zip(people,profiles)):
        for i,a in enumerate(attrs):
            rows.append(dict(user=f'P{j+1:02}',attribute=a,observed=preference(user,a,test),
                             uniform=default,by_attribute=contextual[i],personal=vote(profile),matched=profile[i]))
    if save:
        with (D/'preferences.csv').open('w',encoding='utf-8-sig',newline='') as out:
            w=csv.DictWriter(out,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    scores={k:[int(r[k]==r['observed']) for r in rows] for k in ('uniform','by_attribute','personal','matched')}
    diffs=[mean(scores['matched'][i:i+3])-mean(scores['uniform'][i:i+3]) for i in range(0,len(rows),3)]
    rng=random.Random(42)
    bs=sorted(mean(rng.choices(diffs,k=count)) for _ in range(10000))
    pos=sum(v>0 for v in diffs);neg=sum(v<0 for v in diffs)
    p=min(1,2*sum(math.comb(pos+neg,i) for i in range(min(pos,neg)+1))/2**(pos+neg))
    return dict(n=count,train=train,test=test,trials=len(rows),hits={k:sum(v) for k,v in scores.items()},
                accuracy={k:mean(v) for k,v in scores.items()},matched_minus_uniform=mean(diffs),bootstrap95=[bs[249],bs[9749]],
                better=pos,equal=count-pos-neg,worse=neg,sign_test_p=p)
result=dict(source=f"https://github.com/gtvalab/ChartsEffectiveness/blob/{repo['sha']}/{path}",sha256=sha256(raw).hexdigest(),
            primary=experiment(16,'CarData','MovieData',True),all18=experiment(18,'CarData','MovieData'),
            reversed16=experiment(16,'MovieData','CarData'))
(D/'preferences.json').write_text(json.dumps(result,indent=2),'utf8')
print(result)
