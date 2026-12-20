"""Browser smoke tests with ephemeral selections only. No participant data written."""
from pathlib import Path
import sys
D=Path(__file__).resolve().parent
sys.path.insert(0,str(D.parent/'.runtime'))
from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
    b=pw.chromium.launch(channel='msedge',headless=True)
    p=b.new_page()
    errors=[]
    p.on('pageerror',lambda err:errors.append(str(err)))
    p.set_default_timeout(3500)
    p.goto((D/'盲标/A.html').as_uri())
    assert p.evaluate('items.length')==288
    p.evaluate("""()=>{for(let name of ['label','data','charts','complexity']) document.querySelector('[name='+name+']').click();document.querySelector('#save').click()}""")
    assert '1 / 288' in p.locator('#statusText').inner_text()
    p.goto((D/'study.html').as_uri())
    p.fill('input','01')
    p.locator('button').click()
    p.evaluate("""()=>{document.querySelectorAll('select').forEach((e,i)=>e.value=String(i%3));document.querySelector('button').click()}""")
    assert p.evaluate('trials.length')==18
    p.evaluate("""()=>{for(let j=0;j<18;j++){
      document.querySelector('#response button').click()
      document.querySelectorAll('select').forEach(e=>e.value='1')
      document.querySelector('#response button').click()
    }}""")
    assert p.evaluate('answers.length')==18 and not errors,errors
    assert '下载匿名结果' in p.locator('main').inner_text()
    b.close()
    print('PASS: independent annotation and 18 trials. No responses retained.')
