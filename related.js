// 견적서와 수주 아래에 보여 주는 연결된 메일, 견적서의 견적 제품, 메일 찾기와 제품 찾아 넣기.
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
const relatedPanel=editable=>`<div id="related">${mailPanel(editable)}
    <div id="sheetProducts"><header><h3>견적 제품 <span></span></h3>${editable?'<div><button type="button" class="quiet findRow">제품 찾기</button><button type="button" class="quiet findOrder">수주 모델 불러오기</button></div>':''}</header>
      <div class="chips"></div></div></div><div id="specBubble" class="specs" popover></div>`

// lines는 지금 표의 줄, show는 그 줄로 가기, insert는 빈 줄에 넣고 줄 위치를 돌려주는 함수다.
function bindRelated(e,{editable=false,lines,show,insert}){
  bindMails(e,editable)
  const panel=app.querySelector('#sheetProducts')
  if(editable){
    panel.querySelector('.findRow').onclick=()=>findProduct(e,insert,show)
    panel.querySelector('.findOrder').onclick=()=>findOrdered(e,lines,insert,show)
  }
  panel.onclick=event=>{
    const chip=event.target.closest('[data-lines]')
    if(chip)openBubble(chip,chip.dataset.lines.split(',').map(Number),lines(),show)
  }
  function draw(){
    const rows=lines(),groups=[]
    rows.forEach((row,r)=>{
      if(row.combo&&rows[r-1]?.combo===row.combo)groups.at(-1).push(r)
      else if(row.combo||!row.fee&&cellOf(row,'model').trim())groups.push([r])
    })
    panel.querySelector('h3 span').textContent=groups.length
    panel.querySelector('.chips').innerHTML=groups.map(group=>`<button type="button" data-lines="${group}">
      <small>${group.length>1?`${group[0]+1}~${group.at(-1)+1}`:group[0]+1}</small>${rows[group[0]].combo?group.length+'종조합':safe(cellOf(rows[group[0]],'model'))}</button>`).join('')
      ||'<small>표에 적은 제품이 없습니다.</small>'
  }
  draw()
  return draw
}

const kitSizeText=i=>i.kit_width?`${i.kit_width} × ${i.kit_height} mm`:'미입력'
const bothSides=(top,bottom)=>top&&bottom&&top!==bottom?`${top}/${bottom}`:top||bottom
// 발주 모델의 사양에는 ARRAY와 KIT 크기도 있다.
function specTable(p){
  const unit=(value,text)=>value===null?null:value+text
  const table=facts=>`<dl>${facts.map(([name,value])=>`<div><dt>${name}</dt><dd>${safe(value||'—')}</dd></div>`).join('')}</dl>`
  return `<h4>기본 사양</h4>${table([['재질',p.material],['층수',unit(p.layers,'층')],['두께',unit(p.thickness,' mm')],
      ['내층 동박',unit(p.cu_inner,'oz')],['외층 동박',unit(p.cu_outer,'oz')],['PSR',bothSides(p.psr_top,p.psr_bottom)],
      ['SILK',bothSides(p.silk_top,p.silk_bottom)],['표면처리',p.finish],['PCS 크기',sizeText(p)],
      ...('array_none' in p?[['ARRAY',arrayText(p)],['KIT 크기',kitSizeText(p)]]:[])])}
    <h4>세부 사양</h4>${table([['드릴 타수',p.drill_holes?.toLocaleString('ko-KR')],['최소드릴',unit(p.min_drill,' mm')],['최소회로',p.min_line],
      ['최소간격',p.min_gap],['Vcut',unit(p.vcut,' line up')],['비아공법',p.via],['SILK 방식',p.silk_method]])}
    ${p.note?`<h4>특이사항</h4><p>${safe(p.note)}</p>`:''}`
}
function openBubble(chip,group,rows,show){
  specBubble.innerHTML=group.map(r=>{
    const p=getProduct(rows[r].product)
    return `<section><header><b>${safe(cellOf(rows[r],'model')||'모델명 없음')}</b><button type="button" class="quiet" data-line="${r}">${r+1}번 줄로</button></header>
      ${p?`<small>${safe(p.code)} · 제품에 저장된 값</small>${specTable(p)}`:'<small>등록된 제품과 연결되지 않은 줄이라 저장된 사양이 없습니다.</small>'}</section>`
  }).join('')
  specBubble.onclick=event=>{
    const line=event.target.dataset.line
    if(line===undefined)return
    specBubble.hidePopover()
    show(Number(line))
  }
  specBubble.style.maxHeight=''
  specBubble.showPopover()
  // 위아래 가운데 넓은 쪽에 화면을 벗어나지 않는 높이로 놓는다.
  const spot=chip.getBoundingClientRect(),{width}=specBubble.getBoundingClientRect()
  const above=spot.top-16,below=innerHeight-spot.bottom-16
  specBubble.style.maxHeight=Math.max(above,below)+'px'
  const height=specBubble.offsetHeight
  specBubble.style.left=Math.max(8,Math.min(spot.left,document.documentElement.clientWidth-width-8))+scrollX+'px'
  specBubble.style.top=(above>below?spot.top-height-8:spot.bottom+8)+scrollY+'px'
}

const productFacts=p=>safe([p.code,p.material,p.layers&&p.layers+'층',p.thickness&&p.thickness+' mm',p.width&&sizeText(p)].filter(Boolean).join(' · '))
const productHint='제품명, 제품 코드, 사양 (예: 4층 1.6 100x80)'
function findProduct(e,insert,show){
  const form=openFinder('제품 찾기',productHint,words=>{
    const list=products.filter(p=>p.customer_id===e.customer_id&&matchesProduct(words,p))
    return list.slice(0,foundLimit).map(p=>`<div class="hit"><div><b>${safe(p.name)}</b>
        <small>${productFacts(p)}</small></div>
        <button type="button" data-product="${p.id}">넣기</button></div>`).join('')+moreFound(list.length)
      ||`<small>${words.trim()?`${safe(having(words.trim()))}제품이 이 고객사에 없습니다.`:'이 고객사에 등록된 제품이 없습니다.'}</small>`
  },'<div role="status"></div><div class="productActions"><small>빈 줄에 사양과 지난 요청의 ARRAY, KIT 크기를 넣습니다. 수량과 단가는 표에서 적습니다.</small><button type="button">닫기</button></div>')
  bindRows(form,e,'product','',insert,row=>show(row,'pcs'))
}
// 같은 고객사의 취소하지 않은 수주 모델을 찾아 사양과 수량을 빈 줄에 넣는다.
function findOrdered(e,lines,insert,show){
  const models=orders.filter(o=>o.customer_id===e.customer_id).flatMap(o=>o.models).filter(m=>m.status!=='취소')
  const form=openFinder('수주 모델 불러오기','모델명, 발주 번호, 사양, 메모',words=>{
    const used=new Set(lines().map(row=>row.order_model))
    const list=models.filter(m=>hasWords(words,modelTexts(m)))
    return list.slice(0,foundLimit).map(m=>{
      const made=estimatesOf(m,e.id)
      return `<div class="hit"><div><b>${safe(m.spec.name)}</b><small>${productFacts(m.spec)}</small>
        <small>${[orderNo(m.order),m.created.slice(0,10),m.type,m.status,'수량 '+quantityText(m.quantity)].join(' · ')}</small>
        ${made.length?`<small>이어진 견적서　${safe(made.map(estimateNo).join(', '))}</small>`:''}</div>
        ${used.has(m.id)?'<em>이미 들어 있음</em>':`<button type="button" data-order-model="${m.id}">넣기</button>`}</div>`
    }).join('')+moreFound(list.length)||`<small>${words.trim()?`${safe(having(words.trim()))}모델이 이 고객사의 수주에 없습니다.`:'이 고객사에 불러올 수주 모델이 없습니다.'}</small>`
  },'<div role="status"></div><div class="productActions"><small>빈 줄에 사양과 수량을 넣습니다. 단가는 표에서 적습니다.</small><button type="button">닫기</button></div>')
  bindRows(form,e,'orderModel','orders/',insert,row=>show(row,'price'),()=>{
    finder.redraw()
    form.elements.words.focus()
  },id=>!lines().some(row=>row.order_model===id)&&confirmQuoted([findModel(id)],e.id))
}
// 찾은 제품이나 모델(key)을 서버에서 견적서의 줄로 받아 넣는다. 닫으면 마지막에 넣은 줄로 간다.
function bindRows(form,e,key,path,insert,show,added=()=>{},allow=()=>true){
  const pending=new Set()
  let last
  const status=form.querySelector('[role=status]')
  form.querySelector('.found').onclick=async event=>{
    const button=event.target.closest('button'),id=button?.dataset[key]
    if(!id||pending.has(id)||!allow(Number(id)))return
    pending.add(id)
    button.disabled=true
    try{
      const result=await fetch(`./estimate-rows/${e.id}/${path}${id}`)
      if(!result.ok){
        status.textContent=await reason(result,'넣지 못했습니다. 새로고침해 확인해 주세요.')
        return
      }
      const row=await result.json()
      if(!form.isConnected)return
      const line=insert(row)
      status.textContent=line===false?`견적서는 ${sheetLimit.rows}줄까지 쓸 수 있습니다.`:`‘${cellOf(row,'model')}’ 사양을 ${line+1}번 줄에 넣었습니다.`
      if(line!==false){
        last=line
        added()
      }
    }catch{status.textContent='서버 연결을 확인해 주세요.'}
    finally{pending.delete(id);button.disabled=false}
  }
  finder.onclose=()=>{if(last!==undefined)show(last)}
}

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
    const current=refreshed&&{estimate:estimates,order:orders}[kind].find(o=>o.id===e.id)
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
        finder.close()
      }
      button.disabled=false
    }
  }
}
