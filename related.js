// 견적서와 수주 아래에 보여 주는 연결된 메일과 메일 찾기, 업무 화면이 함께 쓰는 찾기 창.
const foundLimit=50
const moreFound=count=>count>foundLimit?`<small>${count-foundLimit}건이 더 있습니다. 찾는 말을 더 적어 주세요.</small>`:''
// 목록만 다시 그려 한글을 이어 치는 동안 입력이 끊기지 않게 한다.
function openFinder(title,label,draw,rest){
  finder.innerHTML=`<form><h2 id="finderHeading">${title}</h2><label>${label}<input type="search" name="words" autocomplete="off"></label>
    <div class="found" tabindex="-1"></div>${rest}</form>`
  const form=finder.querySelector('form'),words=form.elements.words,found=form.querySelector('.found')
  const show=()=>{found.innerHTML=draw(words.value);found.scrollTop=0}
  words.oninput=show
  // 화면을 다시 그려도 창을 남기려면 연 쪽에서 stay에 그 주소를 적는다. render가 새 자료로 redraw를 부른다.
  finder.stay=null
  finder.redraw=()=>{found.innerHTML=draw(words.value)}
  words.onkeydown=event=>{if(event.key==='Enter')event.preventDefault()}
  form.querySelector('.productActions [type=button]').onclick=()=>finder.close()
  finder.onclose=null
  show()
  finder.showModal()
  return form
}
const mailFrom=m=>[m.sent?'받는 사람 '+m.recipients.join(', '):m.sender,m.company,m.time].filter(Boolean).join(' · ')
const mailFacts=m=>`<b>${safe(m.title)}</b><small>${m.sent?'보낸 메일　':''}${safe(mailFrom(m))}${m.attached?'　📎 첨부':''}</small>`

// 누르면 그 자리에서 메일의 본문과 첨부를 펼친다. 한 번 읽은 원문은 바뀌지 않으므로 다시 요청하지 않는다.
const letters=new Map()
const letterEntry=(m,tag='')=>`<details data-letter="${m.id}"><summary>${tag?`<em>${tag}</em>`:''}<span>${mailFacts(m)}</span></summary><div class="letter"></div></details>`
async function openLetter(details,tab=''){
  const mid=Number(details.dataset.letter),host=details.querySelector('.letter'),m=messages.find(m=>m.id===mid)
  if(host.dataset.shown)return
  host.dataset.shown='1'
  try{
    if(!letters.has(mid)){
      host.textContent='불러오는 중입니다.'
      letters.set(mid,await mailRequest('./messages/staff/'+mid,{}))
    }
    host.innerHTML=`${letterHtml({...letters.get(mid),company:m.company,type:m.type},'./messages/staff')}
      <a href="#${m.sent?'sent':'mail'}/${mid}" ${tab}>메일에서 보기 ↗</a>`
  }catch(error){
    delete host.dataset.shown
    host.innerHTML=`<p role="alert">${error.status?safe(error.message):'메일을 불러오지 못했습니다. 서버 연결을 확인해 주세요.'}</p><button type="button" class="quiet">다시 시도</button>`
    host.querySelector('button').onclick=()=>openLetter(details,tab)
  }
}
// 견적요청 상세가 다시 그려져도 펼친 메일과 읽던 위치를 그대로 둔다. 다른 견적요청에서는 접힌 채로 시작한다.
let reading={}
function keepLetter(details,qid){
  if(reading.qid!==qid)reading={qid}
  const now=reading,letter=details.querySelector('.letter')
  details.ontoggle=()=>{
    if(!details.isConnected)return
    if(!details.open)return delete now.top
    now.top??=0
    openLetter(details)
  }
  letter.onscroll=()=>{if(now.top!==undefined&&letter.isConnected)now.top=letter.scrollTop}
  if(now.top===undefined)return
  details.open=true
  openLetter(details)
  letter.scrollTop=now.top
}

const mailPanel=editable=>`<div id="linkedMails"><header><h3>연결된 메일 <span></span></h3>${editable?'<button type="button" class="quiet">메일 찾기</button>':''}</header>
      <div class="letters"></div><small role="status"></small></div>`

// 수주 화면이 쓰는 제품 표시 adapter. 구현은 products 한 곳에 있다. #69에서 주입으로 바꾼다.
const productFacts=p=>products.facts(p)
const specTable=p=>products.specTable(p)

// e는 견적서나 수주(kind)다. keep이 있으면 서버에 저장하지 않고 그 함수에 넘긴다. previous는 다시 그리기 전의 같은 칸이다.
function bindMails(e,editable,kind='estimate',{keep,previous}={}){
  const name={estimate:'견적서',order:'수주'}[kind]
  const panel=app.querySelector('#linkedMails'),list=panel.querySelector('.letters'),status=panel.querySelector('[role=status]')
  const linked=()=>[...list.children].map(el=>Number(el.dataset.mail))
  const count=()=>{panel.querySelector('h3 span').textContent=list.children.length}
  function add(mid,note='',version=''){
    const m=messages.find(m=>m.id===mid)
    if(!m)return
    list.insertAdjacentHTML('beforeend',`<div data-mail="${mid}" data-version="${version}">${letterEntry(m)}
      ${editable?`<div class="mailNote"><input maxlength="300" placeholder="메모" aria-label="${safe(m.title)} 메모"><button type="button" hidden class="retry">다시 저장</button><button type="button" class="remove">빼기</button></div>`:
        note?`<small>메모　${safe(note)}</small>`:''}</div>`)
    const entry=list.lastElementChild,input=entry.querySelector('.mailNote input')
    entry.querySelector('details').ontoggle=event=>{if(event.target.open)openLetter(event.target,'target="_blank"')}
    if(input){
      const remove=entry.querySelector('.remove'),retry=entry.querySelector('.retry')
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
      const result=await fetch(`./${kind}-mails`,{method:'POST',body:JSON.stringify({[kind]:e.id,...data})})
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
    const current=refreshed&&{estimate:estimates.all(),order:orders}[kind].find(o=>o.id===e.id)
    if(current){
      const link=current.mails.find(l=>l.mid===data.mail)
      const entry=list.querySelector(`[data-mail="${data.mail}"]`)
      if(entry&&(!link||link.version!==data.version)){
        const draft=entry.querySelector('.mailNote')
        if(data.action==='update'&&draft)setAside(draft,link)
        entry.remove()
        count()
      }
      if(link&&!entry?.isConnected)add(link.mid,link.note,link.version)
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
  for(const {mid,note,version} of e.mails)add(mid,note,version)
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
  panel.querySelector('header button').onclick=()=>{
    const form=openFinder('메일 찾기','보낸 사람, 고객사, 제목, 본문',words=>{
      // 목록을 다시 그려도 고른 메일은 그대로 둔다.
      const chosen=Number(finder.querySelector('[name=mail]:checked')?.value)
      const known=linked(),left=messages.filter(m=>!known.includes(m.id)&&hasWords(words,mailTexts(m)))
      return left.slice(0,foundLimit).map(m=>`<label class="hit"><input type="radio" name="mail" value="${m.id}" required ${m.id===chosen?'checked':''}><div>${mailFacts(m)}</div></label>`).join('')+moreFound(left.length)
        ||`<small>${words.trim()?`${safe(having(words.trim()))}메일이 없습니다.`:'더 연결할 메일이 없습니다.'}</small>`
    },`<label>메모<input name="note" maxlength="300" placeholder="견적서에는 찍히지 않습니다."></label>
      <div class="productActions"><button type="button">닫기</button><button>연결</button></div>`)
    const words=form.elements.words
    readBodies(messages,'./messages/staff').then(read=>{if(read&&form.isConnected&&words.value.trim())words.oninput()},()=>words.parentElement.insertAdjacentHTML('afterend',noBodies))
    form.onsubmit=async event=>{
      event.preventDefault()
      const mail=Number(form.elements.mail?.value),note=form.elements.note.value.trim(),button=form.querySelector('.productActions button:last-child')
      if(!mail)return
      button.disabled=true
      const version=await save({action:'link',mail,note},'메일을 연결했습니다.')
      if(version){
        add(mail,note,version)
        // 그사이 창을 닫고 다른 찾기를 열었으면 그 창은 둔다.
        if(form.isConnected)finder.close()
      }
      button.disabled=false
    }
  }
}
