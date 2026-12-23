const delivery=new BroadcastChannel('mail:'+new URL('./',location.href).pathname)
delivery.onmessage=()=>{
  if(document.querySelector('.mailbox')&&!document.querySelector('.draft')&&
     !document.querySelector('.mailbox select:valid'))window.onhashchange()
}
const desk='desk@example.test'
function safe(value){
  const el=document.createElement('div')
  el.textContent=value
  // 속성값에도 넣으므로 따옴표까지 바꾼다.
  return el.innerHTML.replaceAll('"','&quot;')
}
async function mailRequest(url,data){
  const response=await fetch(url,data===undefined?{}:{method:'POST',body:JSON.stringify(data)})
  if(!response.ok){
    const info=await response.json().catch(()=>({}))
    const error=Error(info.message||'메일을 확인할 수 없습니다.')
    error.status=response.status
    throw error
  }
  return response.json()
}
function fileData(file){
  return new Promise((resolve,reject)=>{
    const reader=new FileReader()
    reader.onerror=()=>reject(Error('파일을 읽지 못했습니다.'))
    reader.onload=()=>resolve({filename:file.name,data:reader.result.split(',')[1]})
    reader.readAsDataURL(file)
  })
}
function deliveryKey(){
  if(crypto.randomUUID)return crypto.randomUUID()
  // HTTP에서도 사용할 수 있는 UUID v4. 서버는 하이픈 없는 32자리도 받는다.
  const bytes=crypto.getRandomValues(new Uint8Array(16))
  bytes[6]=(bytes[6]&0x0f)|0x40
  bytes[8]=(bytes[8]&0x3f)|0x80
  return Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('')
}
function compose(panel,url,identity,parent){
  panel.innerHTML=`<form class="draft">
    <h2>${parent?'답장':'새 메일'}</h2>
    <label>받는 사람<input type="email" name="to" required></label>
    <label>참조<input type="email" name="cc" multiple placeholder="여러 주소는 쉼표로 구분"></label>
    <label>제목<input name="title" required></label>
    <label>본문<textarea name="body" rows="8"></textarea></label>
    <label>첨부 · 합계 10 MiB 이하<input type="file" name="files" multiple></label>
    <output></output><b role="alert"></b>
    <button>가상 발송</button>
  </form>`
  const form=panel.querySelector('form'), fields=form.elements
  fields.to.value=identity?desk:parent?.sent?parent.recipients[0]:parent?.sender_address||''
  fields.to.readOnly=!!identity
  if(parent)fields.title.value='Re: '+parent.title
  fields.files.onchange=()=>{
    form.querySelector('output').textContent=Array.from(fields.files.files,f=>f.name+' · '+f.size+' B').join('\n')
  }
  let key=deliveryKey()
  form.onsubmit=async event=>{
    event.preventDefault()
    const button=form.querySelector('button')
    button.disabled=true
    button.textContent='가상 발송'
    form.querySelector('[role=alert]').textContent=''
    try{
      const files=[...fields.files.files]
      if(files.reduce((sum,f)=>sum+f.size,0)>10*1024*1024)throw Error('첨부 합계가 10 MiB를 초과했습니다.')
      const draft={key,name:identity?.name,to:fields.to.value,cc:fields.cc.value,
        title:fields.title.value,body:fields.body.value,reply_to:parent?.id,files:await Promise.all(files.map(fileData))}
      const id=await mailRequest(url,draft)
      delivery.postMessage('refresh')
      if(form.isConnected)location.hash='sent/'+id
    }catch(error){
      if(error.status===409){
        key=deliveryKey()
        button.textContent='새 메일로 발송'
      }
      form.querySelector('[role=alert]').textContent=error.message
      button.disabled=false
    }
  }
}
// 메일 원문. reply는 답장 대상 원문의 링크다.
const letterHtml=(m,url,reply='')=>`<div>보낸 사람　${safe([m.sender,m.sender_address,m.company].filter(Boolean).join('　'))}<br>${m.type?`구분　${m.type}<br>`:''}
      받는 사람　${safe(m.recipients?.join(', ')||'—')}<br>참조　${safe(m.cc?.join(', ')||'—')}</div>
      <small>발신　${safe(m.sent_at||'—')}　수신　${safe(m.received_at||m.time||'—')}</small>
      ${reply}
      <article>${safe(m.body)}</article>
      ${m.files.map(f=>`<a download href="${url}/${m.id}/${f.id}">↓ ${safe(f.filename)} · ${f.size} B · #${f.id}</a>`).join('')}`
// 메일에서 찾는 곳. 고객사는 보낸 회사와 견적요청의 고객사를 모두 본다.
const mailTexts=m=>[m.sender,m.sender_address,m.company,m.customer,m.title,bodies.get(m.id),...m.recipients||[]]
// 목록에는 본문이 없으므로 처음 찾을 때 읽어 둔다. 새로 읽었으면 true다.
const bodies=new Map()
async function readBodies(list,url){
  if(list.every(m=>bodies.has(m.id)))return false
  for(const [id,body] of Object.entries(await mailRequest(url+'/bodies')))bodies.set(Number(id),body)
  return true
}
const noBodies='<small role="alert">본문을 불러오지 못해 본문에서는 찾지 못했습니다.</small>'
async function showMailbox(messages,url,identity,actions){
  const [page,key]=route()
  const sent=page==='sent', list=messages.filter(m=>m.sent===sent)
  const link=id=>{
    const m=messages.find(m=>m.id===id)
    return m?`<a href="#${m.sent?'sent':'mail'}/${id}">${safe(m.title)} ↗</a>`:''
  }
  const target=document.getElementById('app')
  const box=(sent?'sent':'mail')+' '+(identity?.address||desk)
  // 새 메일이 오거나 다른 메일을 골라도 찾기 칸은 다시 만들지 않는다.
  if(target.querySelector('.mailbox')?.dataset.box!==box)target.innerHTML=`<div class="mailbar">
    <a href="#mail" class="${sent?'':'chosen'}">받은 메일</a>
    <a href="#sent" class="${sent?'chosen':''}">보낸 메일</a>
    <a href="#write">＋ 새 메일</a>
    <b>${safe(identity?.name||"직원")} · ${safe(identity?.address||desk)}</b><small>가상 발송 전용 · 외부 전송 없음</small>
    </div><main class="mailbox" data-box="${safe(box)}"><section></section><section class="detail"></section></main>`
  const kind=sent?'sent':'mail'
  searchList(target.querySelector('.mailbox section'),{page:kind,name:sent?'보낸 메일':'메일',hint:(sent?'받는 사람':'보낸 사람')+', 고객사, 제목, 본문',list,texts:mailTexts,
    more:()=>readBodies(list,url),failed:noBodies,
    states:sent||identity?[]:['미등록','등록 완료','보완'],stateOf:m=>m.qid?'등록 완료':m.extra?'보완':'미등록',none:'<p>메일이 없습니다.</p>',
    draw:found=>found.map(m=>`<a class="item ${m.id==key?'active':''}" href="#${kind}/${m.id}${searched[kind]}">
      <time>${safe(m.time)}</time><b>${safe(sent?m.recipients.join(', '):[m.sender,m.sender_address,m.company].filter(Boolean).join(' · '))}</b>
      <div>${safe(m.title)}</div><small>${sent?'':m.is_read||m.id==key?'읽음':'안 읽음'} ${m.attached?'📎 첨부':''} ${safe(m.status||'')}</small>
      </a>`).join('')})
  const panel=document.createElement('section')
  panel.className='detail'
  panel.textContent='메일을 선택하세요.'
  target.querySelector('.detail').replaceWith(panel)
  if(page==='write')return compose(panel,url,identity)
  if(!key)return
  try{
    const id=Number(key)
    if(!messages.some(m=>m.id===id&&(page==='reply'||m.sent===sent)))throw Error('메일이 없습니다.')
    const m=await mailRequest(url+'/'+id,{})
    if(!panel.isConnected)return
    if(page==='reply')return compose(panel,url,identity,m)
    panel.innerHTML=`<h2>${safe(m.title)}</h2>
      ${letterHtml(m,url,m.reply_to?'원문　'+link(m.reply_to):'')}
      <a href="#reply/${id}">답장</a>
      ${m.replies.map(r=>'회신　'+link(r.id)).join('<br>')}`
    if(!sent&&actions)actions(panel,id)
  }catch(error){panel.textContent=error.message}
}
