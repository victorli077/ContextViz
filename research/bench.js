async ()=>{
 const cases=[]
 for(let i=0;i<100;i++){
  const n=3+i%7,kind=['line','bar','flow','bar'][i%4]
  const labels=Array.from({length:n},(_,j)=>(i%4===3?'引入历史对话与状态筛选的分类实验组':kind==='flow'?'处理阶段 ':'')+(j+1))
  const values=labels.map((_,j)=>(i*17+j*23)%97)
  const s={kind,labels,title:'渲染回归 '+i,refs:[1],series:kind==='flow'?[]:[['测试值',values]]}
  if(kind==='line')s.series.push(['对照值',values.map(v=>100-v)])
  const start=performance.now()
  state.versions=[]
  await draw(s,'回归测试')
  cases.push({i,kind,ms:performance.now()-start,initial:state.versions[0].warning,final:current().warning,
   unchanged:JSON.stringify(s.series)===JSON.stringify(current().series),changes:state.versions.length-1})
 }
 return cases
}
