// 견적서와 수주 아래의 연결된 메일, 발주를 올리기 전에 이을 메일 고르기, 제품 분석에 펼쳐 두는 메일.
import {reason,quoteRequest} from '../common/api.js'
import {foundLimit,moreFound,openFinder} from '../common/finder.js'
import {safe} from '../common/page.js'
import {having,hasWords} from '../common/search.js'
import {letterHtml,mailRequest,mailTexts,noBodies,readBodies} from './view.js'

// current는 새로 읽은 견적서나 수주를 돌려준다.
export function createLinkedMails({host:app,finder,getMessages,current,refresh}){
const mailFrom=m=>[m.sent?'받는 사람 '+m.recipients.join(', '):m.sender,m.company,m.time].filter(Boolean).join(' · ')
const mailFacts=m=>`<b>${safe(m.title)}</b><small>${m.sent?'보낸 메일　':''}${safe(mailFrom(m))}${m.attached?'　📎 첨부':''}</small>`

// 누르면 그 자리에서 메일의 본문과 첨부를 펼친다. 한 번 읽은 원문은 바뀌지 않으므로 다시 요청하지 않는다.
const letters=new Map()
const letterEntry=(m,tag='')=>`<details data-letter="${m.id}"><summary>${tag?`<em>${tag}</em>`:''}<span>${mailFacts(m)}</span></summary><div class="letter"></div></details>`
async function openLetter(details,tab=''){
  const mid=Number(details.dataset.letter),host=details.querySelector('.letter'),m=getMessages().find(m=>m.id===mid)
  if(host.dataset.shown)return
  host.dataset.shown='1'
  try{
    if(!letters.has(mid)){
      host.textContent='불러오는 중입니다.'
      letters.set(mid,await mailRequest('./messages/staff/'+mid,{}))
    }
    host.innerHTML=`${letterHtml({...letters.get(mid),company:m.company,type:m.type},'./messages/staff',tab)}
      <a href="#${m.sent?'sent':'mail'}/${mid}" ${tab}>메일에서 보기 ↗</a>`
  }catch(error){
    delete host.dataset.shown
    host.innerHTML=`<p role="alert">${error.status?safe(error.message):'메일을 불러오지 못했습니다. 서버 연결을 확인해 주세요.'}</p><button type="button" class="quiet">다시 시도</button>`
    host.querySelector('button').onclick=()=>openLetter(details,tab)
  }
}
// 제품 분석 상세가 다시 그려져도 펼친 메일과 읽던 위치를 그대로 둔다. 다른 견적요청이나 발주(key)에서는 접힌 채로 시작한다.
let reading={}
function keepLetters(host,key){
  if(reading.key!==key)reading={key,tops:new Map()}
  const {tops}=reading
  for(const details of host.querySelectorAll('details')){
    const mid=details.dataset.letter,letter=details.querySelector('.letter')
    details.ontoggle=()=>{
      if(!details.isConnected)return
      if(!details.open)return tops.delete(mid)
      if(!tops.has(mid))tops.set(mid,0)
      openLetter(details)
    }
    letter.onscroll=()=>{if(tops.has(mid)&&letter.isConnected)tops.set(mid,letter.scrollTop)}
    if(!tops.has(mid))continue
    details.open=true
    openLetter(details)
    letter.scrollTop=tops.get(mid)
  }
}

// 제품 창의 왼쪽 칸(host)에 메일을 보인다. mails는 [{id,tag}]이고 처음은 첫 메일이다. 보일 메일이 없으면 false를 돌려준다.
// 창을 닫았다 열어도 같은 견적요청이나 발주(key)에서는 고른 메일과 읽던 자리가 남는다. 상세의 칸과는 너비가 달라 자리를 따로 적는다.
let aside={}
function showBeside(host,mails,key){
  const shown=mails.flatMap(({id,tag})=>getMessages().filter(m=>m.id===id).map(m=>({m,tag})))
  if(!shown.length)return false
  if(aside.key!==key)aside={key,tops:new Map()}
  const {tops}=aside,label=({m,tag})=>safe(`${tag} · ${m.title}`)
  host.innerHTML=`<div class="besideTop">${shown.length>1?`<select aria-label="메일 고르기">${shown.map(s=>`<option value="${s.m.id}">${label(s)}</option>`).join('')}</select>`:`<b title="${label(shown[0])}">${label(shown[0])}</b>`}</div>
    <div class="besideLetter" tabindex="0" role="region" aria-label="메일"></div>`
  const pick=host.querySelector('select'),place=host.querySelector('.besideLetter')
  async function draw(){
    const {id}=(shown.find(s=>s.m.id===aside.mail)||shown[0]).m
    aside.mail=id
    if(pick)pick.value=id
    place.innerHTML=`<div data-letter="${id}"><div class="letter"></div></div>`
    const entry=place.firstChild
    const back=()=>{if(entry.isConnected)place.scrollTop=tops.get(id)||0}
    back()
    // 이미 읽은 원문은 바로 그려진다. 처음 읽는 메일은 답이 온 뒤에 자리를 찾는다.
    await openLetter(entry,'target="_blank"')
    back()
  }
  // 닫힌 창에서는 자리를 알 수 없다.
  place.onscroll=()=>{if(place.clientHeight&&place.querySelector('article'))tops.set(aside.mail,place.scrollTop)}
  if(pick)pick.onchange=()=>{
    aside.mail=Number(pick.value)
    draw()
  }
  // 창이 열린 뒤에 불러야 자리를 옮길 수 있다.
  draw()
  return true
}

const mailPanel=editable=>`<div id="linkedMails"><header><h3>연결된 메일 <span></span></h3>${editable?'<button type="button" class="quiet">메일 찾기</button>':''}</header>
      <div class="letters"></div><small role="status"></small></div>`

// 열려 있는 찾기 창에서 본문도 찾게 한다.
function searchBodies(form){
  const {words}=form.elements
  readBodies(getMessages(),'./messages/staff').then(read=>{if(read&&form.isConnected&&words.value.trim())words.oninput()},()=>words.parentElement.insertAdjacentHTML('afterend',noBodies))
}
// 발주를 올리기 전에 이을 메일(list)을 여러 통 고르게 한다. 고른 메일의 번호를 돌려주고, 메일 없이 올리면 빈 배열, 그만두면 null이다.
const pickMails=list=>new Promise(done=>{
  const chosen=new Set()
  const form=openFinder('연결할 발주 메일','보낸 사람, 고객사, 제목, 본문, 태그',words=>{
    // 찾는 말을 바꿔도 고른 메일은 맨 위에 남긴다.
    const left=list.filter(m=>!chosen.has(m.id)&&hasWords(words,mailTexts(m)))
    return [...list.filter(m=>chosen.has(m.id)),...left.slice(0,foundLimit)].map(m=>`<label class="hit"><input type="checkbox" value="${m.id}" ${chosen.has(m.id)?'checked':''}><div>${mailFacts(m)}</div></label>`).join('')+moreFound(left.length)
      ||`<small>${safe(having(words.trim()))}메일이 없습니다.</small>`
  },'<div class="productActions"><button type="button">취소</button><button type="button">메일 없이 올리기</button><button disabled>연결하고 올리기</button></div>')
  const [,without,link]=form.querySelectorAll('.productActions button')
  form.querySelector('h2').insertAdjacentHTML('afterend',`<small>이 고객사에서 온 미등록 메일이 ${list.length}통 있습니다. 이 발주의 메일이면 골라 주세요.</small>`)
  const answer=mails=>{
    done(mails)
    finder.close()
  }
  form.querySelector('.found').onchange=event=>{
    const mid=Number(event.target.value)
    event.target.checked?chosen.add(mid):chosen.delete(mid)
    link.disabled=!chosen.size
  }
  without.onclick=()=>answer([])
  form.onsubmit=event=>{
    event.preventDefault()
    if(chosen.size)answer([...chosen])
  }
  finder.onclose=()=>done(null)
  searchBodies(form)
})
// 새로 온 메일을 읽지 못했을 때 어떻게 할지 묻는다. 돌려주는 값은 pickMails와 같고, 다시 확인하려면 'again'이다.
const askUnread=()=>new Promise(done=>{
  const form=openFinder('연결할 발주 메일','',()=>'','<div class="productActions"><button type="button">취소</button><button type="button">메일 없이 올리기</button><button>다시 확인</button></div>')
  const [,without,again]=form.querySelectorAll('.productActions button')
  form.querySelector('label').remove()
  form.querySelector('.found').remove()
  form.querySelector('h2').insertAdjacentHTML('afterend','<small>새로 온 메일을 확인하지 못했습니다. 다시 확인하거나 메일 없이 올려 주세요.</small>')
  const answer=value=>{
    done(value)
    finder.close()
  }
  without.onclick=()=>answer([])
  form.onsubmit=event=>{
    event.preventDefault()
    answer('again')
  }
  finder.onclose=()=>done(null)
  again.focus()
})

// e는 견적서나 수주(kind)다. keep이 있으면 서버에 저장하지 않고 그 함수에 넘긴다. previous는 다시 그리기 전의 같은 칸이다.
// 메일을 하나 잇는 함수를 돌려준다.
function bindMails(e,editable,kind='estimate',{keep,previous}={}){
  const name={estimate:'견적서',order:'수주'}[kind]
  const panel=app.querySelector('#linkedMails'),list=panel.querySelector('.letters'),status=panel.querySelector('[role=status]')
  const linked=()=>[...list.children].map(el=>Number(el.dataset.mail))
  const count=()=>{panel.querySelector('h3 span').textContent=list.children.length}
  function add(mid,note='',version='',original=false){
    const m=getMessages().find(m=>m.id===mid)
    if(!m)return
    list.insertAdjacentHTML('beforeend',`<div data-mail="${mid}" data-version="${version}">${original?'<b>원본 메일</b>':''}${letterEntry(m)}
      ${editable?`<div class="mailNote"><input maxlength="300" placeholder="메모" aria-label="${safe(m.title)} 메모"><button type="button" hidden class="retry">다시 저장</button><button type="button" class="remove">빼기</button></div>`:
        note?`<small>메모　${safe(note)}</small>`:''}</div>`)
    const entry=list.lastElementChild,input=entry.querySelector('.mailNote input')
    entry.querySelector('details').ontoggle=event=>{if(event.target.open)openLetter(event.target,'target="_blank"')}
    if(input){
      const remove=entry.querySelector('.remove'),retry=entry.querySelector('.retry')
      if(original)remove.remove()
      let pending
      input.defaultValue=input.value=note
      async function update(){
        input.readOnly=retry.disabled=true
        const saved=await save({action:'update',mail:mid,version,note:input.value},'메모를 저장했습니다.')
        if(saved){
          entry.dataset.version=version=saved
          input.value=input.defaultValue=input.value.trim()
        }
        retry.hidden=!!saved
        retry.disabled=false
        input.readOnly=remove.disabled||!entry.isConnected
        return !!saved
      }
      input.onchange=retry.onclick=()=>{pending=update()}
      remove.onclick=async()=>{
        if(!retry.hidden&&!retry.disabled)return alert('저장하지 못한 메모가 있습니다. 먼저 [다시 저장]을 눌러 주세요.')
        if(!confirm(`이 ${name}에서 메일을 뺄까요? 메일은 지워지지 않습니다.`))return
        remove.disabled=input.readOnly=true
        try{
          // 빼기를 누르면서 시작된 메모 저장이 실패하면 초안을 남긴다.
          if(pending&&!await pending)return
          if(!await save({action:'remove',mail:mid,version},'메일을 뺐습니다.'))return
          entry.remove()
          count()
        }finally{
          remove.disabled=false
          input.readOnly=!entry.isConnected
        }
      }
    }
    count()
  }
  async function save(data,message){
    if(keep){
      keep(data)
      return true
    }
    let error,savedVersion
    try{
      const result=await quoteRequest(`./${kind}-mails`,{method:'POST',body:JSON.stringify({[kind]:e.id,...data})})
      if(!result.ok)error=await reason(result,'메일 연결을 저장하지 못했습니다. 새로고침해 확인해 주세요.')
      else if(data.action!=='remove'){
        savedVersion=result.headers.get('Mail-Version')
        if(!savedVersion)error='연결 버전을 확인하지 못했습니다. 새로고침해 주세요.'
      }
    }catch{
      error='저장 결과를 확인하려면 새로고침해 주세요.'
    }
    status.textContent=error||message
    const refreshed=await refresh().catch(()=>false)
    if(!error)return data.action==='remove'||savedVersion
    // 응답만 유실됐거나 다른 화면에서 먼저 바꾼 연결을 확인한다. 작성 중인 표는 다시 그리지 않는다.
    const now=refreshed&&current(kind,e.id)
    if(now){
      const link=now.mails.find(l=>l.mid===data.mail)
      const entry=list.querySelector(`[data-mail="${data.mail}"]`)
      if(entry&&(!link||link.version!==data.version)){
        const draft=entry.querySelector('.mailNote')
        if(data.action==='update'&&draft)setAside(draft,link)
        entry.remove()
        count()
      }
      if(link&&!entry?.isConnected)add(link.mid,link.note,link.version,link.original)
    }
    alert(error)
    return false
  }
  // 다른 화면에서 연결이나 메모를 바꾼 메일의 저장하지 못한 메모는 복사할 수 있게 따로 남긴다.
  function setAside(draft,link){
    const input=draft.querySelector('input')
    input.onchange=null
    input.readOnly=true
    draft.querySelectorAll('button').forEach(button=>button.remove())
    draft.prepend(link?'연결 또는 메모 변경 · 미저장 메모':'연결 해제 · 미저장 메모')
    panel.append(draft)
  }
  for(const {mid,note,version,original} of e.mails)add(mid,note,version,original)
  count()
  if(!editable)return
  for(const draft of previous?.querySelectorAll('.mailNote')||[]){
    const old=draft.querySelector('input'),before=draft.closest('[data-mail]')
    if(!before){
      panel.append(draft)
      continue
    }
    const entry=list.querySelector(`[data-mail="${before.dataset.mail}"]`),input=entry?.querySelector('.mailNote input')
    // 방금 저장한 메모이거나 고치지 않은 메모다.
    if(old.value===old.defaultValue||input?.value===old.value.trim())continue
    if(entry?.dataset.version!==before.dataset.version)setAside(draft,entry)
    else{
      input.value=old.value
      entry.querySelector('.retry').hidden=false
    }
  }
  // 이었는지를 돌려준다.
  async function link(mail,note=''){
    const version=await save({action:'link',mail,note},'메일을 연결했습니다.')
    if(version)add(mail,note,version)
    return !!version
  }
  panel.querySelector('header button').onclick=()=>{
    const form=openFinder('메일 찾기','보낸 사람, 고객사, 제목, 본문, 태그',words=>{
      // 목록을 다시 그려도 고른 메일은 그대로 둔다.
      const chosen=Number(finder.querySelector('[name=mail]:checked')?.value)
      const known=[...linked(),e.original],left=getMessages().filter(m=>!known.includes(m.id)&&hasWords(words,mailTexts(m)))
      return left.slice(0,foundLimit).map(m=>`<label class="hit"><input type="radio" name="mail" value="${m.id}" required ${m.id===chosen?'checked':''}><div>${mailFacts(m)}</div></label>`).join('')+moreFound(left.length)
        ||`<small>${words.trim()?`${safe(having(words.trim()))}메일이 없습니다.`:'더 연결할 메일이 없습니다.'}</small>`
    },`<label>메모<input name="note" maxlength="300" placeholder="견적서에는 찍히지 않습니다."></label>
      <div class="productActions"><button type="button">닫기</button><button>연결</button></div>`)
    searchBodies(form)
    form.onsubmit=async event=>{
      event.preventDefault()
      const mail=Number(form.elements.mail?.value),note=form.elements.note.value.trim(),button=form.querySelector('.productActions button:last-child')
      if(!mail)return
      button.disabled=true
      // 그사이 창을 닫고 다른 찾기를 열었으면 그 창은 둔다.
      if(await link(mail,note)&&form.isConnected)finder.close()
      button.disabled=false
    }
  }
  return link
}

return {letterEntry,keepLetters,showBeside,mailPanel,bindMails,pickMails,askUnread}
}
