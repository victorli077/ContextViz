const names={line:'折线图',bar:'柱状图',flow:'流程图'}
let state=JSON.parse(localStorage.cv||'null'),prefs=JSON.parse(localStorage.prefs||'{}'),info,busy=false
const el=(tag,t,cls='')=>{let e=document.createElement(tag);e.textContent=t;e.className=cls;return e}
function button(t,fn){let b=el('button',t);b.onclick=()=>task(fn);return b}
function bind(id,fn){$(id).onclick=()=>task(fn)}
async function task(fn){
 if(busy)return
 busy=true;$('mode').textContent='处理中…';$('slider').disabled=true
 try{await fn();save()}catch(e){console.error(e);alert(e.message)}
 finally{busy=false;$('slider').disabled=false;$('mode').textContent=$('online').checked?'API 已开启':'本地运行'}
}
function save(){localStorage.cv=JSON.stringify(state)}
function modal(t,...children){$('title').textContent=t;$('body').replaceChildren(...children);$('modal').showModal()}
$('close').onclick=()=>$('modal').close()
function tab(which){
 for(let k of ['chart','flow','raw']){$(k).hidden=k!==which;$(k+'Tab').classList.toggle('selected',k===which)}
 $('png').hidden=which!=='chart'
}
for(let k of ['chart','flow','raw'])bind(k+'Tab',()=>tab(k))
async function post(action,data){
 let r=await fetch('/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
 if(!r.ok)throw Error((await r.json().catch(()=>({}))).detail||'请求失败')
 return data.map?r.text():r.json()
}
const rows=()=>state.rows.slice(0,state.at)
const current=()=>state.versions[state.v]
function download(url,name){let a=el('a','');a.href=url;a.download=name;a.click()}
function source(i){
 let m=state.rows[i-1];if(m)modal('原文 #'+i+' · 会话 '+m.session,m.text)
}
function say(text,user=false,refs=[]){
 state.chat.push({text,user,refs});chat()
}
function chat(){
 $('log').replaceChildren()
 for(let m of state.chat){
  let a=el('article','',m.user?'user':'')
  a.append(el('b',m.user?'你':'ContextViz'),m.text)
  for(let i of m.refs||[])a.append(' ',button('#'+i,()=>source(i)))
  $('log').append(a)
 }
 $('log').scrollTop=$('log').scrollHeight
}
function raw(){
 $('results').replaceChildren()
 rows().forEach((m,i)=>{
  if(!m.text.includes($('search').value))return
  let b=button('#'+(i+1)+' · '+(m.role==='user'?'用户':'助手')+'  '+m.text.slice(0,160),()=>source(i+1))
  b.className='event';$('results').append(b)
 })
}
$('search').oninput=raw
function flow(){
 $('flow').replaceChildren(el('h3','当前有效信息'))
 for(let f of info.facts)$('flow').append(button('#'+f.i+' '+f.text,()=>source(f.i)))
 if(current()){
  let path=el('div','','path'),from=el('div',''),move=el('div',''),out=el('div','')
  from.append(el('strong','原文'))
  for(let i of current().refs)from.append(button('#'+i,()=>source(i)))
  move.append(el('strong','状态筛选'))
  let replaced=info.events.filter(e=>info.events.some(a=>current().refs.includes(a.i)&&a.node===e.node&&a.i>e.i)&&!current().refs.includes(e.i))
  for(let e of replaced)move.append(button('已更新 #'+e.i,()=>source(e.i)))
  if(!replaced.length)move.append('使用所选消息')
  out.append(el('strong','输出 V'+(state.v+1)),button(names[current().kind],()=>tab('chart')))
  path.append(from,'→',move,'→',out)
  $('flow').append(path)
 }
 $('flow').append(el('h3','历史消息 → 状态变化 → 本次绘图'))
 let last=new Map(info.events.map(e=>[e.node,e]))
 for(let e of info.events){
  let b=button('',()=>source(e.i)),old=last.get(e.node)!==e||/替换|撤回|到期/.test(e.status)
  let used=current()?.refs.includes(e.i)
  b.className='event'+(old?' old':'')
  b.append(el('strong','#'+e.i+'　'+e.kind+' → '+(old&&last.get(e.node)!==e?'后续更新 #'+last.get(e.node).i:e.status)+(used?'　→ 图表依据':'')),e.text)
  $('flow').append(b)
 }
 if(!info.events.length)$('flow').append('未识别到状态变更。使用“项目目标是…”或“项目要求：…”记录决策。')
 for(let i of current()?.refs||[])if(!info.events.some(e=>e.i===i))$('flow').append(button('#'+i+' → '+current().title,()=>source(i)))
}
function show(){
 let s=current()
 $('versions').replaceChildren()
 state.versions.forEach((v,i)=>$('versions').add(new Option('V'+(i+1)+' · '+v.reason,i)))
 $('versions').value=state.v
 for(let id of ['edit','png','check','versions'])$(id).disabled=!s
 $('image').hidden=!s;$('refs').replaceChildren()
 $('audit').className=s?.warning?'warn':''
 $('audit').textContent=s?s.audit:'暂无图表。可以输入 A=83 B=88 C=86，或选择下方示例。'
 if(s){
  paint(s);$('refs').append('原文依据 → ')
  s.refs.forEach(i=>$('refs').append(button('#'+i,()=>source(i))))
  $('refs').append(button('查看流转 ↗',()=>tab('flow')))
 }
 flow()
}
$('versions').onchange=()=>{state.v=+$('versions').value;show();save()}
async function draw(spec,reason,vision=false){
 let s=structuredClone(spec)
 validate(s)
 if(!Array.isArray(s.refs)||!s.refs.length||!s.refs.every(i=>Number.isInteger(i)&&i>0&&i<=state.at))throw Error('缺少可核对的原文编号')
 tab('chart')
 for(let step=0;step<=3;step++){
  let frame=paint(s),issues=await inspect(frame),fix='',note=''
  if(vision&&$('online').checked){
   try{
    let r=await post('model',{image:frame.url,context:{title:s.title,task:'检查此图'}})
    note=' · 模型意见：'+r.answer
    if(['wide','horizontal'].includes(r.fix))fix=r.fix
   }catch(e){note=' · '+e.message}
  }
  s.warning=!!(issues.length||fix)
  s.audit=(s.warning?'⚠ '+(issues.join('、')||'模型建议调整'):'✓ PNG 回读与文字边界检查通过')+(step?' · 已自动调整 '+step+' 次':'')+note
  s.reason=reason
  state.versions.push(structuredClone(s));state.v=state.versions.length-1
  if(!s.warning||step===3)break
  if(s.kind==='bar'&&!s.horizontal&&fix!=='wide'){s.horizontal=true;reason='自动改为横向'}
  else if(!s.wide){s.wide=true;reason='自动加宽画布'}
  else break
 }
 show()
}
function refresh(){
 $('name').textContent=state.name
 $('count').textContent=state.at+' / '+state.rows.length
 $('slider').max=state.rows.length;$('slider').value=state.at
 $('online').disabled=!info.online
 $('cloud').title=info.online?'勾选后才向模型发送内容':'未配置 CONTEXTVIZ_KEY 和 CONTEXTVIZ_MODEL'
 $('scene').textContent=(info.classifier||'场景预测')+' · '+info.scene
 $('milestones').replaceChildren()
 const points=state.demo?[[1,'初始目标'],[29,'首次报告'],[77,'E02 初值'],[91,'更正结果'],[251,'撤回要求'],[331,'目标调整']]:info.events.slice(-6).map(e=>[e.i,e.kind])
 for(let [i,t] of points)$('milestones').append(button('#'+i+' '+t,()=>jump(i)))
 raw();chat();show()
}
async function analyze(query=''){
 info=await post('analyze',{messages:rows(),query});refresh()
}
function explain(s){
 if(!s)return '没有找到足够的同条件数据，请补充至少两项数值。'
 if(s.kind==='flow')return '提取到 '+s.labels.length+' 个步骤，按原文顺序连接。'
 let msg=s.series.map(([name,a])=>name+'：'+a.map((v,i)=>s.labels[i]+' '+v).join('，')).join('\n')
 if(state.demo&&s.refs.includes(91))msg+='\nE02 在 #77 报告 0.85，#91 更正为 0.83。'+(state.at>=103?'E03 使用不同数据划分，未混入比较。':'')
 return msg
}
async function offer(){
 let s=info.spec
 if(!s){tab('flow');return}
 if((prefs[category(s)]||'auto')==='auto')await draw(s,names[s.kind])
 else {say('已识别可绘制的内容，点击“生成图表”查看。');tab('flow')}
}
function category(s){return s.kind==='flow'?(s.labels.length<4?'short':'long'):s.kind+(s.series.length>1?'2':'1')}
async function jump(i){
 if(state.at===state.rows.length)state.latest={versions:state.versions,v:state.v,chat:state.chat}
 state.at=i;state.versions=[];state.v=-1;state.chat=[]
 if(i===state.rows.length&&state.latest){
  Object.assign(state,state.latest);delete state.latest
  await analyze();tab(current()?'chart':'flow');return
 }
 await analyze()
 say('回放至第 '+i+' 条消息。'+(info.spec?'\n'+explain(info.spec):'\n'+info.facts.map(f=>f.text).join('\n')),false,info.spec?.refs)
 await offer()
}
async function start(ms,name,demo=false){
 let prior=state
 state={rows:ms,name,demo,at:ms.length,chat:[],versions:[],v:-1}
 try{await analyze()}catch(e){state=prior;throw e}
 if(demo)say('比较验证集上的实验，使用最新更正值。',true)
 say((demo?'已检索 420 条构造消息。\n':'已导入 '+ms.length+' 条消息。\n')+(info.spec?explain(info.spec):'可以查看上下文流转或检索历史。'),false,info.spec?.refs)
 await offer()
}
async function sample(){await start(await (await fetch('/demo')).json(),'长对话实验室 · 构造样例',true)}
bind('demo',sample)
$('slider').oninput=()=>$('count').textContent=$('slider').value+' / '+state.rows.length
$('slider').onchange=()=>task(()=>jump(+$('slider').value))
bind('prev',()=>jump(info.events.filter(e=>e.i<state.at).at(-1)?.i||1))
bind('next',async()=>{
 const full=await post('analyze',{messages:state.rows})
 await jump(full.events.find(e=>e.i>state.at)?.i||state.rows.length)
})
bind('end',()=>jump(state.rows.length))
bind('png',()=>download($('image').toDataURL(),'ContextViz-V'+(state.v+1)+'.png'))
bind('map',async()=>{
 let html=await post('analyze',{messages:rows(),map:true})
 let url=URL.createObjectURL(new Blob([html],{type:'text/html;charset=utf-8'}))
 let a=el('a','');a.href=url;a.target='_blank';a.rel='noopener';a.click()
})
bind('pack',()=>download(URL.createObjectURL(new Blob([JSON.stringify(info.pack,null,2)],{type:'application/json'})),'context.json'))
bind('edit',async()=>{let title=prompt('图表标题',current().title);if(title)await draw({...current(),title},'修改标题')})
bind('check',()=>draw(current(),'复查图片',true))
$('online').onchange=()=>{
 if($('online').checked&&!confirm('打开后，发送指令可能将问题、匹配原文及图表 PNG 传到配置的模型服务，可能计费。是否启用？'))$('online').checked=false
 $('mode').textContent=$('online').checked?'API 已开启':'本地运行'
}
