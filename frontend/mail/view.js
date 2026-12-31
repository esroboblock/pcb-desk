// 메일함과 본문, 첨부, 발송 요청.
import {requestJSON} from '../common/api.js'
import {hashQuery,route,shownHash} from '../common/navigation.js'
import {can,focusText,safe,shortTime} from '../common/page.js'
import {searched,searchList} from '../common/search.js'
import {checkThread,showThread} from './thread.js'

// 직원 화면에서만 쓰는 다른 업무의 자료와 함수. 가상 고객 화면에는 없다.
let links
export const connect=given=>{links=given}
// 메일 쓰기에 적은 것이 있는지 보는 함수를 넘길 곳. 직원 화면과 가상 고객 화면이 저마다 정한다.
let setUnsaved=()=>{}
export const reportUnsaved=given=>{setUnsaved=given}
// 이 앱을 넣어 실행하는 쪽이 메일 화면에 붙이는 모듈. 없거나 불러오지 못해도 메일 화면은 그대로 쓴다.
const extensionAddress=document.querySelector('meta[name=mail-extension]')?.content
const extension=extensionAddress&&import(new URL(extensionAddress,location.href)).catch(error=>console.error(error))
// 도구 줄이 새로 생길 때마다 한 번 부른다. 화면을 떠나면 bar는 문서에서 빠진다(bar.isConnected).
async function extendBar(bar,list,refresh){
  const module=await extension
  if(!bar.isConnected)return
  try{await module.extend({bar,list,refresh})}
  catch(error){
    console.error(error)
    bar.replaceChildren(element('b','추가 기능을 불러오지 못했습니다. 메일은 그대로 쓸 수 있습니다.',{role:'alert'}))
  }
}
// 메일을 가져온 곳과 계정. 붙인 모듈이 계정을 가리기로 했는데 부르지 못했으면 계정을 보이지 않는다.
async function accountText(m){
  if(!extension)return `${m.provider} · ${m.account}`
  try{
    const module=await extension
    return module.account?module.account({provider:m.provider,account:m.account}):`${m.provider} · ${m.account}`
  }catch(error){
    console.error(error)
    return '외부 메일'
  }
}
// 메일을 보내거나 원본을 이으면 같은 주소를 연 다른 탭에 알린다. 적거나 고른 것이 있는 화면은 그대로 둔다.
// 접수 칸은 화면을 옮길 때 묻는 것(unsaved)과 같은 것을 본다. 저절로 고른 고객사와 숨긴 칸은 지키지 않는다.
// 새 고객사를 적는 창은 화면을 다시 그리면 닫히므로 함께 지킨다. 원본 연결은 고르기만 했으면 옮길 때 묻지 않지만 여기서는 지킨다.
const keeping=()=>document.querySelector('.draft,#customerDialog[open]')||links?.unsaved()||document.querySelector('.originalPick')?.value
const delivery=new BroadcastChannel('mail:'+new URL('./',location.href).pathname)
export const announceTags=()=>delivery.postMessage('tags')
delivery.onmessage=({data})=>{
  // 태그만 바뀌었으면 적던 답장도 그대로 두고 태그만 새로 읽는다. 태그가 보이지 않는 화면과 가상 고객 화면은 읽지 않는다.
  if(data==='tags')return links&&document.querySelector('.mailbox,.tagTable')&&links.readMessages().catch(()=>{})
  if(!document.querySelector('.mailbox')||keeping())return
  // 옮기는 중이거나 가상 고객 화면이면 화면을 옮길 때와 같게 한다.
  if(links&&location.hash===shownHash)links.load(keeping)
  else window.onhashchange()
}
const mailSettings=document.querySelector('meta[name=delivery]')
const mailMode=mailSettings?.content||'off'
const channel=mailSettings?.dataset.channel||undefined
const desk=mailSettings?.dataset.address||''
const sendLabel=!can('mail')?'메일 조회 전용':{virtual:'가상 발송',external:'외부 발송 요청',off:'발송 불가'}[mailMode]
const canSend=can('mail')&&mailMode!=='off'
const stateLabels={pending:'발송 대기',processing:'처리 중',success:'SMTP 접수 완료',failed:'실패',unknown:'결과 미확인'}
export const mailRequest=(url,data)=>requestJSON(url,data===undefined?{}:{method:'POST',body:JSON.stringify(data)})

function fileData(file){
  return new Promise((resolve,reject)=>{
    const reader=new FileReader()
    reader.onerror=()=>reject(Error('파일을 읽지 못했습니다.'))
    reader.onload=()=>resolve({filename:file.name,data:reader.result.split(',')[1]})
    reader.readAsDataURL(file)
  })
}
const fileSize=size=>size<1024?size+' B':size<1024**2?(size/1024).toFixed(1)+' KB':(size/1024**2).toFixed(1)+' MB'
function deliveryKey(){
  if(crypto.randomUUID)return crypto.randomUUID()
  // HTTP에서도 사용할 수 있는 UUID v4. 서버는 하이픈 없는 32자리도 받는다.
  const bytes=crypto.getRandomValues(new Uint8Array(16))
  bytes[6]=(bytes[6]&0x0f)|0x40
  bytes[8]=(bytes[8]&0x3f)|0x80
  return Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('')
}
function compose(panel,url,identity,parent){
  if(!canSend)return panel.textContent=sendLabel
  panel.innerHTML=`<form class="draft">
    <h2>${parent?'답장':'새 메일'}</h2>
    <label>받는 사람<input type="email" name="to" required></label>
    <label>참조<input type="email" name="cc" multiple placeholder="여러 주소는 쉼표로 구분"></label>
    <label>제목<input name="title" required></label>
    <label>본문<textarea name="body" rows="8"></textarea></label>
    <label>첨부 · 합계 10 MiB 이하<input type="file" name="files" multiple></label>
    <output></output><b role="alert"></b>
    <button>${sendLabel}</button>
  </form>`
  const form=panel.querySelector('form'), fields=form.elements
  if(mailMode==='external'&&!identity){
    const label=element('label','관련 업무'),select=element('select','',{name:'work'})
    select.add(new Option('선택 안 함'))
    select.options[0].value=''
    for(const m of links.rows().filter(m=>m.qid)){
      select.add(new Option(`견적요청 · ${m.number||("초안 #"+m.qid)} · ${m.customer}`,'quote_id/'+m.qid,false,m.id===parent?.id))
    }
    for(const e of links.estimates().filter(e=>!e.mid))select.add(new Option(`견적서 · ${e.number||("초안 #"+e.id)} · ${e.customer}`,'estimate_id/'+e.id))
    for(const o of links.orders())select.add(new Option(`수주 · ${links.orderNo(o)} · ${o.customer}`,'order_id/'+o.id))
    label.append(select)
    form.querySelector('output').before(label)
  }
  fields.to.value=identity?desk:parent?.sent?parent.recipients[0]:parent?.sender_address||''
  fields.to.readOnly=!!identity
  if(parent)fields.title.value='Re: '+parent.title
  fields.files.onchange=()=>{
    form.querySelector('output').textContent=Array.from(fields.files.files,f=>f.name+' · '+fileSize(f.size)).join('\n')
  }
  // 화면을 연 때의 값과 견준다. 첨부는 처음에 없으므로 고른 것이 있으면 적은 것이다. phase는 보내는 중(sending)이거나 보냄(sent)이다.
  const content=()=>JSON.stringify([fields.to,fields.cc,fields.title,fields.body,fields.work].map(field=>field?.value)),first=content()
  let phase=''
  setUnsaved(()=>form.isConnected&&phase!=='sent'&&(phase||content()!==first||fields.files.files.length>0))
  let key=deliveryKey()
  form.onsubmit=async event=>{
    event.preventDefault()
    const button=form.querySelector('button')
    if(button.disabled)return
    const controls=form.querySelectorAll('input,textarea,select,button')
    for(const control of controls)control.disabled=true
    phase='sending'
    button.textContent=sendLabel
    form.querySelector('[role=alert]').textContent=''
    try{
      const files=[...fields.files.files]
      if(files.reduce((sum,f)=>sum+f.size,0)>10*1024*1024)throw Error('첨부 합계가 10 MiB를 초과했습니다.')
      const draft={key,mode:mailMode,channel,name:identity?.name,to:fields.to.value,cc:fields.cc.value,
        title:fields.title.value,body:fields.body.value,reply_to:parent?.id}
      if(fields.work&&!fields.work.value)draft.quote_id=null
      if(fields.work?.value){
        const [kind,id]=fields.work.value.split('/')
        draft[kind]=Number(id)
      }
      draft.files=await Promise.all(files.map(fileData))
      const id=await mailRequest(url,draft)
      delivery.postMessage('refresh')
      phase='sent'
      // 보내는 중에 다른 곳으로 옮기기로 했으면 그대로 둔다.
      if(form.isConnected&&location.hash===shownHash)location.hash=id.request_id?'sent':'sent/'+id
    }catch(error){
      if(error.status===409&&mailMode==='virtual'){
        key=deliveryKey()
        button.textContent='새 메일로 발송'
      }
      form.querySelector('[role=alert]').textContent=error.message
      phase=''
      for(const control of controls)control.disabled=false
      if(!form.isConnected)alert(error.message)
    }
  }
}
// 첨부의 종류(kind)는 서버가 정한다. 볼 수 없는 종류에는 [다운로드]만, 실행 파일에는 까닭만 둔다.
const attached=new Map()
const blocked=f=>f.kind==='blocked'?'<small role="note">실행 파일이라 받거나 볼 수 없습니다.</small>':''
const downloadLink=f=>`<a download href="${f.url}">다운로드</a>`
function fileRow(file,url,mid){
  const f={...file,url:`${url}/${mid}/${file.id}`,page:`#file/${mid}/${file.id}`}
  attached.set(f.id,f)
  return `<div class="file"><b>${safe(f.filename)}</b><small>${fileSize(f.size)}</small>${blocked(f)||
    (f.kind?`<button type="button" data-view="${f.id}">미리보기</button>`:'')+downloadLink(f)}</div>`
}
// 지금 화면 위에 창으로 연다. 화면을 다시 그리지 않으므로 견적서에 적던 값과 펼친 메일이 그대로 남는다.
const viewer=document.body.appendChild(document.createElement('dialog'))
viewer.className='viewer'
viewer.setAttribute('aria-labelledby','viewerHeading')
viewer.onclose=()=>viewer.replaceChildren()
addEventListener('hashchange',()=>viewer.close())
document.addEventListener('click',event=>{
  const button=event.target.closest('[data-view]')
  if(!button)return
  const f=attached.get(Number(button.dataset.view))
  viewer.innerHTML=`<h2 id="viewerHeading">${safe(f.filename)}</h2><div class="shown"></div>
    <div class="viewerActions"><small>${fileSize(f.size)}</small>${downloadLink(f)}<a href="${f.page}" target="_blank">새 탭에서 열기 ↗</a>
      <button type="button">닫기</button></div>`
  viewer.querySelector('button').onclick=()=>viewer.close()
  viewer.showModal()
  showFile(viewer.querySelector('.shown'),f)
})
// 첨부에서 온 글자는 모두 textContent로 넣는다.
function element(tag,text='',attributes={}){
  const el=document.createElement(tag)
  el.textContent=text
  return Object.assign(el,attributes)
}
async function showFile(host,f){
  const fail=message=>host.replaceChildren(element('p',message),element('p','내려받아 확인해 주세요.'))
  host.setAttribute('role','status')
  host.textContent='불러오는 중입니다.'
  try{
    const response=await fetch(f.url+'/view').catch(()=>{throw Error('서버에 연결하지 못했습니다.')})
    if(!response.ok)throw Error((await response.json().catch(()=>({}))).message||'첨부를 불러오지 못했습니다.')
    if(f.kind==='image'){
      const src=URL.createObjectURL(await response.blob())
      return host.replaceChildren(element('img','',{src,alt:f.filename,onload:()=>URL.revokeObjectURL(src),
        onerror:()=>fail('그림이 깨져 볼 수 없습니다.')}))
    }
    if(f.kind==='pdf'){
      await response.blob()
      if(navigator.pdfViewerEnabled===false)return fail('이 브라우저는 PDF를 바로 보여 주지 못합니다.')
      return host.replaceChildren(element('iframe','',{src:f.url+'/view',title:f.filename}))
    }
    const data=await response.json()
    host.replaceChildren(...data.notes.map(note=>element('small',note)))
    if(f.kind==='text')host.append(element('pre',data.text))
    else showSheets(host,data.sheets)
  }catch(error){fail(error.message)}
}
function showSheets(host,sheets){
  const tabs=element('div','',{className:'sheetTabs'}),place=element('div')
  tabs.append(...sheets.map((sheet,i)=>element('button',sheet.name,{type:'button',onclick(){
    tabs.childNodes.forEach((tab,n)=>tab.setAttribute('aria-pressed',n===i))
    place.replaceChildren(...sheet.notes.map(note=>element('small',note)),
      sheet.rows.length?excelTable(sheet):element('p','빈 시트입니다.'))
    host.scrollTop=0
  }})))
  host.append(tabs,place)
  tabs.firstChild.click()
}
function excelTable({rows,merges}){
  const letter=n=>n<26?String.fromCharCode(65+n):letter(Math.floor(n/26)-1)+letter(n%26)
  const table=element('table'),head=table.createTHead().insertRow(),body=table.createTBody()
  head.append(element('th'),...rows[0].map((_,col)=>element('th',letter(col))))
  const spans=new Map(),covered=new Set()
  for(const [top,left,rowSpan,colSpan] of merges){
    spans.set(top+','+left,{rowSpan,colSpan})
    for(let row=top;row<top+rowSpan;row++)for(let col=left;col<left+colSpan;col++)if(row!==top||col!==left)covered.add(row+','+col)
  }
  rows.forEach((cells,row)=>{
    const line=body.insertRow()
    line.append(element('th',row+1))
    cells.forEach((text,col)=>{
      const at=row+','+col
      if(!covered.has(at))line.append(element('td',text,spans.get(at)))
    })
  })
  return table
}
// [새 탭에서 열기]로 연 화면. 메일의 첨부 목록에서 이름과 종류를 다시 읽는다.
async function showFilePage(target,url,mid,fid){
  target.textContent=''
  try{
    const m=await mailRequest(url+'/'+Number(mid),{}),file=m.files.find(f=>f.id===Number(fid))
    if(!file)throw Error('첨부가 없습니다.')
    document.title=file.filename
    target.innerHTML=`<section class="viewer"><h2>${safe(file.filename)}</h2>
      <div class="viewerActions"><small>${fileSize(file.size)}</small><a href="#${m.sent?'sent':'mail'}/${m.id}">메일에서 보기 ↗</a></div><div class="shown"></div></section>`
    const f={...file,url:`${url}/${m.id}/${file.id}`},actions=target.querySelector('a')
    if(blocked(f))return target.querySelector('.shown').innerHTML=blocked(f)
    actions.insertAdjacentHTML('beforebegin',downloadLink(f))
    await showFile(target.querySelector('.shown'),f)
  }catch(error){target.innerHTML=`<section class="viewer"><p role="alert">${safe(error.message)}</p></section>`}
}
// 첨부가 둘 이상이면 한 번에 받을 수 있다. 실행 파일은 서버가 빼고 묶는다.
function filesHtml(m,url){
  const refused=m.files.filter(blocked).length
  return `<div class="filesHead"><b>첨부파일 ${m.files.length}</b>${m.files.length-refused<2?'':`${refused?`<small>실행 파일 ${refused}개는 빠집니다</small>`:''}<a download href="${url}/${m.id}/files.zip">전체 다운로드</a>`}</div>
    <div class="files">${m.files.map(f=>fileRow(f,url,m.id)).join('')}</div>`
}
// 앱을 띄우는 쪽이 알려 준 우리 주소나 회사 도메인의 주소인지 본다. 도메인은 짐작하지 않는다.
const isOurs=address=>{
  const {addresses,domains}=links.our(),name=address.toLowerCase()
  return addresses.includes(name)||domains.includes(name.split('@').at(-1))
}
// 주소로 찾을 수 있는 값인지. 서버(backend/mail/search.py의 _read_address)가 거절할 값은 링크로 만들지 않는다.
const searchable=address=>[...address.toLowerCase()].length<=254&&/^[^@\p{C}\p{Z}]+@[^@\p{C}\p{Z}]+$/u.test(address)
// 받은 메일과 보낸 메일을 함께 보는 목록(#all)의 주소에 남기는, 온 메일함. 보낸 메일에서 왔을 때만 적는다.
// 조건의 이름 가운데 from은 기간의 시작일이므로 origin이라 한다.
export const origin=()=>route()[0]==='sent'||route()[0]==='all'&&hashQuery().get('origin')==='sent'?'&origin=sent':''
// 한 줄에 한 주소. 이름을 모르면 비워 두고 짐작하지 않는다. 이름의 글자 방향이 옆의 주소를 뒤집지 못하게 저마다 bdi로 감싼다.
// 소속 자리(.addressOwner)는 직원 화면에만 있다. 메일 상세(edit)에서는 눌러서 연락처를 추가하거나 고치고, 업무의 연결된 메일에서는 이름만 보인다.
const ownerHtml=(address,edit)=>isOurs(address)?'사내 주소':links.ownerHtml(address,edit)
const mostPeople=6
function peopleHtml(m,tab,edit){
  const named=(list,names)=>(list||[]).map((address,i)=>[names?.[i]||'',address])
  const from=[m.sender===m.sender_address?'':m.sender||'',m.sender_address||''],to=named(m.recipients,m.recipient_names)
  const rows=[['보낸 사람',[from]],['받는 사람',to.length?to:[['','—']]],['참조',named(m.cc,m.cc_names)]]
    .flatMap(([kind,list])=>list.map(([name,address],i)=>({kind:i?'':kind,name,address})))
  const shown=rows.length>mostPeople?mostPeople-1:rows.length
  const owner=(name,address)=>!links||!address.includes('@')?'':`<span class="addressOwner" data-address="${safe(address.toLowerCase())}" data-name="${safe(name)}" ${edit?'data-edit':''}>${ownerHtml(address.toLowerCase(),edit)}</span>`
  return `<div class="people">${rows.map(({kind,name,address},i)=>`<div class="person" ${i<shown?'':'hidden'}><small>${kind}</small>
      <bdi title="${safe(name)}">${safe(name)}</bdi><bdi class="address" title="${safe(address)}">${links&&searchable(address)?`<a href="#all?addr=${encodeURIComponent(address.toLowerCase())}${origin()}" ${tab}>${safe(address)}</a>`:safe(address)}</bdi>${owner(name,address)}</div>`).join('')}
    ${shown<rows.length?`<button type="button" class="quiet morePeople">외 ${rows.length-shown}명 보기</button>`:''}</div>`
}
// 연락처를 저장했거나 자료를 새로 읽었으면 열린 메일의 소속만 다시 채운다. 본문과 스크롤은 그대로 둔다.
export function fillOwners(){
  const fresh=document.createElement('template')
  for(const el of document.querySelectorAll('.addressOwner')){
    fresh.innerHTML=ownerHtml(el.dataset.address,'edit' in el.dataset)
    if(fresh.content.textContent!==el.textContent)el.replaceChildren(fresh.content)
  }
}
document.addEventListener('click',event=>{
  const button=event.target.closest('.morePeople')
  if(!button)return
  const hidden=[...button.parentElement.querySelectorAll('.person[hidden]')]
  for(const row of hidden)row.hidden=false
  button.remove()
  // 누른 단추가 사라지므로 새로 보인 첫 줄로 초점을 옮긴다.
  focusText(hidden[0])
})
// 메일 원문. 직원 화면의 주소는 그 주소가 든 받은 메일과 보낸 메일을 함께 찾는 링크다. tab은 링크를 새 탭에 열게 하는 속성이다.
export const letterHtml=(m,url,tab='',edit=false)=>`${peopleHtml(m,tab,edit)}
      <small>${[m.type&&'구분　'+m.type,m.company&&'고객사　'+m.company,'발신　'+(m.sent_at||'—'),'수신　'+(m.received_at||m.time||'—')].filter(Boolean).map(safe).join('　')}</small>
      <article>${safe(m.body)}</article>
      ${m.files.length?filesHtml(m,url):''}`
// 메일에서 찾는 곳. 고객사는 보낸 회사와 이어진 업무의 고객사를 모두 보고, 직원 화면에서는 태그 이름도 본다.
// 직원 메일함의 목록은 서버가 같은 곳에서 찾는다. 찾는 곳을 바꾸면 backend/mail/search.py도 함께 바꾼다.
export const mailTexts=m=>[m.sender,m.sender_address,m.company,...m.works?.flatMap(w=>[w.customer.name,w.customer.now])||[],m.title,bodies.get(m.id),...m.recipients||[],...links?.tagNames(m.id)||[]]
// 목록에는 본문이 없으므로 처음 찾을 때 읽어 둔다. 새로 읽었으면 true다.
const bodies=new Map()
export async function readBodies(list,url){
  if(list.every(m=>bodies.has(m.id)))return false
  for(const [id,body] of Object.entries(await mailRequest(url+'/bodies')))bodies.set(Number(id),body)
  return true
}
export const noBodies='<small role="alert">본문을 불러오지 못해 본문에서는 찾지 못했습니다.</small>'
// 주소의 화면 이름이 가리키는 메일함. 받은 메일과 보낸 메일을 함께 보는 all은 직원 화면에만 있다.
const boxOf=(page,identity)=>page==='sent'||page==='all'&&!identity?page:'mail'
// 찾기와 고른 메일을 두고 목록만 그린다. 직원의 목록은 list.js가 그린다.
function drawMessages(target,messages,url,identity){
  const [page,key]=route(),sent=page==='sent',list=messages.filter(m=>m.sent===sent),kind=boxOf(page,identity),host=target.querySelector('.mailbox section')
  if(!identity)return links.drawList({form:target.querySelector('.conditions'),list:host,savedName:target.querySelector('.savedName')},kind,Number(key)||0)
  const item=m=>`<a class="item ${m.id==key?'active':''}" href="#${kind}/${m.id}${searched[kind]}">
      <time>${safe(m.time)}</time><b>${safe(sent?m.recipients.join(', '):[m.sender,m.sender_address,m.company].filter(Boolean).join(' · '))}</b>
      <div>${safe(m.title)}</div><small>${sent?'':m.is_read||m.id==key?'읽음':'안 읽음'} ${m.attached?'📎 첨부':''}</small>
      </a>`
  searchList(host,{page:kind,name:sent?'보낸 메일':'메일',hint:(sent?'받는 사람':'보낸 사람')+', 고객사, 제목, 본문',list,texts:mailTexts,
    more:()=>readBodies(list,url),failed:noBodies,none:'<p>메일이 없습니다.</p>',draw:found=>found.map(item).join('')})
}
// 지금 메일함의 목록만 새 자료로 다시 그린다. 찾는 말과 고른 메일, 스크롤이 남고 목록에 있던 초점은 같은 메일로 돌아간다.
// 조건이 있으면 새 답까지 그린 뒤 true다. 메일함이 없거나 다른 화면으로 옮기는 중이면 그리지 않고 false를 돌려준다.
let drawList
export async function redrawList(){
  if(!document.querySelector('.mailbox')||location.hash!==shownHash)return false
  checkThread()
  return drawList()
}
// 메일 화면 위의 줄. page는 고른 것(mail, sent, tags)이고 all이면 아무것도 고르지 않은 모양이다. 태그 관리와 날짜, 저장 필터는 직원 화면에만 있다.
export function mailbar(page,identity){
  const link=(name,text)=>`<a href="#${name}" ${page===name?'class="chosen" aria-current="page"':''}>${text}</a>`
  const boxes=link('mail','받은 메일')+link('sent','보낸 메일'),write=text=>canSend?`<a href="#write" class="${text}">＋ 새 메일</a>`:''
  const who=`<b>${safe(identity?.name||"직원")} · ${safe(identity?.address||desk||'저장 메일')}</b><small>${mailMode==='virtual'?'가상 발송 전용 · 외부 전송 없음':sendLabel}</small>`
  if(identity)return `<div class="mailbar">${boxes}${write('')}${who}</div>`
  const today=new Date().toLocaleDateString('ko-KR',{timeZone:'Asia/Seoul',year:'numeric',month:'numeric',day:'numeric',weekday:'long'})
  return `<div class="mailbar staff">${boxes}${link('tags','태그 관리')}<time>${today}</time>${who}
    <div>${page==='tags'?'':'<button type="button" class="savedName" aria-haspopup="dialog">저장 필터</button>'}${write('compose')}</div>${extension&&!['tags','all'].includes(page)?'<span class="mailExtension"></span>':''}</div>`
}
export async function showMailbox(messages,url,identity,actions,dispatch){
  const [page,key,file]=route()
  if(page==='file')return showFilePage(document.getElementById('app'),url,key,file)
  const kind=boxOf(page,identity),latest=()=>links?.messages()||messages
  const target=document.getElementById('app')
  const box=kind+' '+(identity?.address||desk)
  // 새 메일이 오거나 다른 메일을 골라도 찾기 칸은 다시 만들지 않는다.
  const fresh=target.querySelector('.mailbox')?.dataset.box!==box
  if(fresh)target.innerHTML=`${mailbar(kind,identity)}<div class="dispatch"></div>${identity?'':'<form class="search conditions" role="search"></form>'}<main class="mailbox" data-box="${safe(box)}"><section></section>${identity?'':'<div class="divider" role="separator" tabindex="0" aria-orientation="vertical" aria-label="목록 너비"></div>'}<section class="detail"></section></main>`
  if(kind==='sent'&&!identity)showRequests(target.querySelector('.dispatch'),url,dispatch,
    history=>showMailbox(links.messages(),url,identity,actions,history))
  drawMessages(target,messages,url,identity)
  drawList=()=>drawMessages(target,latest(),url,identity)
  const bar=target.querySelector('.mailExtension')
  if(fresh&&bar)extendBar(bar,kind,async()=>await links.readMessages()&&bar.isConnected&&await redrawList()&&bar.isConnected)
  const panel=document.createElement('section'),old=target.querySelector('.detail')
  panel.className='detail'
  panel.textContent='메일을 선택하세요.'
  // 가상 고객 화면에서 같은 메일을 다시 그리면 읽던 자리를 지킨다. 직원 화면은 list.js가 되돌린다.
  panel.dataset.at=location.hash
  const top=identity&&old.dataset.at===location.hash?old.scrollTop:0
  old.replaceWith(panel)
  if(page==='write')return compose(panel,url,identity)
  if(!key)return
  try{
    const id=Number(key)
    const item=messages.find(m=>m.id===id&&(page==='reply'||kind==='all'||m.sent===(kind==='sent')))
    if(!item)throw Error('메일이 없습니다.')
    const {sent}=item
    let m,error
    try{m=await mailRequest(url+'/'+id,{})}
    catch(reason){
      // 연 메일을 읽지 못해도 대화는 보인다. 그사이 지워진 메일은 없다고만 알린다.
      if(page==='reply'||reason.status===404)throw reason
      error=reason
    }
    if(!panel.isConnected)return
    const replyNotice=canSend?'현재 발송 방식이나 계정으로 이 메일에 답장할 수 없습니다.':sendLabel
    if(page==='reply'&&!m.can_reply)return panel.textContent=replyNotice
    if(page==='reply')return compose(panel,url,identity,m)
    const sender=async m=>m.provider?await accountText(m):'',from=m&&await sender(m)
    if(!panel.isConnected)return
    panel.innerHTML=`<div class="mailTitle"><h2>${safe(item.title)}</h2><time title="${safe(item.time||'')}">${safe(shortTime(item.time))}</time></div>
      <div class="thread"></div>`
    // 원문을 읽어야 아는 것. 답장, 태그, 업무, 발송 정보를 대화의 앞뒤에 넣는다.
    const complete=(m,from)=>{
      const title=panel.querySelector('.mailTitle')
      title.insertAdjacentHTML('beforebegin',`<div class="detailTop">${links?'<div class="mailTags"></div>':''}${m.can_reply?`<a href="#reply/${id}">답장</a>`:''}</div>`)
      if(!m.can_reply)title.insertAdjacentHTML('afterend',`<small>${replyNotice}</small>`)
      panel.insertAdjacentHTML('beforeend',`${m.sent&&m.source==='virtual'?'<small>가상 발송 · 외부 전송 없음</small>':''}
        ${m.provider?`<small>${safe(from)} · ${safe(m.folder)} · ${safe(m.uidvalidity||'—')} / ${safe(m.uid)}
        ${m.request_id?stateLabels[m.dispatch_state]+' · '+safe(m.result)+' · '+safe(m.request_id):''}</small>`:''}`)
      if(sent&&actions&&m.provider){
        showWork(panel,m)
        if(!m.request_id)manualLink(panel,url,m,dispatch.requests)
      }
      if(!sent&&actions)actions(panel,id)
      links?.showTags(panel.querySelector('.mailTags'),id)
    }
    if(m)complete(m,from)
    const thread=panel.querySelector('.thread')
    showThread(thread,{key:url+'/'+id,item,letter:m,error,
      // 다시 읽어 되면 나머지를 채운다. 내려 읽던 중이면 대화의 자리를 지킨다.
      async whole(m){
        const from=await sender(m)
        if(!thread.isConnected)return
        const top=thread.getBoundingClientRect().top
        complete(m,from)
        // 다른 화면으로 옮기는 중이면 주소가 이 메일이 아니다.
        if(location.hash===shownHash)links?.addDeletion()
        if(panel.scrollTop)panel.scrollTop+=thread.getBoundingClientRect().top-top
      },
      // 메일이 새로 왔거나 지워졌으면 값이 달라진다.
      stamp:()=>latest().length+'/'+latest().reduce((last,m)=>Math.max(last,m.id),0),
      html:letter=>{
        const {company,type}=letter.id===id?{}:latest().find(m=>m.id===letter.id)||{}
        return letterHtml({...letter,company,type},url,'',!identity)
      },
      async load(mid){
        try{return await mailRequest(url+'/'+mid,{})}
        catch(error){
          if(mid===id&&error.status===404&&thread.isConnected)panel.textContent=error.message
          throw error
        }
      },
      find:()=>mailRequest(`${url}/${id}/thread`),
      read(id){
        const m=latest().find(m=>m.id===id)
        if(m)m.is_read=true
        links?links.drawRows():drawList()
      }})
    panel.scrollTop=top
  }catch(error){panel.textContent=error.message}
}

function showWork(host,item){
  if(item.quote_id)host.append(element('a','견적요청 '+(links.rows().find(m=>m.qid===item.quote_id)?.number||("초안 #"+(item.quote_id||item.estimate_id))),
    {href:'#quote/'+item.quote_id}))
  if(item.estimate_id)host.append(element('a','견적서 '+(links.estimates().find(e=>e.id===item.estimate_id)?.number||("초안 #"+(item.quote_id||item.estimate_id))),
    {href:'#quote/'+item.estimate_id}))
  if(item.order_id)host.append(element('a','수주 '+(links.orders().find(o=>o.id===item.order_id)?.number||item.order_id),
    {href:'#orders/'+item.order_id}))
}

function manualLink(panel,url,m,requests){
  const choices=requests.filter(r=>r.can_compare&&r.source===m.provider&&r.account===m.account&&r.parent!==m.id)
  if(!choices.length)return
  const select=element('select','',{className:'originalPick'}),button=element('button','원본 연결',{disabled:true})
  const note=element('small'),info=element('div')
  select.setAttribute('aria-label','발송 요청 선택')
  select.add(new Option('연결할 발송 요청 선택',''))
  for(const r of choices)select.add(new Option(`${r.updated} · ${r.title} · ${r.recipients.join(', ')} · ${r.request_id}`,r.request_id))
  select.onchange=async()=>{
    const r=choices.find(r=>r.request_id===select.value)
    info.replaceChildren()
    button.disabled=true
    note.textContent=''
    if(r){
      info.append(element('p',`${stateLabels[r.state]} · ${r.sender_address} → ${r.recipients.join(', ')} · ${r.attempt}차`))
      showWork(info,r)
      try{
        const check=await mailRequest(url,{mode:mailMode,channel,compare:r.request_id,attempt:r.attempt,mid:m.id})
        if(select.value!==r.request_id)return
        note.textContent=check.different.length?'요청과 다른 항목 · '+check.different.join(', '):'주소·제목·본문·첨부 일치'
        button.disabled=!r.can_link
      }catch(error){if(select.value===r.request_id)note.textContent=error.message}
    }
  }
  button.onclick=async()=>{
    const r=choices.find(r=>r.request_id===select.value)
    if(!r||!confirm(`이 원본을 ‘${r.title}’ 요청에 연결할까요? 발송 결과는 유지되며 연결은 변경할 수 없습니다.`))return
    button.disabled=select.disabled=true
    const redraw=links.redrawHere()
    try{
      await mailRequest(url,{mode:mailMode,channel,link:r.request_id,attempt:r.attempt,mid:m.id})
      delivery.postMessage('refresh')
      await redraw()
    }catch(error){
      links.tell(note,error.message)
      select.disabled=false
    }
  }
  panel.append(element('b',can('mail')?'발송 요청과 수동 연결':'발송 요청과 비교'),select,info,note,button)
}

function showRequests(host,url,{requests,more_requests,all},showHistory){
  const list=element('div')
  host.replaceChildren()
  if(!requests.length)return
  const refresh=element('button','결과 새로고침',{onclick:()=>links.load()})
  host.append(element('b',all?'외부 발송 요청 전체':'외부 발송 요청'),refresh)
  if(all)host.append(element('small',' 전체 목록은 자동 갱신을 멈춥니다. 새로고침하면 최근 요청을 표시합니다.'))
  if(more_requests){
    const more=element('button','전체 요청 보기')
    more.onclick=async()=>{
      more.disabled=true
      try{
        const history=await mailRequest(url+'/history')
        if(list.isConnected)await showHistory({...history,all:true})
      }catch(error){
        more.disabled=false
        host.append(element('small',error.message))
      }
    }
    host.append(more)
  }
  host.append(list)
  // 최근 요청 목록만 갱신한다. 이전 화면에서 시작한 응답은 버린다.
  const active=()=>list.isConnected&&route()[0]==='sent'&&!route()[1]&&!host.querySelector('button:disabled')
  if(!all&&active()&&requests.some(r=>['pending','processing'].includes(r.state))){
    const versions=JSON.stringify(requests.map(r=>[r.request_id,r.version,r.retry_blocked]))
    setTimeout(async function poll(){
      if(!active())return
      try{
        const progress=await mailRequest(url+'/progress')
        if(!active())return
        if(JSON.stringify(progress)===versions)return setTimeout(poll,2000)
        const next=await mailRequest(url+'/requests')
        if(active()){
          const top=list.scrollTop
          showRequests(host,url,next,showHistory)
          host.querySelector('div')?.scrollTo(0,top)
        }
      }catch(error){if(active())host.append(element('small',error.message))}
    },2000)
  }
  for(const r of requests){
    const row=element('p')
    const status=r.mid?' · 원본 연결 완료':r.state==='success'?' · 원본 수집 대기':''
    row.append(element('b',stateLabels[r.state]+status+' · '+r.title),
      element('small',r.sender_address+' → '+r.recipients.join(', ')+' · '+r.updated+' · '+r.request_id),
      element('span',r.result))
    if(r.mid)row.append(element('a','원본 열기',{href:'#sent/'+r.mid}))
    else if(r.can_link)row.append(element('small','보낸 메일에서 미연결 원본을 열면 수동으로 연결할 수 있습니다.'))
    showWork(row,r)
    if(r.retry_blocked)row.append('발신 원본 후보가 있어 재시도를 차단했습니다. 접수 근거를 확인하세요.')
    if(r.state==='unknown')row.append('외부 접수 여부를 확인하세요. 자동으로 다시 보내지 않습니다.')
    if(r.can_retry){
      const button=element('button','다시 발송')
      button.onclick=async()=>{
        button.disabled=true
        const redraw=links.redrawHere()
        try{
          await mailRequest(url,{mode:mailMode,channel,retry:r.request_id,attempt:r.attempt})
          await redraw()
        }catch(error){
          if(row.isConnected&&location.hash===shownHash)row.append(error.message)
          else alert(error.message)
        }
      }
      row.append(button)
    }
    list.append(row)
  }
}
