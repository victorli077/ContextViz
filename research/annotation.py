"""Generate blind review pages and merge only explicit, validated human exports."""
from pathlib import Path
import json,random,collections,sys,hashlib,csv
from sklearn.metrics import cohen_kappa_score
D=Path(__file__).parent
OUT=D/'盲标'
OUT.mkdir(exist_ok=True)
rows=[json.loads(s) for s in (D/'synthetic.jsonl').read_text('utf8').splitlines()]
ids={hashlib.sha256(r['text'].encode()).hexdigest()[:12]:r for r in rows}
assert len(ids)==960
rng=random.Random(42)
groups=collections.defaultdict(list)
for k,r in ids.items():groups[r['group']].append(k)
jobs={c:[] for c in 'ABCD'}
for keys in groups.values():
    rng.shuffle(keys)
    for i,k in enumerate(keys):
        jobs['ABCD'[i%4]].append(k)
        if i<4:jobs['ABCD'[(i+1)%4]].append(k)
for keys in jobs.values():rng.shuffle(keys)
assert all(len(keys)==len(set(keys))==288 for keys in jobs.values())
assert collections.Counter(collections.Counter(sum(jobs.values(),[])).values())=={1:768,2:192}
labels=['流程','比较','趋势','上下文','解释','缺失','不确定']
chart=['流程图','柱状图','折线图','上下文图','无需配图','待补充']
def write(p,x):
    p.write_text(json.dumps(x,ensure_ascii=False,indent=1),'utf8')
def pages():
    template=(D/'annotation.html').read_text('utf8')
    for person,keys in jobs.items():
        items=[[k,ids[k]['text']] for k in keys]
        (OUT/(person+'.html')).write_text(template.replace('@@PERSON@@',person).replace('@@ITEMS@@',json.dumps(items,ensure_ascii=False)),'utf8')
    with (D/'audit.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f);writer.writerow(['id','文本','预标签','分区','自动检查','人审状态'])
        for k,r in ids.items():
            flag='需结合前文判断数据充分性' if r['label'] in ['比较','趋势'] else '补充数据与主意图区分' if r['label']=='缺失' else '待确认语义'
            writer.writerow([k,r['text'],r['label'],r['split'],flag,'未审核'])
def validate(a,final=False):
    if not (isinstance(a,dict) and a.get('label') in (labels[:-1] if final else labels)
            and a.get('complexity') in ['简单','复杂','不确定'] and a.get('data') in ['齐全','不足','不适用','不确定']
            and isinstance(a.get('charts'),list) and a['charts'] and set(a['charts'])<=set(chart)):
        raise ValueError('标注字段无效')
    return {**a,'charts':sorted(set(a['charts']))}
def merge(folder):
    bookmarks=collections.defaultdict(list)
    for person,keys in jobs.items():
        data=json.loads((folder/f'{person}.json').read_text('utf8'))
        if data['reviewer']!=person or set(data['answers'])!=set(keys):raise ValueError('缺少或多出标注 '+person)
        for k in keys:bookmarks[k].append(validate(data['answers'][k]))
    doubles=[(a[0]['label'],a[1]['label']) for a in bookmarks.values() if len(a)==2]
    conflicts={k:dict(text=ids[k]['text'],answers=a) for k,a in bookmarks.items() if a[0]!=a[-1] or any('不确定' in str(x) for x in a) or ids[k]['label']!=a[0]['label']}
    results=dict(overlap=len(doubles),agreement=sum(x==y for x,y in doubles)/len(doubles),
                 kappa=cohen_kappa_score(*zip(*doubles)),adjudicate=len(conflicts))
    write(folder/'agreement.json',results);write(folder/'conflicts.json',conflicts)
    print(results)
    decisions=folder/'decisions.json'
    if conflicts and not decisions.exists():return
    resolved=json.loads(decisions.read_text('utf8')) if conflicts else {}
    if set(resolved)!=set(conflicts):raise ValueError('请逐项裁决分歧')
    approved=[]
    for k,r in ids.items():
        a=validate(resolved.get(k,bookmarks[k][0]),True)
        if '不确定' in str(a):raise ValueError(k+' 未完成裁决')
        approved.append({**r,**a,'id':k,'reviewed':True,'review_count':len(bookmarks[k])})
    (folder/'reviewed.jsonl').write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in approved),'utf8')
if __name__=='__main__':
    if len(sys.argv)>1:merge(Path(sys.argv[1]))
    else:pages()
