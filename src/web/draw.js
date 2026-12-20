const $=id=>document.getElementById(id)
const colors=['#108b7d','#4768cc','#e09734','#9254bc','#cb4a66']
function validate(s){
 if(!s||!['line','bar','flow'].includes(s.kind)||!Array.isArray(s.labels)||s.labels.length<2||s.labels.length>60||
 !s.labels.every(t=>typeof t==='string'&&t.length<=160)||typeof s.title!=='string'||!Array.isArray(s.series)||s.series.length>5||
 (s.kind!=='flow'&&!s.series.length)||!s.series.every(([name,a])=>typeof name==='string'&&Array.isArray(a)&&a.length===s.labels.length&&a.every(Number.isFinite)))throw Error('请使用 2–60 项、最多 5 组等长数据，标签不超过 160 字。')
}
function paint(s){
 validate(s)
 const c=$('image'),g=c.getContext('2d'),n=s.labels.length,flow=s.kind==='flow',horizontal=s.horizontal&&s.kind==='bar'
 const W=s.wide?1240:800,H=flow?100+86*n:horizontal?120+Math.max(60,s.series.length*28+26)*n:420
 c.width=W*2;c.height=H*2;c.style.minWidth=(s.wide?930:520)+'px';c.classList.toggle('tall',H>440)
 g.scale(2,2);g.fillStyle='white';g.fillRect(0,0,W,H)
 let boxes=[]
 function label(t,x,y,size=15,align='center',color='#445b70',bold=false){
  g.font=(bold?'bold ':'')+size+'px "Microsoft YaHei", sans-serif';g.textAlign=align;g.textBaseline='middle';g.fillStyle=color
  g.fillText(t,x,y)
  let w=g.measureText(t).width,l=x-(align==='center'?w/2:align==='right'?w:0)
  boxes.push([l,y-size*.56,l+w,y+size*.56])
  return w
 }
 function rect(x,y,w,h,color,r=0){g.fillStyle=color;g.beginPath();g.roundRect(x,y,w,h,r);g.fill()}
 function line(x,y,X,Y,color='#e3ebee',width=1){g.strokeStyle=color;g.lineWidth=width;g.beginPath();g.moveTo(x,y);g.lineTo(X,Y);g.stroke()}
 label(s.title,16,25,21,'left','#152e42',true)
 let pos=18
 s.series.forEach(([name],j)=>{rect(pos,55,12,12,colors[j],3);pos+=label(name,pos+21,61,14,'left')+53})
 if(flow){
  s.labels.forEach((t,i)=>{
   let y=68+i*86
   rect(50,y,W-100,55,i%2?'#ebf0fd':'#e3f6f1',12)
   label(t,W/2,y+27,17)
   if(i<n-1)label('↓',W/2,y+69,23)
  })
 }else{
  let vals=s.series.flatMap(a=>a[1]),min=Math.min(0,...vals),max=Math.max(0,...vals)
  if(min===max)max=1
  const left=horizontal?Math.min(W*.53,Math.max(...s.labels.map(t=>t.length))*16+24):81
  const span=horizontal?W-left-82:H-(s.kind==='line'?178:160)
  const scale=v=>horizontal?left+(v-min)/(max-min)*span:105+(max-v)/(max-min)*span
  const gap=(horizontal?H-105:W-left-25)/n,bw=Math.min(horizontal?24:110,gap*.68/s.series.length)
  for(let i=0;i<=4;i++){
   let v=min+i*(max-min)/4,p=scale(v)
   if(horizontal){line(p,90,p,H-12);label(+v.toPrecision(4),p,80,12)}
   else {line(left,p,W-24,p);label(+v.toPrecision(4),left-13,p,14,'right')}
  }
  s.labels.forEach((t,i)=>horizontal?label(t,left-12,95+gap*(i+.5),15,'right'):label(t,left+gap*(i+.5),H-26))
  s.series.forEach(([name,values],j)=>{
   const best=Math.max(...values)
   values.forEach((v,i)=>{
    let a=(horizontal?95:left)+gap*(i+.5),p=scale(v),z=scale(0),col=s.highlight&&v===best?'#dc4751':colors[j]
    if(s.kind==='line'){
     if(i)line(a-gap,scale(values[i-1]),a,p,colors[j],3)
     rect(a-5,p-5,10,10,col,5)
     if(n<16&&s.series.length<=2){
      const other=s.series[1-j]?.[1][i]
      const top=other===undefined||v>other||(v===other&&j===0)
      label(v,a,p+(top?-17:17),14,'center',col)
     }
    }else{
     a+=bw*(j-(s.series.length-1)/2)
     if(horizontal){rect(Math.min(p,z),a-bw*.46,Math.abs(p-z),bw*.92,col,4);label(v,p+8,a,15,'left')}
     else {rect(a-bw*.46,Math.min(p,z),bw*.92,Math.abs(p-z),col,5);label(v,a,p+(v<0?17:-17),16,'center',col,true)}
    }
   })
  })
 }
 return {boxes,url:c.toDataURL('image/png')}
}
async function inspect(frame){
 const img=new Image();img.src=frame.url;await img.decode()
 const c=document.createElement('canvas');c.width=img.width/2;c.height=img.height/2
 const g=c.getContext('2d');g.drawImage(img,0,0,c.width,c.height)
 const data=g.getImageData(0,0,c.width,c.height).data
 let ink=0,edge=false
 for(let i=0;i<data.length;i+=4){
  if(data[i]<218&&data[i+3]>50){
   ink++;let x=i/4%c.width,y=Math.floor(i/4/c.width)
   if(x<2||x>=c.width-2||y<2||y>=c.height-2)edge=true
  }
 }
 const problems=[]
 if(!ink)problems.push('画面为空')
 if(edge||frame.boxes.some(([a,b,x,y])=>a<0||b<0||x>c.width||y>c.height))problems.push('内容可能截断')
 if(frame.boxes.some(([a,b,x,y],i)=>frame.boxes.slice(i+1).some(([l,t,r,d])=>a<r&&l<x&&b<d&&t<y)))problems.push('文字区域重叠')
 return problems
}
