"""Read only complete session exports. Average over people, not pooled trials."""
import json,sys,statistics as stats
from pathlib import Path
def summarize(folder):
    people={}
    for file in Path(folder).glob('study-*.json'):
        x=json.loads(file.read_text('utf8'))
        pid=x['person']
        if pid in people or not (1<=int(pid)<=16):raise ValueError('编号重复或越界')
        rows=x['answers']
        assert len(rows)==18 and len(x['settings'])==6 and all(i in [0,1,2] for i in x['settings'])
        for r in rows:
            assert 1<=r['intrusion']<=5 and r['ms']>0 and r['block'] in range(3)
            assert all(isinstance(r[k],bool) for k in ['correct','wantAuto','opened','automatic'])
            assert r['automatic']==(r['policy']=='auto' or (r['policy']=='personal' and x['settings'][r['k']]==0))
        assert all(len({r['policy'] for r in rows if r['block']==j})==1 for j in range(3))
        people[pid]={}
        for policy in ['manual','auto','personal']:
            group=[r for r in rows if r['policy']==policy]
            assert sorted(r['k'] for r in group)==list(range(6))
            people[pid][policy]=dict(agreement=stats.mean(r['wantAuto']==r['automatic'] for r in group),
                unwanted_per_trial=stats.mean(r['automatic'] and not r['wantAuto'] for r in group),
                accuracy=stats.mean(r['correct'] for r in group),median_seconds=stats.median(r['ms'] for r in group)/1000,
                intrusion=stats.mean(r['intrusion'] for r in group))
    if not people:raise ValueError('没有参与者记录')
    first=next(iter(people.values()))
    means={p:{m:stats.mean(v[p][m] for v in people.values()) for m in first[p]} for p in first}
    return dict(n=len(people),status='达到计划人数' if len(people)>=12 else '未达到计划人数',means=means,people=people)
if __name__=='__main__':
    print(json.dumps(summarize(sys.argv[1]),ensure_ascii=False,indent=2))
