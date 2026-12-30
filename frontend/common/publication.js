// 편집기의 결과는 요청 시점의 화면이 그대로일 때 한꺼번에 반영한다.
export async function editors(kind, target, stored, changes, read, apply, status){
  const endpoint='./documents/'+kind
  const options=await fetch(endpoint+'/options').then(r=>r.json()).catch(()=>null)
  if(!target.isConnected||!options)return
  let latest=0
  for(const module of options.editors){
    const region=document.createElement('fieldset')
    const label=document.createElement('legend')
    label.textContent=module.region||module.name
    region.append(label)
    target.prepend(region)
    for(const title of module.buttons){
      const button=document.createElement('button')
      button.type='button'
      button.textContent=title
      region.append(button)
      button.onclick=async()=>{
        const ticket=++latest
        const input=()=>{
          const extensions={...stored}
          for(const entry of options.editors){
            if(Object.hasOwn(changes,entry.name))extensions[entry.name]={version:entry.version,value:changes[entry.name]}
          }
          return JSON.stringify({document:read(),extensions,button:title})
        }
        const body=input()
        try{
          const response=await fetch(endpoint+'/editor/'+encodeURIComponent(module.name),{
            method:'POST',headers:{'X-Quote-Identity':'unified-v1'},body})
          const result=await response.json()
          if(!target.isConnected||latest!==ticket||input()!==body)return
          if(!response.ok)throw Error(result.message)
          if(!Object.keys(result).length)return
          const next=result.fields||{}
          if(!Object.keys(next).every(key=>module.fields.includes(key)))throw Error('허용되지 않은 칸입니다.')
          apply(next)
          if(Object.hasOwn(result,'value'))changes[module.name]=result.value
          target.dispatchEvent(new Event('input',{bubbles:true}))
        }catch(error){
          if(ticket===latest)status.textContent=error.message
        }
      }
    }
  }
}

export async function output(kind,id,revision,bar,paper){
  const endpoint='./documents/'+kind
  const button=bar.querySelector('button')
  const original=button.onclick
  button.disabled=true
  const select=document.createElement('select')
  select.ariaLabel='출력 양식'
  const message=document.createElement('small')
  const basic=[...paper.childNodes]
  const url=action=>endpoint+'/'+id+'/'+revision+'/'+action+'?form='+encodeURIComponent(select.value)
  let sequence=0
  async function show(){
    const current=++sequence
    button.disabled=true
    paper.hidden=true
    try{
      const response=await fetch(url('preview'))
      if(current!==sequence)return
      if(!response.ok)throw Error((await response.json()).message)
      if(select.value==='basic')paper.replaceChildren(...basic)
      else paper.innerHTML=await response.text()
      message.textContent=''
      paper.hidden=false
      button.disabled=false
    }catch(error){message.textContent=error.message}
  }
  paper.hidden=true
  try{
    const config=await fetch(endpoint+'/options').then(r=>r.json())
    for(const name of config.forms)select.add(new Option(name==='basic'?'기본 양식':name,name))
    select.value=config.default
    select.onchange=show
    const retry=document.createElement('button')
    retry.textContent='미리보기'
    retry.onclick=show
    bar.append(select,retry,message)
    button.onclick=async()=>{
      const response=await fetch(url('print'))
      if(!response.ok)return alert((await response.json()).message)
      if(select.value==='basic')return original()
      paper.innerHTML=await response.text()
      window.print()
    }
    const excel=document.createElement("button")
    excel.textContent="엑셀 저장"
    excel.onclick=async()=>{
      const response=await fetch(url("excel"))
      if(!response.ok)return alert((await response.json()).message)
      const link=document.createElement("a")
      link.href=URL.createObjectURL(await response.blob())
      link.download=response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/)?.[1]||"document.xlsx"
      link.click()
      setTimeout(()=>URL.revokeObjectURL(link.href),60000)
    }
    bar.append(excel)
    await show()
  }catch(error){bar.append(error.message)}
}
