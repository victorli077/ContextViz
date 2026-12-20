"""Offline fine-tuning. Select checkpoints by validation macro-F1 only."""
import argparse, json
from pathlib import Path
import torch
from transformers import AutoTokenizer, AutoModelForSequenceClassification, set_seed
from sklearn.metrics import classification_report, f1_score

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('model',type=Path)
    parser.add_argument('--data',type=Path,default=Path(__file__).with_name('synthetic.jsonl'))
    parser.add_argument('--output',type=Path,default=Path(__file__).with_name('macbert'))
    parser.add_argument('--epochs',type=int,default=5)
    parser.add_argument('--layers',type=int,default=2)
    parser.add_argument('--context',action='store_true')
    args=parser.parse_args()
    if not args.model.is_dir():
        parser.error('Provide a local model folder')
    torch.set_num_threads(6)
    set_seed(42)
    rows=[json.loads(t) for t in args.data.read_text('utf8').splitlines() if t.strip()]
    if args.context and not any(r.get('context') for r in rows):
        parser.error('Context comparison requires annotated history')
    groups={}
    for r in rows:
        if groups.setdefault(r['group'],r['split'])!=r['split']:
            raise ValueError('Split leakage')
    device='cuda' if torch.cuda.is_available() else 'cpu'
    labels=sorted({r['label'] for r in rows if r['split']=='train'})
    tok=AutoTokenizer.from_pretrained(args.model,local_files_only=True)
    net=AutoModelForSequenceClassification.from_pretrained(args.model,local_files_only=True,num_labels=len(labels),
        id2label=dict(enumerate(labels)),label2id={v:k for k,v in enumerate(labels)}).to(device)
    if not 1<=args.layers<=12: raise ValueError('layers 1..12')
    if args.layers<12:
        net.bert.embeddings.requires_grad_(False)
        net.bert.encoder.layer[:-args.layers].requires_grad_(False)
    opt=torch.optim.AdamW([p for p in net.parameters() if p.requires_grad],lr=4e-5)
    print('Trainable parameters',sum(p.numel() for p in net.parameters() if p.requires_grad))
    def batches(split):
        examples=[r for r in rows if r['split']==split]
        order=torch.randperm(len(examples)).tolist() if split=='train' else list(range(len(examples)))
        for i in range(0,len(order),24):
            b=[examples[k] for k in order[i:i+24]]
            x=tok([r['text'] for r in b],text_pair=[r.get('context','') for r in b] if args.context else None,
                  padding=True,truncation=True,max_length=256,return_tensors='pt').to(device)
            yield x,torch.tensor([labels.index(r['label']) for r in b],device=device)
    @torch.no_grad()
    def evaluate(split):
        net.eval()
        y,p=[],[]
        for x,target in batches(split):
            y.extend(target.tolist())
            p.extend(net(**x).logits.argmax(1).tolist())
        return y,p
    best=-1
    log=[]
    for epoch in range(args.epochs):
        net.train()
        for x,target in batches('train'):
            opt.zero_grad()
            net(**x,labels=target).loss.backward()
            opt.step()
        score=f1_score(*evaluate('dev'),average='macro',zero_division=0)
        log.append(float(score))
        if score>best:
            best=score
            net.save_pretrained(args.output)
            tok.save_pretrained(args.output)
        print(epoch+1,score)
    del opt,net
    net=AutoModelForSequenceClassification.from_pretrained(args.output,local_files_only=True).to(device)
    y,p=evaluate('test')
    report=classification_report(y,p,labels=list(range(len(labels))),target_names=labels,output_dict=True,zero_division=0)
    report.update(dev_macro_f1=log,best_epoch=log.index(best)+1,seed=42,layers=args.layers)
    print(report['macro avg'])
    (args.output/'predictions.jsonl').write_text(''.join(json.dumps(dict(r,prediction=labels[i]),ensure_ascii=False)+'\n' for r,i in zip((r for r in rows if r['split']=='test'),p)),'utf8')
    (args.output/'metrics.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
if __name__=='__main__':
    main()
