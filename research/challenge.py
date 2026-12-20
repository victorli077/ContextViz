"""Post-training diagnostic, authored by AI. Never use to tune the reported checkpoint."""
import sys,json,os
from pathlib import Path
D=Path(__file__).parent
sys.path.insert(0,str(D.parent))
os.environ['CONTEXTVIZ_CLASSIFIER']='macbert'
import agent,scenes
from sklearn.metrics import f1_score
tests={
'趋势':['我在第几次迭代开始过拟合的？','前十个 epoch 还在往下走吗','按季度看看访问量是不是越来越少','帮我把这周每天的预测值连起来','学习率衰减到什么时候就不动了','每天的新增注册人数是涨还是跌'],
'比较':['这批候选里面谁花的显存最少','训练三种架构各自要跑多久，放一起瞧瞧','列一下小模型和大模型各自跑了几秒','我想知道哪个分词器占用内存最多','甲乙丙这三组差了几个点','不同学院的及格率能不能排个序'],
'流程':['用户点支付之后后台是怎么走的','说说从录入到入库都经历啥','把网络超时后再次请求的逻辑展开','验证码不对就回去重输，对了就进入主页，画给我','从收到工单一直到关闭怎么操作','告诉我清洗完语料后紧接着干什么'],
'缺失':['数据表我下次再发，现在还画不了吧','我只有名称，没有对应分数','第二组漏填了，你先别算平均值','另外两个模型还在跑，怎么展示空位','横轴到底是秒还是分钟我也不清楚','不知道具体多少，就记得大概提高了一些'],
'解释':['反向传播到底是个啥','能用白话说说自注意力吗','为什么要把词变成向量','通俗点讲，什么叫做梯度爆炸','给初中生讲讲大语言模型','正则化有什么用啊'],
'上下文':['咱们一开始为啥放弃那个版本来着','帮我找找这句话最早是谁说的','上次说不能碰的那部分数据是哪份','把刚才改过的结论再发一遍','那个约定到现在还算数不','新开聊天之后帮我接上昨天的工作']
}
rows=[dict(text=t,label=k,rules=scenes.rules(t),tfidf=scenes.predict(t),macbert=scenes.classify(t)) for k,qs in tests.items() for t in qs]
metrics={key:dict(correct=sum(r[key]==r['label'] for r in rows),macro_f1=f1_score([r['label'] for r in rows],[r[key] for r in rows],average='macro')) for key in ['rules','tfidf','macbert']}
print(metrics)
(D/'challenge.json').write_text(json.dumps(dict(metrics=metrics,items=rows),ensure_ascii=False,indent=2),'utf8')
