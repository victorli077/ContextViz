"""Synthetic single-label baseline. No pickle, no sklearn needed at inference."""
import json, math, re
from pathlib import Path
from functools import lru_cache
from collections import Counter
DIR=Path(__file__).parent/'research'
labels=['流程','比较','趋势','上下文','解释','缺失']
patterns=['流程|步骤|顺序|分支|路径','对比|比较|排名|差异','趋势|曲线|每轮|变化','历史|以前|上下文|更正','解释|定义|原理','没给|缺少|忘记']
def rules(s):
    for i in [5,3,2,1,0,4]:
        if re.search(patterns[i],s):
            return labels[i]
    return '解释'

@lru_cache
def weights():
    return json.loads((DIR/'weights.json').read_text('utf8'))

@lru_cache(maxsize=1)
def _macbert(folder):
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
    torch.set_num_threads(6)
    tokenizer=AutoTokenizer.from_pretrained(folder,local_files_only=True)
    model=AutoModelForSequenceClassification.from_pretrained(folder,local_files_only=True,use_safetensors=True)
    return torch,tokenizer,model.eval()

def classify(s):
    import os
    if os.getenv('CONTEXTVIZ_CLASSIFIER','').lower()=='macbert':
        torch,tokenizer,model=_macbert(DIR/'macbert')
        with torch.inference_mode():
            x=tokenizer(s,max_length=256,truncation=True,return_tensors='pt')
            i=model(**x).logits.argmax(-1).item()
        return model.config.id2label[i]
    return predict(s)

def predict(s):
    if not (DIR/'weights.json').exists():
        return rules(s)
    w=weights()
    s=re.sub(r'\s\s+',' ',s.lower())
    c=Counter(s[i:i+n] for n in (1,2) for i in range(len(s)-n+1))
    x={w['v'][t]:v*w['idf'][w['v'][t]] for t,v in c.items() if t in w['v']}
    norm=math.sqrt(sum(v*v for v in x.values())) or 1
    return max(w['coef'],key=lambda k:w['bias'][k]+sum(w['coef'][k][i]*v/norm for i,v in x.items()))

def train():
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import classification_report
    import random
    DIR.mkdir(exist_ok=True)
    subjects='文本分类 情感识别 机器翻译 推荐系统 序列标注 短评分析 主题建模 图像识别 对话生成 语料清洗'.split()
    prompts=[
    '说明{}的步骤|梳理{}的执行流程|{}失败后如何重试|列出{}的分支路径|{}先做什么再做什么|画出{}的处理顺序|{}遇到异常怎么回退|展示{}的判断条件和去向',
    '对比{}模型的准确率|比较{}各组耗时|{}哪种模型更快|列出{}的性能排名|{}各方案得分差异|{}哪个指标最高|横向分析{}的结果|比较{}的三种配置',
    '看{}每轮损失|{}随时间如何变化|展示{}的训练曲线|分析{}逐日趋势|{}在哪一轮开始回升|追踪{}历年增长|按月份绘制{}的变化|{}指标是否逐渐收敛',
    '恢复{}早期要求|{}之前的决定有哪些|追溯{}的数据来源|{}历史上更正了什么|{}现在的目标是什么|回顾{}上下文|{}之前的限制还有效吗|接着上次的{}讨论',
    '介绍{}的定义|什么是{}|解释{}原理|{}有哪些用途|{}是什么意思|一句话概括{}|简单介绍{}背景|{}为什么重要',
    '想对比{}但没给数值|{}数据缺少一半|{}记录忘记上传|{}暂时没有结果|{}的数字还没测|{}尚未提供实验记录|缺少{}的单位|{}数据待补充']
    rows=[]
    rng=random.Random(42)
    for label,p in zip(labels,prompts):
        groups=p.split('|')
        rng.shuffle(groups)
        for i,template in enumerate(groups):
            for subject in subjects:
                for prefix in ['请','帮我看看，']:
                    rows.append(dict(text=prefix+template.format(subject),label=label,group=template,
                                     split='train' if i<6 else 'dev' if i==6 else 'test',reviewed=False))
    (DIR/'synthetic.jsonl').write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in rows),'utf8')
    def split(name):
        return zip(*[(r['text'],r['label']) for r in rows if r['split']==name])
    X,y=split('train')
    vec=TfidfVectorizer(analyzer='char',ngram_range=(1,2))
    clf=LogisticRegression(max_iter=500).fit(vec.fit_transform(X),y)
    w=dict(v=vec.vocabulary_,idf=vec.idf_.tolist(),coef=dict(zip(clf.classes_,clf.coef_.tolist())),bias=dict(zip(clf.classes_,clf.intercept_.tolist())))
    (DIR/'weights.json').write_text(json.dumps(w,ensure_ascii=False,default=int),'utf8')
    weights.cache_clear()
    T,Y=split('test')
    assert list(clf.predict(vec.transform(T)))==list(map(predict,T))
    report={f.__name__:classification_report(Y,list(map(f,T)),output_dict=True,zero_division=0) for f in (rules,predict)}
    (DIR/'synthetic_metrics.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
    print({k:v['macro avg']['f1-score'] for k,v in report.items()})

if __name__=='__main__':
    train()
