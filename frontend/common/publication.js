// JSONB 객체의 키 순서가 달라도 같은 입력이면 저장할 변경이 없다.
function sameValue(a,b){
  if(a===b)return true
  if(!a||!b||typeof a!=='object'||typeof b!=='object'||Array.isArray(a)!==Array.isArray(b))return false
  return Object.keys(a).length===Object.keys(b).length&&
    Object.keys(a).every(key=>Object.hasOwn(b,key)&&sameValue(a[key],b[key]))
}

export function extensionDraft(stored){
  const changes=Object.create(null)
  const versions=new Map()
  // 쓰기 직전까지 시작한 편집 응답은 잠금이 풀린 후에도 적용하지 않는다.
  const regions=[]
  function lock(on){
    draft.locked=on
    if(on)draft.latest++
    for(const region of regions)region.disabled=on
  }
  const draft={stored,changes,versions,saved,lock,regions,latest:0,locked:false}
  function saved(submitted){
    for(const [name,value] of Object.entries(submitted)){
      stored[name]={version:versions.get(name),value}
      if(changes[name]===value)delete changes[name]
    }
  }
  return draft
}

// 기본 칸과 확장값을 적용한 뒤 한 번만 화면을 갱신한다.
export async function editors(kind, target, draft, read, apply, refresh, status){
  const {stored,changes,versions}=draft
  const endpoint='./documents/'+kind
  const options=await fetch(endpoint+'/options').then(r=>r.json()).catch(()=>null)
  if(!target.isConnected||!options)return
  for(const module of options.editors){
    versions.set(module.name,module.version)
    const region=document.createElement('fieldset')
    draft.regions.push(region)
    region.disabled=draft.locked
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
        if(draft.locked)return
        const ticket=++draft.latest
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
          if(!target.isConnected||draft.latest!==ticket||input()!==body)return
          if(!response.ok)throw Error(result.message)
          if(!Object.keys(result).length)return
          const next=result.fields||{}
          if(!Object.keys(next).every(key=>module.fields.includes(key)))throw Error('허용되지 않은 칸입니다.')
          apply(next)
          if(Object.hasOwn(result,'value')){
            const old=stored[module.name]
            if(old?.version===module.version&&sameValue(old.value,result.value))delete changes[module.name]
            else changes[module.name]=result.value
          }
          refresh()
        }catch(error){
          if(ticket===draft.latest)status.textContent=error.message
        }
      }
    }
  }
}

export async function output(kind,id,revision,bar,paper){
  const endpoint='./documents/'+kind
  const print=bar.querySelector('button')
  const printBasic=print.onclick
  const form=document.createElement('select')
  form.ariaLabel='출력 양식'
  const message=document.createElement('small')
  message.role='status'
  const basic=[...paper.childNodes]
  const url=action=>endpoint+'/'+id+'/'+revision+'/'+action+'?form='+encodeURIComponent(form.value)
  let sequence=0
  const pdf=document.createElement('button')
  pdf.textContent='PDF 저장'
  const excel=document.createElement('button')
  excel.textContent='엑셀 저장'
  const retry=document.createElement('button')
  retry.textContent='미리보기'
  const lock=busy=>{print.disabled=pdf.disabled=excel.disabled=busy}
  function download(blob,filename){
    const link=document.createElement('a')
    link.href=URL.createObjectURL(blob)
    link.download=filename
    link.click()
    setTimeout(()=>URL.revokeObjectURL(link.href),60000)
  }
  async function request(action){
    const ticket=++sequence
    const current=()=>ticket===sequence&&bar.isConnected
    const preview=action==='preview'
    if(preview)paper.hidden=true
    lock(true)
    message.textContent=''
    try{
      const response=await fetch(url(action))
      if(!current())return
      if(!response.ok)throw Error((await response.json()).message)
      const file=action==='pdf'&&response.headers.get('Content-Type')?.split(';')[0].trim()==='application/pdf'
      if(file||action==='excel'){
        const blob=await response.blob()
        if(!current())return
        const name=response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1]
        download(blob,name||(file?'document.pdf':'document.xlsx'))
        return
      }
      const html=form.value==='basic'?null:await response.text()
      if(!current())return
      if(html===null)paper.replaceChildren(...basic)
      else paper.innerHTML=html
      paper.hidden=false
      if(preview)return
      if(html===null)await printBasic(current)
      else window.print()
    }catch(error){
      if(current())message.textContent=error.message
    }finally{
      if(current())lock(false)
    }
  }
  paper.hidden=true
  lock(true)
  try{
    const config=await fetch(endpoint+'/options').then(r=>r.json())
    for(const name of config.forms)form.add(new Option(name==='basic'?'기본 양식':name,name))
    form.onchange=retry.onclick=()=>{
      retry.disabled=false
      request('preview')
    }
    print.onclick=()=>request('print')
    pdf.onclick=()=>request('pdf')
    excel.onclick=()=>request('excel')
    bar.append(pdf,form,retry,excel,message)
    if(!config.forms.includes(config.default)){
      const choose=new Option('양식을 선택해 주세요','')
      choose.disabled=true
      form.add(choose,0)
      form.value=''
      retry.disabled=true
      message.textContent='기본 출력 양식이 등록되지 않았습니다. 출력 양식을 선택해 주세요.'
      return
    }
    form.value=config.default
    await request('preview')
  }catch(error){bar.append(error.message)}
}
