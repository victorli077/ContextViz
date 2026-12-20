$('settings').before(button('读取图片',()=>{
 let file=el('input','');file.type='file';file.accept='image/png,image/jpeg,image/webp'
 file.onchange=()=>task(async()=>{
  let f=file.files[0];if(!f)return
  if(f.size>12000000)throw Error('请选择 12 MB 以内的图片')
  let img=el('img','');img.src=URL.createObjectURL(f);await img.decode()
  let c=document.createElement('canvas'),scale=Math.min(1,1800/Math.max(img.naturalWidth,img.naturalHeight))
  c.width=img.naturalWidth*scale;c.height=img.naturalHeight*scale
  let g=c.getContext('2d');g.fillStyle='white';g.fillRect(0,0,c.width,c.height);g.drawImage(img,0,0,c.width,c.height)
  let image=c.toDataURL(),issues=await inspect({url:image,boxes:[]})
  let text=img.naturalWidth+' × '+img.naturalHeight+' 像素 · '+(issues.join('、')||'未发现空白或边界接触')+'。本地检查不识别图中文字。'
  let parts=[img,text]
  if($('online').checked)parts.push(button('发送此图进行视觉评审',async()=>{
   let r=await post('model',{image,context:{task:'检查图片，给出具体修改建议'}})
   $('body').append(el('article',String(r.answer)))
  }))
  modal('图片检查',...parts)
 })
 modal('读取 PNG、JPEG 或 WebP',file)
}))
function messages(text,session){
 let lines=text.trim().split(/\n(?=(?:用户|助手|User|Assistant)\s*[:：])/i)
 return lines.map(t=>({session,role:/^(助手|assistant)\s*[:：]/i.test(t)?'assistant':'user',text:t.replace(/^(用户|助手|user|assistant)\s*[:：]/i,'').trim()})).filter(m=>m.text)
}
async function append(text){
 if(state.at!==state.rows.length)throw Error('请先回到最新消息，再追加内容。')
 let ms=messages(text,state.rows.at(-1).session+1)
 await start([...state.rows,...ms],'跨会话工作区')
}
bind('importBtn',()=>{
 let t=el('textarea','');t.rows=9;t.placeholder='用户：项目目标是分析训练趋势。\n助手：训练 loss: 1,0.72,0.55,0.45\n验证 loss: 1.1,0.78,0.8,0.91'
 let row=el('div','','row')
 row.append(button('追加为新会话',async()=>{if(t.value.trim()){await append(t.value);$('modal').close()}}),button('新建工作区',async()=>{
  if(t.value.trim()){await start(messages(t.value,1),'我的对话');$('modal').close()}
 }))
 modal('导入对话','粘贴纯文本，可用“用户：”和“助手：”分隔轮次。新建会替换当前工作区。\n',t,row)
})
bind('settings',()=>{
 let block=el('div','')
 for(let [key,title] of Object.entries({short:'简短流程 · A → B',long:'多步流程 · A → B → C → D',bar1:'单组对比 · A=1 B=2',bar2:'多组对比',line1:'单条趋势 · loss: 3,2,1',line2:'多条趋势 · 训练与验证'})){
  let row=el('div','','row'),sel=el('select','')
  for(let [v,t] of [['auto','自动展示'],['manual','仅按钮'],['unsure','暂不确定（手动）']])sel.add(new Option(t,v))
  sel.value=prefs[key]||'auto';sel.onchange=()=>{prefs[key]=sel.value;localStorage.prefs=JSON.stringify(prefs)}
  row.append(title,sel);block.append(row)
 }
 modal('展示偏好',block,'下次导入或回放时生效。明确绘图指令优先。\n',button('恢复默认',()=>{prefs={};localStorage.removeItem('prefs');$('modal').close()}))
})
bind('clear',()=>{if(confirm('清除当前浏览器的对话、图表和偏好？')){localStorage.removeItem('cv');localStorage.removeItem('prefs');location.reload()}})
async function ask(q){
 q=q.trim();if(!q)return
 $('input').value=''
 say(q,true)
 let s=structuredClone(current()||info.spec)
 if(/恢复|回到第/.test(q)&&/版本|版|V/i.test(q)){
  let num=q.match(/\d+/)?.[0]||'零一二三四五六七八九十'.indexOf(q.match(/[一二三四五六七八九十]/)?.[0])
  let i=Number(num)-1
  if(!state.versions[i])return say('请提供已有版本号，例如恢复第1版。')
  state.v=i;show();tab('chart');return say('已恢复 V'+(i+1))
 }
 if((/[=：:→]|->/.test(q)||/^项目目标|^把目标/.test(q))&&!/^标题/.test(q)){
  if(state.at!==state.rows.length)return say('请回到最新消息再录入数据。')
  state.rows.push({role:'user',text:q,session:state.rows.at(-1).session});state.at++
  await analyze(q)
  if(info.spec?.refs.includes(state.at)){
   say(explain(info.spec),false,info.spec.refs)
   if((prefs[category(info.spec)]||'auto')!=='auto'&&!/画|生成/.test(q))return say('根据偏好暂不展开，点击生成图表即可。')
   return draw(info.spec,'输入数据',true)
  }
  return say('消息已记录。请用 A=83 B=88、loss: 3,2,1 或 输入 → 处理 → 输出 提供绘图内容。')
 }
 if(s&&/降序|升序|最高|红色|高亮|横向|纵向|加宽|折线图|柱状图|标题|检查图/.test(q)){
  if(/降序|升序/.test(q)&&s.kind==='bar'){
   const values=s.series[0][1]
   const order=s.labels.map((_,i)=>i).sort((i,j)=>(values[i]-values[j])*(q.includes('降序')?-1:1))
   s.labels=order.map(i=>s.labels[i]);s.series=s.series.map(([k,a])=>[k,order.map(i=>a[i])])
  }
  if(/红色|高亮|突出|标出/.test(q))s.highlight=true
  if(q.includes('横向'))s.horizontal=true
  if(q.includes('纵向'))s.horizontal=false
  if(q.includes('加宽'))s.wide=true
  if(s.series.length&&q.includes('折线图'))s.kind='line'
  if(s.series.length&&q.includes('柱状图'))s.kind='bar'
  if(q.startsWith('标题'))s.title=q.replace(/^标题(改为|设为|[:：])?\s*/,'')
  await draw(s,'按指令修改',true);return say(current().audit)
 }
 await analyze(q)
 if($('online').checked){
  let context={question:q,facts:info.facts,evidence:[...new Set([...info.hits,...(info.spec?.refs||[]),state.at])].map(i=>[i,state.rows[i-1].text])}
  let r=await post('model',{context});say(String(r.answer))
  if(r.spec)await draw(r.spec,'模型提议 · 请核对',true)
  return
 }
 if(/目标|约束|要求|上下文|流转/.test(q)){
  tab('flow');return say(info.facts.map(f=>f.text).join('\n')||'未提取到明确目标或长期要求。',false,info.facts.map(f=>f.i))
 }
 if(/生成|绘图|画|对比|比较|趋势|实验结果/.test(q)){
  s=info.spec
  if(!s||(/趋势/.test(q)&&s.kind!=='line'))return say('缺少可比较数据。请提供同一条件下的数值或时间序列。')
  say(explain(s),false,s.refs);return draw(s,names[s.kind])
 }
 let hits=info.hits.slice(0,3)
 const suggested={'流程':'flow','比较':'bar','趋势':'line'}[info.scene]
 if(suggested&&info.spec?.kind===suggested){
  say('根据问题推荐'+names[suggested]+'。'+explain(info.spec),false,info.spec.refs)
  return offer()
 }
 say(hits.length?'相关原文（历史内容可能已更新）\n'+hits.map(i=>'#'+i+' '+state.rows[i-1].text.slice(0,110)).join('\n'):'未找到相关原文。离线模式支持历史检索、查看目标、绘图及常用修改。',false,hits)
}
$('form').onsubmit=e=>{e.preventDefault();task(()=>ask($('input').value))}
$('input').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();$('form').requestSubmit()}}
for(let q of ['生成图表','当前目标','降序并高亮最高值','检查图片'])$('tools').append(button(q,()=>ask(q)))
$('tools').append(button('更多示例',()=>{
 let div=el('div','')
 for(let [label,q] of [
 ['双折线 · 训练与验证','训练 loss: 1,0.72,0.55,0.45\n验证 loss: 1.1,0.78,0.8,0.91'],
 ['流程图 · 处理步骤','加载语料 → 数据清洗 → 分词 → 模型训练 → 验证集评估'],
 ['图片纠错 · 长标签','未使用历史上下文的基础分类模型=72 采用历史全文进行分类的实验模型=78 引入上下文状态筛选后的增强分类模型=85'],
 ['检索历史约定','讽刺句应该标为什么']]){
  let b=button(label,()=>{$('modal').close();return ask(q)});b.className='event';div.append(b)
 }
 modal('演示指令','以下数据为合成示例，会作为新消息加入当前工作区。\n',div)
}))
task(async()=>{
 if(sessionStorage.cvImport){
  const ms=JSON.parse(sessionStorage.cvImport)
  sessionStorage.removeItem('cvImport')
  if(confirm('用 ChatGPT 页面读取的 '+ms.length+' 条消息替换当前工作区？'))return start(ms,'ChatGPT · 当前对话')
 }
 if(state)await analyze()
 else await sample()
})
