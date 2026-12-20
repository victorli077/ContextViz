document.querySelector('button').onclick=async()=>{
 const status=document.querySelector('#status')
 try{
  const [tab]=await chrome.tabs.query({active:true,currentWindow:true})
  if(new URL(tab.url).hostname!=='chatgpt.com')throw Error('请在 chatgpt.com 会话中使用。')
  const [{result}]=await chrome.scripting.executeScript({target:{tabId:tab.id},func:()=>
   [...document.querySelectorAll('[data-message-author-role]')].map(e=>({role:e.dataset.messageAuthorRole,text:e.innerText.trim(),session:1})).filter(m=>m.text&&['user','assistant'].includes(m.role))
  })
  if(!result.length)throw Error('未发现消息，请改用粘贴导入。')
  const url='http://127.0.0.1:8765/'
  if(!(await fetch(url)).ok)throw Error('请先启动本地服务。')
  const dest=await chrome.tabs.create({url,active:false})
  for(let i=0;i<80;i++){
   await new Promise(r=>setTimeout(r,100))
   if((await chrome.tabs.get(dest.id)).status==='complete'){
    await chrome.scripting.executeScript({target:{tabId:dest.id},args:[result],func:ms=>{
     if(location.origin==='http://127.0.0.1:8765'){
      sessionStorage.cvImport=JSON.stringify(ms);location.reload()
     }
    }})
    await chrome.tabs.update(dest.id,{active:true})
    return
   }
  }
  throw Error('本地工作台未就绪。')
 }catch(e){status.textContent=e.message}
}
