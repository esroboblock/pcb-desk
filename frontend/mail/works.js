// 받은 메일 상세의 관련 업무. 이어진 견적과 수주, 같은 업무의 다른 메일을 보이고, 새로 접수하거나 기존 업무에 잇는다.
import {quoteRequest,reason} from '../common/api.js'
import {foundLimit,moreFound,openFinder} from '../common/finder.js'
import {can,dated,focusText,safe,shortTime} from '../common/page.js'
import {having,hasWords} from '../common/search.js'
import {address} from './thread.js'
import {redrawList} from './view.js'

// 같은 업무의 다른 메일은 최근 것부터 이만큼 보이고 나머지는 펼친다.
const matesShown=5

export function createMailWorks({finder,customers,quoteRequests,estimates,orders,getRows,getMessages,stateBadge,openDialog,reread,tell,setUnsaved}){
const mailOf=id=>getRows().find(r=>r.id===id)
// 이을 수 있는 업무의 종류. 견적은 접수와 분석을 맡은 사람도 잇는다. 서버와 같은 규칙이다.
const allowed={quote:can('quotes')||can('estimates'),order:can('orders')}

// 견적과 수주를 같은 모양으로 읽는다. 견적서를 만들기 전의 견적은 접수한 메일의 목록에만 있고, 그 원본 메일은 연결 표에 없다.
function quotes(){
  const found=new Map()
  const add=(id,mid,row,more)=>{
    const links=estimates.mailsOf(id)
    found.set(id,{kind:'quote',id,name:'견적',href:'#quote/'+id,number:row.number||("초안 #"+id),old:row.legacy_number,customer_id:row.customer_id,customer:row.customer,
      state:stateBadge(row),canceled:row.status==='취소',mails:!mid||links.some(l=>l.mid===mid)?links:[{mid,note:'',original:true},...links],...more})
  }
  for(const r of getRows())if(r.qid)add(r.qid,r.id,r,{created:r.created,models:[]})
  for(const e of estimates.all())add(e.id,e.mid,e,{created:e.request?.created||e.created,models:estimates.modelsOf(e)})
  return [...found.values()]
}
const received=()=>orders.all().map(o=>({kind:'order',id:o.id,name:'수주',href:'#orders/'+o.id,number:orders.number(o),customer_id:o.customer_id,customer:o.customer,
  state:orders.counts(o.models),mails:o.mails,created:o.created,models:o.models.map(m=>m.spec.name)}))
const keyOf=w=>w.kind+'/'+w.id
const joined=(w,id)=>w.mails.some(l=>l.mid===id)

// 업무 하나. 이 메일의 메모와 같은 업무의 다른 메일을 함께 보인다. 대화와 달리 답장으로 이어졌는지는 보지 않는다.
function workHtml(w,id,whole){
  const own=w.mails.find(l=>l.mid===id),messages=getMessages(),timeOf=m=>dated(m.time)?m.time:''
  const mates=w.mails.filter(l=>l.mid!==id).map(l=>({...l,m:messages.find(m=>m.id===l.mid)})).filter(l=>l.m)
    .sort((a,b)=>timeOf(b.m).localeCompare(timeOf(a.m))||b.mid-a.mid)
  const left=whole?0:Math.max(0,mates.length-matesShown)
  return `<footer data-work="${keyOf(w)}"><div class="workLine"><b>${w.name}</b><a href="${w.href}">${safe(w.number)} ↗</a><span class="who">${safe(w.customer)}</span>${w.state}${own.original?'<small>최초 접수 메일</small>':''}</div>
    ${own.note?`<small>메모　${safe(own.note)}</small>`:''}
    ${mates.length?`<div class="mates"><b>같은 ${w.name}에 연결된 다른 메일 ${mates.length}</b>${mates.slice(0,mates.length-left).map(({m,note,original})=>`<div class="mate"><span title="${safe(m.sent?m.recipients.join(', '):m.sender_address||'')}">${m.sent?'보낸 메일':safe(m.sender||m.sender_address||m.company||'')}</span>
      <a href="${safe(address(m))}" data-mate="${m.id}">${safe(m.title)} ↗</a><time title="${safe(m.time||'')}">${safe(shortTime(m.time))}</time>${original||note?`<small>${[original&&'최초 접수 메일',note&&'메모　'+safe(note)].filter(Boolean).join(' · ')}</small>`:''}</div>`).join('')}
      ${left?`<button type="button" class="quiet" data-more="${keyOf(w)}">외 ${left}통 보기</button>`:''}</div>`:''}</footer>`
}

// 새로 접수하는 칸. given은 다시 그리기 전에 골라 있던 고객사이고, 고르게 한 적이 없으면 없다. leaving은 고른 값을 가지고 발주 화면으로 갈 때, sending은 접수를 보내고 답을 기다릴 때 알린다.
// 돌려주는 refresh는 고른 값을 둔 채 고객사와 담당자의 목록, 할 수 있는 접수와 까닭을 새 자료로 맞춘다.
function drawEntry(panel,m,{given,leaving,sending}){
  // 저장된 담당자의 메일이면 고객사를 골라 둔다. 올리는 것은 사람이 한다.
  // 다시 그릴 때는 그사이 연락처가 생겼어도 고객사를 새로 고르지 않는다.
  const id=m.id,known=m.qid?{}:customers.suggest(m),listOf=chosen=>`<option value="">거래 고객사 선택</option>${customers.options(chosen)}`
  const barred=(on,name)=>on?'':`disabled title="${name} 변경할 권한이 없습니다."`
  panel.innerHTML=`<footer><small class="entryNote"></small><div class="entryOwner"><div class="contactNote"><small hidden></small><div class="contactSave" hidden></div></div>
    <select id="customer" required aria-label="거래 고객사">${listOf(given===undefined?known.id:Number(given))}
    </select>${can('quotes')||can('orders')?customers.addButton():''}<div class="contactPick" hidden></div></div>
    <button id="register" ${barred(can('quotes'),'견적요청을')}>＋ 견적요청 등록</button><button id="receive" ${barred(can('orders'),'수주를')}>＋ 발주 모델 추가</button></footer>`
  const [why,owner,select,enroll,receive]=['.entryNote','.entryOwner','#customer','#register','#receive'].map(name=>panel.querySelector(name))
  select.disabled=!can('quotes')&&!can('orders')
  const note=panel.querySelector('.contactNote small')
  const contact=customers.contactChoice(panel.querySelector('.contactSave'),m)
  const chosenOwner=()=>select.disabled?undefined:Number(select.value)||undefined
  const drawContact=()=>contact.show(chosenOwner(),!!person.value())
  const person=customers.contactPicker(panel.querySelector('.contactPick'),{mail:m,changed:drawContact})
  note.textContent=known.note
  select.onchange=()=>{
    // 골라 둔 까닭이나 후보는 고객사를 바꾸면 맞지 않는다.
    note.hidden=!known.note||(Number(select.value)||undefined)!==known.id
    person.show(chosenOwner())
    drawContact()
  }
  select.onchange()
  customers.bindAdd(panel,()=>'',added=>{
    select.innerHTML=listOf(added)
    select.onchange()
    select.focus()
  })
  enroll.onclick=()=>{
    if(select.reportValidity())sending(quoteRequests.register(id,Number(select.value),contact.value(),person.value()))
  }
  receive.onclick=()=>{
    const picked=contact.picked(),chosen=person.picked()
    leaving()
    location.hash=`orders/new?mail=${id}`+(select.value?'&customer='+select.value:'')+(picked===null?'':'&contact='+Number(picked))+(chosen===null?'':'&person='+chosen)
  }
  // 서버와 같은 규칙이다. 견적요청은 접수한 적도 이은 발주도 없는 메일로만, 발주는 이은 발주가 없는 메일로만 접수한다.
  // offered는 고객사를 고르게 한 적이 있는지다. 견적요청으로 접수한 메일을 새로 열면 고르게 하지 않는다.
  let offered=false,said,listed=listOf()
  // 고른 것을 두고 목록만 새로 채운다. 그사이 지운 고객사와 담당자는 비운다.
  function refreshLists(){
    if(listOf()!==listed){
      listed=listOf()
      select.innerHTML=listOf(Number(select.value))
    }
    select.onchange()
    person.refresh()
    drawContact()
  }
  function refresh(m){
    const made=orders.all().filter(o=>joined(o,m.id)),focused=panel.contains(document.activeElement)
    refreshLists()
    enroll.hidden=!!m.qid||made.length>0
    receive.hidden=made.length>0
    if(!enroll.hidden)offered=true
    owner.hidden=enroll.hidden&&(receive.hidden||receive.disabled||!offered)
    const links=made.map(o=>`<a href="#orders/${o.id}">${safe(orders.number(o))} ↗</a>`).join('　')
    const text=m.qid?`이미 견적요청으로 접수한 메일이라 다시 등록할 수 없습니다. ${made.length?`이 메일을 이은 발주가 있습니다. 발주 모델은 그 발주에 추가해 주세요.　${links}`:'발주 메일이면 발주 모델을 추가할 수 있습니다.'}`:
      made.length?`수주에 이은 메일이라 견적요청으로 새로 등록할 수 없습니다. 견적서와 발주 모델은 그 발주에서 추가해 주세요.　${links}　이미 있는 견적에는 [기존 업무 연결]로 이어 주세요.`:''
    // 글이 그대로면 다시 쓰지 않아 링크에 있던 초점이 남는다.
    if(text!==said)why.innerHTML=said=text
    why.hidden=!text
    // 누른 단추나 고르던 칸이 사라지면 까닭으로 초점을 옮긴다. 숨긴 칸에서는 초점이 바로 빠지지 않을 수도 있어 둘 다 본다.
    if(!focused||panel.contains(document.activeElement)&&!document.activeElement.closest('[hidden]'))return
    if(why.hidden)select.focus()
    else focusText(why)
  }
  refresh(m)
  return refresh
}

// 이을 업무를 찾는 창. 고른 업무와 메모는 자료를 새로 읽거나 잇지 못해도 남는다.
let linking
function openLink(id){
  let kind='',chosen='',sending=false,listed
  // 보낸 고객사의 업무를 먼저, 그다음 최근 것부터 보인다.
  function works(){
    if(listed)return listed
    const m=mailOf(id),items=Map.groupBy(quoteRequests.items(),i=>i.quote_id)
    return listed=[...allowed.quote?quotes():[],...allowed.order?received():[]].map(w=>({...w,key:keyOf(w),from:!!m&&customers.sentBy(w.customer_id,m),
      models:[...new Set(w.models.length||w.kind==='order'?w.models:(items.get(w.id)||[]).map(i=>i.name))],
      why:joined(w,id)?'이미 연결됨':w.canceled?'취소한 견적에는 연결할 수 없습니다':''}))
      .sort((a,b)=>b.from-a.from||b.created.localeCompare(a.created)||b.id-a.id)
  }
  const ready=()=>works().some(w=>w.key===chosen&&!w.why)
  const drawButton=()=>{finder.querySelector('.productActions button:last-child').disabled=sending||!ready()}
  function draw(words){
    const hits=works().filter(w=>(!kind||w.kind===kind)&&hasWords(words,[w.number,w.old,w.customer,customers.get(w.customer_id)?.name,...w.models])),shown=hits.slice(0,foundLimit)
    // 보이지 않는 업무를 고른 채로 잇지 않는다.
    if(!shown.some(w=>w.key===chosen))chosen=''
    drawButton()
    return shown.map(w=>`<label class="hit"><input type="radio" name="work" value="${w.key}" ${w.key===chosen?'checked':''} ${w.why?'disabled':''}>
      <div><b>${w.name} ${safe(w.number)} · ${safe(w.customer)}</b><small>${safe(w.models.slice(0,3).join(', '))}${w.models.length>3?` 외 ${w.models.length-3}`:''}</small>
      ${w.why||w.from?`<small>${[w.why&&`<b>${w.why}</b>`,w.from&&'보낸 고객사'].filter(Boolean).join(' · ')}</small>`:''}</div><span class="workState">${w.state}<small>${w.created.slice(0,10)}</small></span></label>`).join('')+moreFound(hits.length)
      ||`<small>${words.trim()?`${safe(having(words.trim()))}업무가 없습니다.`:'이을 수 있는 업무가 없습니다.'}</small>`
  }
  const form=openFinder('기존 업무 연결','번호, 고객사, 제품',draw,`<label>메모<input name="note" maxlength="300" placeholder="견적서에는 찍히지 않습니다."></label>
    <small role="alert"></small><div class="productActions"><button type="button">닫기</button><button disabled>연결</button></div>`)
  const {words,note}=form.elements,found=form.querySelector('.found'),problem=form.querySelector('[role=alert]')
  // 다른 탭의 알림으로 같은 메일을 다시 그려도 창을 닫지 않는다.
  finder.stay=location.hash
  linking={form,refresh(){listed=undefined;finder.redraw()}}
  if(allowed.quote&&allowed.order){
    words.parentElement.insertAdjacentHTML('afterend',`<div class="kinds" role="group" aria-label="업무 종류">${[['','전체'],['quote','견적'],['order','수주']]
      .map(([value,name])=>`<button type="button" class="quiet" value="${value}" aria-pressed="${!value}">${name}</button>`).join('')}</div>`)
    const kinds=form.querySelector('.kinds')
    kinds.onclick=event=>{
      if(!event.target.matches('button'))return
      kind=event.target.value
      for(const button of kinds.children)button.setAttribute('aria-pressed',button.value===kind)
      words.oninput()
    }
  }
  found.onchange=event=>{
    chosen=event.target.value
    drawButton()
  }
  form.onsubmit=async event=>{
    event.preventDefault()
    if(sending||!ready())return
    const [to,rid]=chosen.split('/'),name=to==='quote'?'estimate':'order'
    const lock=on=>{
      sending=found.inert=note.readOnly=words.readOnly=on
      for(const button of form.querySelectorAll('.kinds button'))button.disabled=on
    }
    lock(true)
    drawButton()
    problem.textContent=''
    let error=''
    try{
      const result=await quoteRequest(`./${name}-mails`,{method:'POST',body:JSON.stringify({[name]:Number(rid),action:'link',mail:id,note:note.value.trim()})})
      if(!result.ok)error=await reason(result,'연결하지 못했습니다. 새로고침해 확인해 주세요.')
    }catch{error="연결했는지 확인하지 못했습니다. 이 업무가 '이미 연결됨'으로 보이는지 확인해 주세요."}
    // 그사이 창을 닫고 다른 찾기를 열었으면 그 창은 둔다.
    if(!error&&form.isConnected)finder.close()
    // 잇지 못했어도 다른 사람이 먼저 바꾼 것일 수 있어 새로 읽는다. 목록은 지금 조건으로 다시 찾고 연 상세는 그대로 둔다.
    const unread=await reread().then(()=>redrawList()).then(()=>'',failed=>failed.saved||failed.message)
    lock(false)
    if(!error)return unread&&alert(unread)
    if(form.isConnected){
      drawButton()
      if(finder.open&&!form.contains(document.activeElement))words.focus()
    }
    tell(problem,error)
  }
}

// 지금 그린 상세를 새 자료로 다시 그린다. 이어진 업무와 할 수 있는 접수는 늘 새로, 고객사를 고르는 칸은 고르거나 적은 것과 초점, 열린 창이 없을 때만 새로 그린다.
let redrawDetail=()=>{}
function show(panel,id){
  const m=mailOf(id),title=panel.querySelector('.mailTitle')
  if(m.type)title.insertAdjacentHTML('afterend',`<small>구분　${m.type}</small>`)
  if(m.company)title.insertAdjacentHTML('afterend',customers.link(m.sender_company_id,m.company))
  panel.insertAdjacentHTML('beforeend',`<div class="workHead"><h3>관련 업무</h3><button type="button" class="quiet entryToggle" aria-controls="mailEntry">견적·수주 접수</button>
    <button type="button" class="quiet linkWork" ${allowed.quote||allowed.order?'':'disabled title="견적이나 수주를 변경할 권한이 없습니다."'}>기존 업무 연결</button></div>
    <div class="mailEntry" id="mailEntry"></div><div class="linkedWork"></div>`)
  const linked=panel.querySelector('.linkedWork'),entry=panel.querySelector('.mailEntry'),toggle=panel.querySelector('.entryToggle')
  const written=()=>JSON.stringify([...entry.querySelectorAll('select,input')].map(el=>[el.value,el.checked]))
  // first는 처음 값, waiting은 접수의 답을 기다리는 중인지, refused는 접수가 거절됐는지, whole은 다른 메일을 모두 펼친 업무다.
  // offered는 고객사를 고르게 한 적이 있는지다. 그 뒤에는 비어 있어도 저절로 고르지 않는다.
  let first,waiting=false,refused=false,registered,refresh,offered=false
  const whole=new Set()
  const drawLinked=()=>{
    const works=[...quotes(),...received()].filter(w=>joined(w,id))
    linked.innerHTML=works.map(w=>workHtml(w,id,whole.has(keyOf(w)))).join('')||'<footer><small>아직 없습니다.</small></footer>'
    return works.length>0
  }
  function expand(on){
    entry.hidden=!on
    toggle.setAttribute('aria-expanded',on)
  }
  function draw(m,fresh){
    const now=drawLinked()
    if(!fresh){
      // 목록을 새로 채우며 바뀐 것은 사람이 적은 것이 아니다.
      const same=written()===first
      refresh(m)
      if(same)first=written()
      return
    }
    const old=entry.querySelector('.entryOwner')
    if(old&&!old.hidden)offered=true
    refresh=drawEntry(entry,m,{given:offered?old.querySelector('#customer').value:undefined,leaving:()=>setUnsaved(()=>false),async sending(done){
      waiting=true
      const clashed=await done
      waiting=false
      if(!clashed||!panel.isConnected)return
      // 먼저 접수하거나 이은 업무를 보인다. 고른 값은 둔다. 읽지 못해도 까닭은 이미 알렸다.
      refused=true
      await reread().then(()=>redrawList()).catch(()=>{})
    }})
    first=written()
    // 이어진 업무가 없으면 펼쳐 두고 있으면 접는다. 그 뒤에 사람이 펼치거나 접은 것은 지킨다.
    if(now!==registered)expand(!now)
    registered=now
  }
  toggle.onclick=()=>expand(entry.hidden)
  panel.querySelector('.linkWork').onclick=()=>openLink(id)
  linked.onclick=event=>{
    const more=event.target.closest('[data-more]'),mate=event.target.closest('[data-mate]')
    // 주소의 조건은 상세를 다시 그리지 않고 바뀐다. 누를 때의 조건으로 맞춘다.
    if(mate)mate.href=address(getMessages().find(m=>m.id===Number(mate.dataset.mate)))
    if(!more)return
    whole.add(more.dataset.more)
    drawLinked()
    linked.querySelectorAll(`[data-work="${more.dataset.more}"] [data-mate]`)[matesShown].focus()
  }
  redrawDetail=()=>{
    const m=mailOf(id)
    if(panel.isConnected&&m)draw(m,written()===first&&!refused&&!entry.contains(document.activeElement)&&!openDialog())
  }
  draw(m,true)
  // 메일이 저절로 골라 둔 고객사와 담당자는 적은 것이 아니다. 접수할 수 없게 되어 숨긴 값도 묻지 않는다.
  setUnsaved(()=>panel.isConnected&&(waiting?'saving':written()!==first&&!entry.querySelector('.entryOwner').hidden))
}
function redraw(){
  redrawDetail()
  if(finder.open&&linking?.form.isConnected)linking.refresh()
}
return {show,redraw}
}
