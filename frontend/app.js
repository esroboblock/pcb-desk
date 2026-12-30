// 직원 화면의 조립. 자료를 읽어 각 업무에 나누어 주고, 주소에 맞는 화면을 그리고, 업무끼리 쓰는 함수를 넘긴다.
import {reason,requestJSON} from './common/api.js'
import {createCancelDialog} from './common/cancel.js'
import {foundLimit,moreFound,openFinder} from './common/finder.js'
import {createMemo} from './common/memo.js'
import {route,setShown,shownHash,startNavigation} from './common/navigation.js'
import {can,safe} from './common/page.js'
import {having,hasWords,josa,matchesSpec,nameKey,plainText,searched,searchList} from './common/search.js'
import {connect,fillOwners,reportUnsaved,showMailbox} from './mail/view.js'
import {createLinkedMails} from './mail/linked.js'
import {createMailList,registered} from './mail/list.js'
import {createMailTags} from './mail/tags.js'
import {createMailContacts} from './mail/contacts.js'
import {createCustomersView} from './customers/view.js'
import {createProductsView} from './products/view.js'
import {createKitsView} from './kits/view.js'
import {createQuoteRequestsView} from './quote_requests/view.js'
import {createEstimatesView} from './estimates/view.js'
import {createOrdersView,setKeys} from './orders/view.js'
import {createRecords,listNames} from './records.js'
import {createProcessesView} from './processes/view.js'
import {createSpecificationsView} from './specifications/view.js'

const byId=id=>document.getElementById(id)
const [app,stateMenu,finder,productDialog,memoDialog,cancelDialog,customerDialog,tagDialog,conditionPanel,savedDialog,deleteDialog]=
  ['app','stateMenu','finder','productDialog','memoDialog','cancelDialog','customerDialog','tagDialog','conditionPanel','savedDialog','deleteDialog'].map(byId)
const [mailNav,quotesNav,estimateNav,orderNav,specNav,processNav,customerNav,catalogNav,count,waiting]=
  ['mail','quotes','estimateNav','orderNav','specNav','processNav','customerNav','catalogNav','count','waiting'].map(byId)
if(location.pathname!=='/'){
  document.querySelector('nav strong').insertAdjacentHTML('beforeend',' <em>신규 버전</em>')
  document.title='QuoteDesk · 신규 버전'
}
const appTitle=document.title
// 저장하지 않은 입력이 있는 화면이 unsaved를 바꿔 둔다. 남은 것이 보내고 답을 기다리는 값뿐이면 'saving'을 돌려준다.
let unsaved=()=>false
let rows=[]
const number=r=>r.number
let oldEstimates=new Map()
const stateBadge=r=>`<em class="${{'분석 중':'drafting','견적 대기':'waiting','작성 중':'working','발행 완료':'done','발송 완료':'sent',작성중:'working',투입:'working',진행:'working',분석:'drafting',완료:'done',발신:'sent',취소:'canceled',회수:'canceled'}[r.status]||''}">${r.status}</em>`
app.addEventListener('click',event=>{
  const why=event.target.closest('[data-why]')
  if(why){
    const [kind,...ids]=why.dataset.why.split('/')
    return {quote:quoteRequests,estimate:estimates,model:orders,spec:specs}[kind].showReason(...ids.map(Number))
  }
  const button=event.target.closest('[data-state],[data-estimate],[data-model],[data-spec]')
  if(!button)return
  let items
  if(button.dataset.estimate){
    items=estimates.menu(Number(button.dataset.estimate))
  }else if(button.dataset.model){
    items=orders.menu(button.dataset.model)
  }else if(button.dataset.spec){
    items=specs.menu(Number(button.dataset.spec))
  }else{
    items=quoteRequests.menu(Number(button.dataset.state))
  }
  stateMenu.replaceChildren(...items.map(([label,run])=>{
    const action=Object.assign(document.createElement('button'),{type:'button',role:'menuitem',textContent:label})
    action.onclick=()=>{
      stateMenu.hidePopover()
      run()
    }
    return action
  }))
  stateMenu.showPopover()
  const box=button.getBoundingClientRect()
  stateMenu.style.left=Math.max(8,Math.min(box.left,innerWidth-stateMenu.offsetWidth-8))+'px'
  stateMenu.style.top=Math.min(box.bottom+4,innerHeight-stateMenu.offsetHeight-8)+'px'
  stateMenu.firstChild.focus()
})
addEventListener('scroll',()=>stateMenu.hidePopover(),true)
// 닫은 횟수를 세어 같은 창을 닫고 다시 연 것을 구분한다. 첨부를 보는 창은 화면을 다시 그려도 그대로라 보지 않는다.
addEventListener('close',event=>{event.target.closings=(event.target.closings||0)+1},true)
const openDialog=()=>document.querySelector('dialog[open]:not(.viewer)')
/* 저장을 보낼 때 불러 두고, 답이 오면 돌려받은 함수로 그 화면을 다시 그린다. 다시 그렸으면 참이다.
   그사이 다른 화면으로 갔거나 돌아와 적고 있으면 자료만 새로 읽는다. 보낸 뒤에 연 창이 있으면 닫은 다음에 그린다.
   here는 보낸 화면에 그대로 있는지 보고, close는 보낼 때 열려 있던 창만 닫는다. */
function redrawHere(){
  const at=location.hash,draw=lastDraw,dialog=openDialog(),closings=dialog?.closings
  // 찾기 칸에 치면 주소만 바뀌고 화면은 그대로이므로 그린 차례로 본다.
  const still=()=>location.hash===shownHash&&draw===lastDraw
  const same=()=>still()||location.hash===shownHash&&location.hash===at&&!unsaved()
  const own=()=>!!dialog?.open&&dialog.closings===closings
  const later=()=>own()?null:openDialog()
  async function show(){
    const opened=later()
    if(opened){
      // 견적요청은 다시 그려도 적던 값이 모두 남는다.
      opened.addEventListener('close',()=>{if(still()&&(!unsaved()||['quote','quotes'].includes(route()[0])))show()},{once:true})
      return false
    }
    const now=++lastDraw
    await render()
    return now===lastDraw&&location.hash===shownHash
  }
  return Object.assign(async()=>{
    // 떠난 뒤에 자료를 읽지 못한 것은 알리지 않는다. 화면을 옮길 때마다 다시 읽는다.
    await reread().catch(error=>{if(same())throw error})
    return same()&&show()
  },{here:()=>still()&&!later(),close(){if(own())dialog.close()}})
}
// 안내 칸이 보이면 거기에 적고, 떠났거나 창을 닫아 보이지 않으면 알림창으로 알린다.
function tell(el,message){
  if(location.hash===shownHash&&el.isConnected&&!el.closest('dialog:not([open])'))el.textContent=message
  else alert(message)
}
// 새로 만든 문서를 알리는 글. 자료를 다시 읽지 못했으면 번호를 모른다.
function madeNote(kind,id){
  const [name,done,list,title]={
    quotes:['견적요청','등록했습니다',rows,number],
    quote:['견적서','만들었습니다',estimates.all(),estimates.number],
    estimates:['견적서','만들었습니다',estimates.all(),estimates.number],
    orders:['발주','올렸습니다',orders.all(),orders.number],
    products:['제품','등록했습니다',products.all(),p=>p.code+' · '+p.name],
    kits:['키트','만들었습니다',kits.all(),k=>kits.no(k)+' · '+kits.title(k)]}[kind]
  const text=list.filter(r=>r.id===id).map(title)[0]
  return text?`${name} ${josa(text,'을','를')} ${done}.`:`${josa(name,'을','를')} ${done}. ${listNames[kind==='quote'?'estimates':kind]} 목록을 새로고침해 확인해 주세요.`
}
// 저장한 문서로 넘어간다. 그사이 떠났거나 창을 열었거나 더 적었으면 화면은 그대로 두고, 새로 만든 것이면 알린다.
// 자료를 다시 읽지 못했으면 부른 쪽이 알리고, 만든 단추를 잠가 하나 더 만들지 않게 한다.
async function openSaved(result,redraw,made=true){
  const {hash}=new URL(result.headers.get('Location'),location.href),[kind,id]=hash.slice(1).split('/')
  let failed
  await reread().catch(error=>{failed=error})
  const typed=unsaved()===true||quoteRequests.typed()
  if(!redraw.here()||typed&&!failed){
    if(made)alert(madeNote(kind,Number(id)))
    return
  }
  if(failed)throw made?Object.assign(failed,{saved:madeNote(kind,Number(id))}):failed
  redraw.close()
  unsaved=()=>false
  location.hash=hash
}
// 다시 그린 뒤 누른 자리로 초점을 돌려준다. 그사이 다른 칸에 적고 있으면 그대로 둔다.
const refocus=selector=>{if(document.activeElement===document.body)app.querySelector(selector)?.focus()}
let messages=[],worksVersion,our={addresses:[],domains:[]},dispatches=[],loadVersion=0,lastRead,lastDraw=0,messageReads=0,messagesKept=0
// 그리지 않는 갱신(refresh)에 밀리면 그 갱신이 끝난 뒤에 그린다. 다른 load에 밀리면 그쪽이 그린다.
async function load(){
  const draw=++lastDraw,at=location.hash,shown=shownHash
  let read=refresh()
  while(!await read&&draw===lastDraw)read=lastRead
  // 읽는 사이 화면을 옮겼으면 곧 올 hashchange가 그린다. 여기서 먼저 그리면 두 번 그려 그사이 적은 값이 사라진다.
  // 찾기와 삭제는 hashchange 없이 주소와 shownHash를 함께 바꾸므로 여기서 그린다.
  const renamed=shownHash!==shown&&location.hash===shownHash
  if(draw===lastDraw&&(location.hash===at||renamed))await render()
}
// 다른 갱신이 나중에 시작됐으면 늦게 온 응답을 버리고 false를 돌려준다.
// 읽지 못한 오류에는 저장한 뒤에 부른 쪽이 알릴 글(saved)을 담는다. 저장 결과를 모르는 것과 구분하게 한다.
const refresh=()=>lastRead=readData().catch(error=>{
  throw Object.assign(error,{saved:'저장했습니다. 최신 내용을 불러오지 못했으니 새로고침해 확인해 주세요.'})
})
// 다른 갱신에 밀리면 그 갱신이 끝나기를 기다린다.
async function reread(){
  let read=refresh()
  while(!await read)read=lastRead
}
// 메일만 새로 읽는다. 그사이 전체나 메일을 다시 읽기 시작했으면 버리고 false를 돌려준다.
// 다른 곳에서 업무의 연결이 바뀌었으면 상세의 업무도 같은 연결을 보이도록 자료를 모두 읽는다.
async function readMessages(){
  const version=loadVersion,turn=++messageReads,overview=await requestJSON('./messages/staff/overview')
  if(version!==loadVersion||turn!==messageReads)return false
  if(overview.works_version!==worksVersion){
    await reread()
    return true
  }
  messagesKept++
  keepMessages(overview)
  return true
}
function keepMessages(overview){
  messages=overview.messages
  worksVersion=overview.works_version
  our=overview.our
  dispatches={requests:overview.requests,more_requests:overview.more_requests}
  rows=messages.filter(m=>!m.sent)
  mailTags.replace(overview)
}
async function readData(){
  const version=++loadVersion
  let catalog
  // 메일은 overview에서, 업무는 products에서 온다. 그사이 연결이 바뀌면 목록과 상세가 달라지므로 표시값이 같을 때까지 세 번 읽는다.
  for(let times=1;;times++){
    const kept=messagesKept,answers=await Promise.all(['./messages/staff/overview','./products']
      .map(url=>requestJSON(url,undefined,'자료를 불러오지 못했습니다.')))
    if(version!==loadVersion)return false
    // 읽는 사이 메일만 따로 읽어 넣었으면 그 목록이 더 새것이다.
    const [overview]=answers,fresh=kept===messagesKept
    catalog=answers[1]
    const matched=(fresh?overview.works_version:worksVersion)===catalog.works_version
    if(!matched&&times<3)continue
    if(fresh)keepMessages(overview)
    // 끝내 다르면 표시값을 비워 둔다. 다음에 메일을 조회할 때 다르다고 보고 다시 읽는다.
    if(!matched)worksVersion=undefined
    break
  }
  products.replace(catalog.products)
  kits.replace(catalog.kits,catalog.combos)
  quoteRequests.replace(catalog.items)
  customers.replace(catalog.customers,catalog.contacts)
  specs.replace(catalog.specs,catalog.holds)
  processes.replace(catalog.processes)
  oldEstimates=new Map(catalog.estimate_map.map(({estimate_id,quote_id})=>[estimate_id,quote_id]))
  estimates.replace(catalog)
  orders.replace(catalog)
  drawWorks()
  fillOwners()
  return true
}
const backLink=kind=>`<a href="#${kind}${searched[kind]||''}">← ${listNames[kind==='quote'?'estimates':kind]} 목록</a>`
// 같은 화면을 다시 그릴 때 찾기 칸이나 업무 메모에 적고 있었으면 초점과 커서를 돌려준다.
function keepFocus(){
  const el=document.activeElement,{selectionStart,selectionEnd}=el
  const selector=!app.contains(el)?'':el.matches('.search input')?'.search input':el.id==='memoText'?`#memoText[data-memo="${el.dataset.memo}"]`:''
  return ()=>{
    const now=selector&&app.querySelector(selector)
    if(!now||now===document.activeElement)return
    now.focus({preventScroll:true})
    now.setSelectionRange(selectionStart,selectionEnd)
  }
}
// 전환 전 견적서와 견적요청의 번호가 겹친다. 옛 견적서 번호는 대응표로만 찾는다.
function canonicalAddress(){
  const [page,id,revision]=route()
  if(page==='orders'&&id==='new'){
    const params=new URLSearchParams(location.hash.split('?')[1])
    if(!params.has('estimate'))return
    const actual=oldEstimates.get(Number(params.get('estimate')))
    params.delete('estimate')
    if(actual)params.set('quote',actual)
    return '#orders/new?'+params
  }
  if(!/^\d+$/.test(id))return
  const query=location.hash.includes('?')?location.hash.slice(location.hash.indexOf('?')):''
  if(page==='quotes')return '#quote/'+id+query
  const suffix=revision?'/'+revision:''
  if(page==='estimates'||page==='print'){
    const mapped=oldEstimates.get(Number(id))
    if(!mapped)return '#estimates'
    return (page==='print'?'#quote-print/':'#quote/')+mapped+suffix+query
  }
}
async function render(){
  const target=canonicalAddress()
  if(target)history.replaceState(null,'',target)
  const same=location.hash===shownHash,restoreFocus=same?keepFocus():()=>{}
  mailList.leave()
  setShown(location.hash)
  document.title=appTitle
  unsaved=()=>false
  for(const dialog of [productDialog,memoDialog,cancelDialog,customerDialog,tagDialog])dialog.close()
  // 다른 탭의 알림으로 같은 목록을 다시 그릴 때는 고르던 조건을 남긴다.
  if(!same){
    savedDialog.close()
    conditionPanel.hidePopover()
    mailContacts.close(false)
  }
  if(finder.stay!==location.hash)finder.close()
  if(deleteDialog.open)deleteDialog.close()
  const version=loadVersion,drawn=renderPage()
  restoreFocus()
  await drawn
  if(version!==loadVersion)return
  if(finder.open)finder.redraw()
  records.addDeletion()
  mailList.returnTo()
}
function renderPage(){
  specs.leave()
  const [page,id,mode]=route()
  const inbox=!['quote','quote-print','quotes','products','customers','estimates','orders','specs','process','kits'].includes(page)
  const list=quoteRequests.list()
  const sales=page==='quote'&&mode!=='analysis'&&estimates.all().some(e=>e.id===Number(id))
  count.textContent=quoteRequests.lines().length
  waiting.textContent=orders.all().flatMap(o=>o.models).filter(m=>m.status==='대기').length
  waiting.hidden=waiting.textContent==='0'
  mailNav.className=inbox?'on':''
  quotesNav.className=page==='quotes'||page==='quote'&&!sales?'on':''
  // 키트는 메뉴가 없고 제품과 고객사 상세에서 연다.
  catalogNav.className=['products','kits'].includes(page)?'on':''
  customerNav.className=page==='customers'?'on':''
  estimateNav.className=page==='estimates'||sales?'on':''
  orderNav.className=page==='orders'?'on':''
  specNav.className=page==='specs'?'on':''
  processNav.className=page==='process'?'on':''
  if(page==='kits')return kits.render(id,mode)
  if(page==='orders')return orders.render(id)
  if(page==='process')return processes.render()
  if(page==='specs')return specs.render(id,mode)
  if(page==='quote-print')return estimates.print(id,mode)
  if(page==='estimates'||sales)return estimates.render(id,mode)
  if(page==='customers')return customers.render(id,list)
  if(page==='products')return products.render(id,list)
  if(page==='tags')return mailTags.render()
  if(inbox)return showMailbox(messages,'./messages/staff',null,mailActions,dispatches)
  return quoteRequests.render(id)
}
// 메일 상세의 업무 칸. 자료를 새로 읽을 때마다 연결된 업무(.linkedWork)는 새로 그리고, 등록하는 칸(.mailEntry)은 고르거나 적은 것이 없을 때만 새로 그린다.
let drawWorks=()=>{}
function mailActions(panel,id){
  const m=rows.find(r=>r.id===id)
  const title=panel.querySelector('.mailTitle')
  if(m.type)title.insertAdjacentHTML('afterend',`<small>구분　${m.type}</small>`)
  if(m.company)title.insertAdjacentHTML('afterend',customers.link(m.sender_company_id,m.company))
  panel.insertAdjacentHTML('beforeend','<div class="linkedWork"></div><div class="mailEntry"></div>')
  const linked=panel.querySelector('.linkedWork'),entry=panel.querySelector('.mailEntry')
  const written=()=>JSON.stringify([...entry.querySelectorAll('select,input')].map(el=>[el.value,el.checked]))
  let first
  function draw(m,whole){
    linked.innerHTML=linkedWork(m)
    if(!whole)return
    drawEntry(entry,m)
    first=written()
  }
  drawWorks=()=>{
    const m=rows.find(r=>r.id===id)
    if(panel.isConnected&&m)draw(m,written()===first&&!entry.contains(document.activeElement)&&!openDialog())
  }
  draw(m,true)
}
const ordersOf=id=>orders.all().filter(o=>o.mails.some(l=>l.mid===id))
function linkedWork(m){
  const linked=estimates.all().filter(e=>e.mails.some(l=>l.mid===m.id&&!l.original)),received=ordersOf(m.id)
  return `${m.qid?`<footer><b>원본 메일로 접수한 견적</b><div>
      <a href="#quote/${m.qid}">${number(m)} · ${safe(m.customer)} ↗</a> ${stateBadge(m)}</div></footer>`:''}
    <footer class="linkedEstimates"><b>연결된 견적서</b><div>${linked.map(e=>`<div><a href="#quote/${e.id}">${estimates.number(e)} · ${safe(e.customer)} ↗</a> ${stateBadge(e)}</div>`).join('')||'<small>아직 없습니다.</small>'}</div></footer>
    ${received.length?`<footer class="linkedOrders"><b>수주</b><div>${received.map(o=>orders.line(o)).join('')}</div></footer>`:''}`
}
function drawEntry(panel,m){
  panel.replaceChildren()
  if(ordersOf(m.id).length)return
  // 저장된 담당자의 메일이면 고객사를 골라 둔다. 올리는 것은 사람이 한다.
  const id=m.id,known=m.qid?{}:customers.suggest(m)
  panel.innerHTML=`<footer>${m.qid?`<small>발주 메일이면 발주 모델을 추가할 수 있습니다.</small>`:
    `<div class="contactNote"><small hidden></small><div class="contactSave" hidden></div></div><select id="customer" required aria-label="거래 고객사">
    <option value="">거래 고객사 선택</option>${customers.options(known.id)}
    </select>${can('quotes')||can('orders')?customers.addButton():''}<div class="contactPick" hidden></div><button id="register">＋ 견적요청 등록</button>`}<button id="receive">＋ 발주 모델 추가</button></footer>`
  const select=panel.querySelector('#customer'),receive=panel.querySelector('#receive')
  receive.disabled=!can('orders')
  let contact,person
  if(select){
    select.disabled=!can('quotes')&&!can('orders')
    panel.querySelector('#register').disabled=!can('quotes')
    const note=panel.querySelector('.contactNote small')
    contact=customers.contactChoice(panel.querySelector('.contactSave'),m)
    const chosenOwner=()=>select.disabled?undefined:Number(select.value)||undefined
    const drawContact=()=>contact.show(chosenOwner(),!!person.value())
    person=customers.contactPicker(panel.querySelector('.contactPick'),{mail:m,changed:drawContact})
    note.textContent=known.note
    select.onchange=()=>{
      // 골라 둔 까닭이나 후보는 고객사를 바꾸면 맞지 않는다.
      note.hidden=!known.note||(Number(select.value)||undefined)!==known.id
      person.show(chosenOwner())
      drawContact()
    }
    select.onchange()
    customers.bindAdd(panel,()=>'',added=>{
      select.innerHTML=`<option value="">거래 고객사 선택</option>${customers.options(added)}`
      select.onchange()
      select.focus()
    })
    panel.querySelector('#register').onclick=()=>{
      if(select.reportValidity())quoteRequests.register(id,Number(select.value),contact.value(),person.value())
    }
  }
  receive.onclick=()=>{
    const picked=contact?.picked()??null,chosen=person?.picked()??null
    location.hash=`orders/new?mail=${id}`+(select?.value?'&customer='+select.value:'')+(picked===null?'':'&contact='+Number(picked))+(chosen===null?'':'&person='+chosen)
  }
}

// 업무 화면의 조립. 만드는 동안에는 상대 모듈을 읽지 않으므로 함수로 넘기고, 자료는 쓸 때마다 최신 것을 읽는다.
const {letterEntry,keepLetters,mailPanel,bindMails,pickMails,askUnread}=createLinkedMails({host:app,finder,getMessages:()=>messages,refresh,
  current:(kind,id)=>({estimate:estimates,order:orders})[kind].all().find(o=>o.id===id)})
const mailTags=createMailTags({host:app,dialog:tagDialog,readMessages,tell})
const mailList=createMailList({nav:mailNav,panel:conditionPanel,savedDialog,getTags:mailTags.all,getMessages:()=>messages,getWorks:()=>worksVersion,readMessages,tagsOf:mailTags.tagsOf,orderNo:o=>orders.number(o)})
reportUnsaved(check=>{unsaved=check})
connect({showTags:mailTags.showLine,tagNames:mailTags.namesOf,drawList:mailList.draw,drawRows:mailList.drawRows,addDeletion:()=>records.addDeletion(),rows:()=>rows,estimates:()=>estimates.all(),orders:()=>orders.all(),orderNo:o=>orders.number(o),redrawHere,tell,load,messages:()=>messages,our:()=>our,readMessages,ownerHtml:(...args)=>mailContacts.ownerHtml(...args)})
const memo=createMemo({app,safe,can,reason,refresh})
const cancelReason=createCancelDialog({dialog:cancelDialog,safe,tell})
const customers=createCustomersView({host:app,dialog:customerDialog,reread,unsaved:()=>unsaved(),
  getRelatedData:()=>({rows,products:products.all(),kits:kits.all()}),safe,hasWords,searchList,backLink,
  quoteTable:list=>quoteRequests.table(list),productTable:(...args)=>products.table(...args),kitTable:list=>kits.table(list),can,
  openProductDialog:options=>products.openEditor(options),reason,redrawHere,tell,setUnsaved:check=>{unsaved=check}})
const mailContacts=createMailContacts({customers,reread})
const products=createProductsView({host:app,safe,can,customers,nameKey,matchesSpec,searchList,backLink,
  quoteTable:list=>quoteRequests.table(list),getQuoteItems:()=>quoteRequests.items(),getCombos:()=>kits.combos(),getRows:()=>rows,getOrders:()=>orders.all(),getKits:()=>kits.all(),
  kitTable:list=>kits.table(list),kitSizeText:i=>kits.sizeText(i),arrayText:i=>kits.arrayText(i),
  reason,redrawHere,reread,openSaved,tell,quoteScreen:request=>quoteRequests.screen(request),setKeys,openFinder,foundLimit,moreFound,having,finder,number,orderNo:o=>orders.number(o),
  bindRows:(...args)=>estimates.bindRows(...args)})
const kits=createKitsView({host:app,products,safe,can,searchList,backLink,
  quoteTable:list=>quoteRequests.table(list),getRows:()=>rows,getEstimates:()=>estimates.all(),reason,redrawHere,reread,openSaved})
const quoteRequests=createQuoteRequestsView({host:app,cancelDialog:cancelReason,safe,can,customers,products,kits,searchList,backLink,number,stateBadge,
  ...memo,estimates:()=>estimates.all(),estimateLinks:(...args)=>estimates.links(...args),issueEstimate:(...args)=>estimates.issue(...args),letterEntry,keepLetters,reason,refocus,redrawHere,madeNote,
  getRows:()=>rows,getOrders:()=>orders,getMessages:()=>messages,unsaved:()=>unsaved(),setUnsaved:check=>{unsaved=check},shownHash:()=>shownHash})
const estimates=createEstimatesView({host:app,finder,memoDialog,cancelDialog:cancelReason,safe,can,customers,products,kits,hasWords,having,searchList,backLink,
  number,stateBadge,openFinder,foundLimit,moreFound,mailPanel,bindMails,reason,refocus,redrawHere,openSaved,tell,load,refresh,
  ordersOf:e=>orders.ordersOf(e),orderLine:(...args)=>orders.line(...args),orderable:e=>orders.orderable(e),orderNo:o=>orders.number(o),estimatesOf:(...args)=>orders.estimatesOf(...args),
  confirmQuoted:(...args)=>orders.confirmQuoted(...args),findModel:id=>orders.findModel(id),modelTexts:m=>orders.modelTexts(m),quantityText:n=>orders.quantityText(n),
  getRows:()=>rows,getOrders:()=>orders.all(),shownHash:()=>shownHash,unsaved:()=>unsaved(),setUnsaved:check=>{unsaved=check}})
const orders=createOrdersView({host:app,finder,cancelDialog:cancelReason,safe,can,customers,products,estimates,
  getSpecs:()=>specs,getRows:()=>rows,getMessages:()=>messages,searchList,hasWords,having,backLink,number,stateBadge,...memo,mailPanel,bindMails,pickMails,askUnread,registered,openFinder,foundLimit,moreFound,
  reason,refocus,redrawHere,reread,openSaved,tell,unsaved:()=>unsaved(),setUnsaved:check=>{unsaved=check}})
const processes=createProcessesView({host:app,dialog:deleteDialog,safe,can,reason,
  paper:sheet=>specs.paper(sheet)})
const specs=createSpecificationsView({host:app,finder,processes,getOrders:()=>orders.all(),getRows:()=>rows,getEstimates:()=>estimates.all(),findModel:orders.findModel,orderLine:orders.line,orderNo:orders.number,safe,can,josa,customers,
  nameKey,plainText,matchesSpec,openFinder,bothSides:products.bothSides,arrayText:i=>kits.arrayText(i),quantityText:orders.quantityText,reason,load,refresh,
  cancelDialog:cancelReason,searchList,backLink,stateBadge,redrawHere,refocus,unsaved:()=>unsaved(),setUnsaved:check=>{unsaved=check}})
const records=createRecords({host:app,dialog:deleteDialog,safe,can,reason,redrawHere,
  sources:()=>({messages,rows,customers,products,kits,estimates,orders,specs})})

// 연락처를 적는 작은 창은 화면과 따로 있으므로 함께 본다.
startNavigation({load,unsaved:()=>unsaved()||mailContacts.unsaved()})

// 검사가 지금 자료와 상태를 읽는다(conftest의 desk_value). 화면은 쓰지 않는다.
export {customers,products,kits,quoteRequests,estimates,orders,specs,processes,rows,load,render,unsaved,lastRead,lastDraw,shownHash}
