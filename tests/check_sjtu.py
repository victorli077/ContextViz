"""Two live requests with synthetic evidence. Start sjtu.py first."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

import agent
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='msedge',headless=True)
    page=browser.new_page()
    page.goto('http://127.0.0.1:8766/')
    page.wait_for_function('!busy && info.online',timeout=60000)
    print('Workspace',page.evaluate('info.classifier'))
    def request(payload):
        return page.evaluate("""async data=>{
            try{return await post('model',data)}catch(e){return {error:e.message}}
        }""",payload)
    text=request(dict(context=dict(question='请根据第7条绘制柱状图，横轴标签用甲、乙、丙，单位为秒。',evidence=[[7,'甲耗时12秒，乙耗时27秒，丙耗时19秒。']])))
    print('deepseek-chat',json.dumps(text,ensure_ascii=False)[:450])
    spec=text.get('spec') or {}
    ok=spec.get('refs')==[7] and spec.get('kind')=='bar' and spec.get('labels')==['甲','乙','丙'] and spec['series'][0][1]==[12,27,19]
    if ok:
        page.evaluate('s=>paint(s)',spec)
    if '401' in str(text):raise RuntimeError('Authorization failed')
    image=page.evaluate("""()=>paint({kind:'bar',title:'耗时（秒）',
        labels:['使用基础模型的第一组实验数据','使用上下文筛选机制的第二组实验数据','采用统一基线方案的第三组实验数据'],
        series:[['耗时',[13,47,32]]]}).url""")
    vision=request(dict(image=image,context=dict(task='回答中先写出最高柱子的数值，再检查横轴标签是否互相遮挡，给出修复方案。')))
    print('qwen',json.dumps(vision,ensure_ascii=False)[:450])
    fix=vision.get('fix')
    seen='47' in str(vision.get('answer'))
    repaired=False
    if fix in ('wide','horizontal'):
        repaired=page.evaluate("""async fix=>{
          const s={kind:'bar',title:'耗时（秒）',labels:['使用基础模型的第一组实验数据','使用上下文筛选机制的第二组实验数据','采用统一基线方案的第三组实验数据'],series:[['耗时',[13,47,32]]]}
          const before=await inspect(paint(s))
          s[fix]=true
          return before.length>0 && !(await inspect(paint(s))).length
        }""",fix)
    print(dict(text_ok=ok,vision_read=seen,repair_ok=repaired))
    browser.close()
    if not (ok and seen and repaired):raise SystemExit(1)
