import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

import agent, threading, uvicorn, json
from playwright.sync_api import sync_playwright

server=uvicorn.Server(uvicorn.Config(agent.app,host='127.0.0.1',port=8765,log_level='error'))
threading.Thread(target=server.run,daemon=True).start()
errors=[]
with sync_playwright() as pw:
    b=pw.chromium.launch(channel="msedge",headless=True)
    p=b.new_page(viewport={'width':1440,'height':940})
    p.set_default_timeout(6000)
    p.on('pageerror',lambda e:errors.append(str(e)))
    p.on('dialog',lambda d:(errors.append(d.message),d.dismiss()))
    p.goto(agent.URL)
    def ready():
        p.wait_for_function("!busy")
        assert not errors,errors
    def click(sel):
        p.locator(sel).first.click()
        ready()
    def value(s):
        return p.evaluate(s)
    ready()
    p.screenshot(path="preview.png",full_page=True)
    print(value("current()"))
    assert value("current().series[0][1]")==[.81,.83]
    click('text=#77 E02')
    assert .85 in value("current().series[0][1]")
    click('#end')
    click('text=降序并高亮')
    assert value("current().series[0][1]")==[.83,.81]
    click('#flowTab')
    assert '已更新 #77' in p.locator('#flow').inner_text()
    p.screenshot(path="context-flow.png",full_page=True)
    for i in ['双折线','流程图 ·','图片纠错']:
        click('text=更多示例')
        click('#body button:has-text("'+i+'")')
        print(value("current()"))
        assert not value('current().warning')
    assert value("current().horizontal && !current().warning && state.versions.at(-2).warning")
    p.screenshot(path="repair.png",full_page=True)
    click('text=读取图片')
    p.locator('dialog input').set_input_files('repair.png')
    p.locator('dialog:has-text("像素")').wait_for()
    click('#close')
    click('#importBtn')
    p.locator('dialog textarea').fill('用户：项目目标是研究情感分析。\n助手：A=81 B=86')
    click('text=新建工作区')
    assert value('current().series[0][1]')==[81,86]
    click('#importBtn')
    p.locator('dialog textarea').fill('用户：项目要求：仅使用验证集。')
    click('text=追加为新会话')
    assert value('info.facts.length')==2
    p.reload()
    ready()
    assert value('state.rows.length')==3
    with p.expect_popup() as popup:
        click('#map')
    popup.value.wait_for_load_state()
    print(popup.value.title())
    click('#settings')
    p.locator('#body select').nth(2).select_option('manual')
    click('#close')
    click('#demo')
    assert value('!current()')
    click('#tools button:has-text("生成图表")')
    assert value('current().kind')=='bar'
    cases=value(Path('src/research/bench.js').read_text('utf8'))
    summary={k:sum(c[k] for c in cases) for k in ['initial','final','unchanged','changes']}
    print(summary)
    Path('src/research/visual.json').write_text(json.dumps(dict(summary=summary,cases=cases),indent=2),'utf8')
    assert summary['unchanged']==100 and summary['initial']>summary['final']
    # Mock the extension API and two visible message elements, no account involved.
    p.set_content('<button>read</button><div id="status"></div><div data-message-author-role="user">hello</div><div data-message-author-role="assistant">A=1 B=2</div>')
    p.evaluate("""()=>{
      window.chrome.tabs={query:async()=>[{id:1,url:'https://chatgpt.com/'}],create:async()=>({id:2}),get:async()=>({status:'complete'}),update:async()=>{}}
      window.chrome.scripting={executeScript:async o=>{
        if(o.target.tabId===1)return [{result:o.func()}]
        window.captured=o.args[0]
      }}
    }""")
    p.add_script_tag(path='src/extension/popup.js')
    p.locator('button').click()
    p.wait_for_function('window.captured?.length===2')
    assert value("captured[1].role")=='assistant'
    b.close()
server.should_exit=True
print('UI OK')
