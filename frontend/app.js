// 직원 화면의 조립. 자료를 읽어 각 업무에 나누어 주고, 주소에 맞는 화면을 그리고, 업무끼리 쓰는 함수를 넘긴다.
import {reason,requestJSON} from './common/api.js'
import {foundLimit,moreFound,openFinder} from './common/finder.js'
import {createMemo} from './common/memo.js'
import {route,setShown,shownHash,startNavigation} from './common/navigation.js'
import {can,safe} from './common/page.js'
import {having,hasWords,josa,matchesSpec,nameKey,plainText,searched,searchList} from './common/search.js'
import {connect,showMailbox} from './mail/view.js'
import {createLinkedMails} from './mail/linked.js'
import {createCustomersView} from './customers/view.js'
import {createProductsView} from './products/view.js'
import {createKitsView} from './kits/view.js'
import {createQuoteRequestsView} from './quote_requests/view.js'
import {createEstimatesView} from './estimates/view.js'
import {createOrdersView,setKeys} from './orders/view.js'
import {createProcessesView} from './processes/view.js'
import {createSpecificationsView} from './specifications/view.js'

const byId=id=>document.getElementById(id)
const [app,stateMenu,finder,productDialog,memoDialog,cancelDialog,deleteDialog]=
  ['app','stateMenu','finder','productDialog','memoDialog','cancelDialog','deleteDialog'].map(byId)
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
// #71에서 지울 짧은 이름. 구현은 각 업무에 있다.
function renderCatalog(...args){return products.render(...args)}
const kitNo=k=>kits.no(k)
const kitTitle=k=>kits.title(k)
const arrayText=i=>kits.arrayText(i)
function renderKits(...args){return kits.render(...args)}
function customerLink(id,name){return customers.link(id,name)}
const number=r=>r.number
const stateBadge=r=>`<em class="${{완료:'done',투입:'done',취소:'canceled',작성중:'drafting',발신:'sent'}[r.status]||''}">${r.status}</em>`
app.addEventListener('click',event=>{
  const button=event.target.closest('[data-state],[data-estimate],[data-model]')
  if(!button)return
  let items
  if(button.dataset.estimate){
    items=estimates.menu(Number(button.dataset.estimate))
  }else if(button.dataset.model){
    items=orders.menu(button.dataset.model)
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
      opened.addEventListener('close',()=>{if(still()&&(!unsaved()||route()[0]==='quotes'))show()},{once:true})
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
    estimates:['견적서','만들었습니다',estimates.all(),estimates.number],
    orders:['발주','올렸습니다',orders.all(),orders.number],
    products:['제품','등록했습니다',products.all(),p=>p.code+' · '+p.name],
    kits:['키트','만들었습니다',kits.all(),k=>kitNo(k)+' · '+kitTitle(k)]}[kind]
  const text=list.filter(r=>r.id===id).map(title)[0]
  return text?`${name} ${josa(text,'을','를')} ${done}.`:`${josa(name,'을','를')} ${done}. ${recordNames[kind]} 목록을 새로고침해 확인해 주세요.`
}
// 저장한 문서로 넘어간다. 그사이 떠났거나 창을 열었거나 더 적었으면 화면은 그대로 두고, 새로 만든 것이면 알린다.
async function openSaved(result,redraw,made=true){
  const {hash}=new URL(result.headers.get('Location'),location.href),[kind,id]=hash.slice(1).split('/')
  let failed
  await reread().catch(error=>{failed=error})
  const typed=unsaved()===true||quoteRequests.typed()
  if(!redraw.here()||typed){
    if(made)alert(madeNote(kind,Number(id)))
    return
  }
  if(failed)throw failed
  redraw.close()
  unsaved=()=>false
  location.hash=hash
}
// 다시 그린 뒤 누른 자리로 초점을 돌려준다. 그사이 다른 칸에 적고 있으면 그대로 둔다.
const refocus=selector=>{if(document.activeElement===document.body)app.querySelector(selector)?.focus()}
let messages=[],dispatches=[],loadVersion=0,lastRead,lastDraw=0
// 그리지 않는 갱신(refresh)에 밀리면 그 갱신이 끝난 뒤에 그린다. 다른 load에 밀리면 그쪽이 그린다.
async function load(){
  const draw=++lastDraw
  let read=refresh()
  while(!await read&&draw===lastDraw)read=lastRead
  if(draw===lastDraw)await render()
}
// 다른 갱신이 나중에 시작됐으면 늦게 온 응답을 버리고 false를 돌려준다.
const refresh=()=>lastRead=readData()
// 다른 갱신에 밀리면 그 갱신이 끝나기를 기다린다.
async function reread(){
  let read=refresh()
  while(!await read)read=lastRead
}
async function readData(){
  const version=++loadVersion
  const [overview,catalog]=await Promise.all(['./messages/staff/overview','./products']
    .map(url=>requestJSON(url,undefined,'자료를 불러오지 못했습니다.')))
  if(version!==loadVersion)return false
  messages=overview.messages
  dispatches={requests:overview.requests,more_requests:overview.more_requests}
  rows=messages.filter(m=>!m.sent)
  products.replace(catalog.products)
  kits.replace(catalog.kits,catalog.combos)
  quoteRequests.replace(catalog.items)
  customers.replace(catalog.customers)
  specs.replace(catalog.specs)
  processes.replace(catalog.processes)
  estimates.replace(catalog)
  orders.replace(catalog)
  return true
}
const backLink=kind=>`<a href="#${kind}${searched[kind]||''}">← ${recordNames[kind]} 목록</a>`
// 삭제의 답을 기다리는 한도(밀리초). 답이 없으면 창을 닫고 결과를 확인하라고 알린다.
const deleteLimit=30000
const recordNames={mail:'메일',sent:'보낸 메일',customers:'고객사',products:'제품',kits:'키트',quotes:'견적요청',estimates:'견적서',orders:'수주',specs:'사양서'}
function recordTitle(kind,id){
  const find=list=>list.find(r=>r.id===id)
  switch(kind){
    case 'sent': return find(messages)?.title||'메일 '+id
    case 'mail': return find(rows)?.title||'메일 '+id
    case 'customers': return customers.get(Number(id))?.name||'고객사 '+id
    case 'products': {
      const p=products.get(id)
      return p?p.code+' · '+p.name:'제품 '+id
    }
    case 'kits': return kitNo({id})
    case 'quotes': return rows.find(r=>r.qid===id)?.number||'견적요청 '+id
    case 'estimates': return find(estimates.all())?.number||'견적서 '+id
    case 'specs': return specs.get(id)?.number||'사양서 '+id
    case 'orders': {
      const o=find(orders.all())
      return o?orders.number(o)+' · '+o.customer:'수주 '+id
    }
  }
}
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
async function render(){
  const restoreFocus=location.hash===shownHash?keepFocus():()=>{}
  setShown(location.hash)
  document.title=appTitle
  unsaved=()=>false
  for(const dialog of [productDialog,memoDialog,cancelDialog])dialog.close()
  if(finder.stay!==location.hash)finder.close()
  const modal=deleteDialog
  if(modal.open)modal.close()
  const version=loadVersion,drawn=renderPage()
  restoreFocus()
  await drawn
  if(version!==loadVersion)return
  if(finder.open)finder.redraw()
  let [kind,key,mode]=route()
  if(!kind)kind='mail'
  const id=Number(key)
  const section=app.querySelector('section.detail')
  if(!section||!id||mode||!recordNames[kind])return
  if(kind==='sent')return
  if(kind==='mail'&&!section.querySelector('article'))return
  const bar=document.createElement('div')
  bar.className='detailActions'
  const first=section.firstElementChild
  section.prepend(bar)
  if(kind!=='mail'&&first?.matches('a'))bar.append(first)
  const button=document.createElement('button')
  button.type='button'
  button.className='deleteRecord'
  const allowed=can({kits:'products',specs:'specifications'}[kind]||kind)
  button.textContent=recordNames[kind]+(allowed?' 삭제':' 삭제 영향 조회')
  bar.append(button)
  button.onclick=async()=>{
    const url='./records/'+kind+'/'+id
    const title=recordTitle(kind,id)
    button.disabled=true
    try{
      const check=await fetch(url)
      if(!check.ok)throw Error()
      const info=await check.json()
      if(!button.isConnected)return
      const blocked=!allowed||info.links.length>0||!!info.blocked
      const revisions=info.revisions||0,items=info.count-revisions
      const message=info.links.length?'다음 기록에서 사용 중입니다. 연결을 먼저 해제해 주세요.':info.blocked||
        (info.count?`소속 ${[items?`${kind==='kits'?'구성 제품 연결':'아이템'} ${items}건`:'',revisions?`리비전 ${revisions}건`:''].filter(Boolean).join(', ')}도 함께 삭제됩니다. `:'')+
        ({mail:'외부·가상 메일은 직원 메일함에서만 삭제됩니다. ',quotes:'원본 메일과 제품은 유지됩니다. ',estimates:'견적요청과 제품, 키트는 유지됩니다. ',orders:'이어진 메일과 견적서는 유지됩니다. ',specs:'넣은 모델은 수주 대기로 돌아갑니다. ',kits:'제품은 유지됩니다. '}[kind]||'')+
        '삭제 후에는 되돌릴 수 없습니다.'
      modal.innerHTML=`<h2 id="deleteHeading">${recordNames[kind]} 삭제${!allowed?' 영향 조회':blocked?' 불가':' 확인'}</h2>
        <p><b>${safe(title)}</b></p><p>${message}</p>
        <div class="dependencies">${info.links.map(r=>`<a href="#${r.kind}/${r.id}">${recordNames[r.kind]} · ${safe(recordTitle(r.kind,r.id))} ↗</a>`).join('')}</div>
        <p role="status"></p><div class="detailActions"><button type="button" autofocus>${blocked?'닫기':'취소'}</button>
        ${blocked?'':'<button type="button" class="confirmDelete">삭제하기</button>'}</div>`
      modal.querySelector('button').onclick=()=>modal.close()
      modal.showModal()
      if(blocked)return
      const confirmButton=modal.querySelector('.confirmDelete')
      confirmButton.onclick=async()=>{
        // 답이 올 때까지 닫지 못하게 한다. 뒤로 가기로 떠날 수는 있어 그 뒤에 연 창은 닫지 않는다.
        const redraw=redrawHere()
        modal.querySelectorAll('button').forEach(b=>b.disabled=true)
        modal.querySelector('[role=status]').textContent='삭제하는 중입니다.'
        modal.setAttribute('closedby','none')
        modal.oncancel=event=>event.preventDefault()
        modal.addEventListener('close',()=>{
          modal.removeAttribute('closedby')
          modal.oncancel=null
        },{once:true})
        let deleted=false
        try{
          const result=await fetch(url,{method:'DELETE',headers:{'X-Item-Count':String(info.count)},signal:AbortSignal.timeout(deleteLimit)})
          redraw.close()
          if(!result.ok){
            alert(await reason(result,'연결 상태나 항목이 바뀌어 삭제하지 않았습니다. 새로고침 후 다시 확인해 주세요.'))
            return
          }
          deleted=true
          if(redraw.here()){
            history.replaceState(null,'','#'+kind+(searched[kind]||''))
            setShown(location.hash)
          }
          await redraw()
        }catch{
          redraw.close()
          alert(deleted?'삭제했습니다. 새로고침해 목록을 확인해 주세요.':'삭제 결과를 확인하려면 새로고침해 주세요.')
        }
      }
    }catch{alert('삭제 가능 여부를 확인하지 못했습니다. 새로고침 후 다시 시도해 주세요.')}
    finally{button.disabled=false}
  }
}
function renderPage(){
  const [page,id,mode]=route()
  const inbox=!['quotes','products','customers','estimates','orders','specs','process','kits'].includes(page)
  const list=quoteRequests.list()
  count.textContent=list.length
  waiting.textContent=orders.all().flatMap(o=>o.models).filter(m=>m.status==='대기').length
  waiting.hidden=waiting.textContent==='0'
  mailNav.className=inbox?'on':''
  quotesNav.className=page==='quotes'?'on':''
  // 키트는 메뉴가 없고 제품과 고객사 상세에서 연다.
  catalogNav.className=['products','kits'].includes(page)?'on':''
  customerNav.className=page==='customers'?'on':''
  estimateNav.className=page==='estimates'?'on':''
  orderNav.className=page==='orders'?'on':''
  specNav.className=page==='specs'?'on':''
  processNav.className=page==='process'?'on':''
  if(page==='kits')return renderKits(id,mode)
  if(page==='orders')return orders.render(id)
  if(page==='process')return processes.render()
  if(page==='specs')return specs.render(id,mode)
  if(page==='print')return estimates.print(id,mode)
  if(page==='estimates')return estimates.render(id,mode)
  if(page==='customers')return customers.render(id,list)
  if(page==='products')return renderCatalog(id,list)
  if(inbox)return showMailbox(messages,'./messages/staff',null,mailActions,dispatches)
  return quoteRequests.render(id)
}
function mailActions(panel,id){
  const m=rows.find(r=>r.id===id)
  if(m.type)panel.querySelector('h2').insertAdjacentHTML('afterend',`<small>구분　${m.type}</small>`)
  if(m.company)panel.querySelector('h2').insertAdjacentHTML('afterend',customerLink(m.sender_company_id,m.company))
  const linked=estimates.all().filter(e=>e.mails.some(l=>l.mid===id)),received=orders.all().filter(o=>o.mails.some(l=>l.mid===id))
  panel.insertAdjacentHTML('beforeend',`${m.qid?`<footer><b>견적요청</b><div>
      <a href="#quotes/${m.qid}">${number(m)} · ${safe(m.customer)} ↗</a> ${stateBadge(m)}</div></footer>`:''}
    <footer class="linkedEstimates"><b>연결된 견적서</b><div>${linked.map(e=>`<div><a href="#estimates/${e.id}">${estimates.number(e)} · ${safe(e.customer)} ↗</a> ${stateBadge(e)}</div>`).join('')||'<small>아직 없습니다.</small>'}</div></footer>
    ${received.length?`<footer class="linkedOrders"><b>수주</b><div>${received.map(o=>orders.line(o)).join('')}</div></footer>`:''}`)
  if(received.length)return
  panel.insertAdjacentHTML('beforeend',`<footer>${m.qid?`<small>발주 메일이면 발주 모델을 추가할 수 있습니다.</small>`:
    `<select id="customer" required aria-label="거래 고객사">
    <option value="">거래 고객사 선택</option>${customers.options()}
    </select><button id="register">＋ 견적요청 등록</button>`}<button id="receive">＋ 발주 모델 추가</button></footer>`)
  const select=panel.querySelector('#customer'),receive=panel.querySelector('#receive')
  receive.disabled=!can('orders')
  if(select){
    select.disabled=!can('quotes')&&!can('orders')
    panel.querySelector('#register').disabled=!can('quotes')
  }
  if(select)panel.querySelector('#register').onclick=()=>{
    if(select.reportValidity())quoteRequests.register(id,Number(select.value))
  }
  receive.onclick=()=>{location.hash=`orders/new?mail=${id}`+(select?.value?'&customer='+select.value:'')}
}

// 업무 화면의 조립. 만드는 동안에는 상대 모듈을 읽지 않으므로 함수로 넘기고, 자료는 쓸 때마다 최신 것을 읽는다.
const {letterEntry,keepLetter,mailPanel,bindMails}=createLinkedMails({host:app,finder,getMessages:()=>messages,refresh,
  current:(kind,id)=>({estimate:estimates,order:orders})[kind].all().find(o=>o.id===id)})
connect({rows:()=>rows,estimates:()=>estimates.all(),orders:()=>orders.all(),orderNo:o=>orders.number(o),redrawHere,tell,load})
const memo=createMemo({app,safe,can,reason,refresh})
const customers=createCustomersView({host:app,
  getRelatedData:()=>({rows,products:products.all(),kits:kits.all()}),safe,hasWords,searchList,backLink,
  quoteTable:list=>quoteRequests.table(list),productTable:(...args)=>products.table(...args),kitTable:list=>kits.table(list),can,
  openProductDialog:options=>products.openEditor(options)})
const products=createProductsView({host:app,safe,can,customers,nameKey,matchesSpec,hasWords,searchList,backLink,
  quoteTable:list=>quoteRequests.table(list),getQuoteItems:()=>quoteRequests.items(),getCombos:()=>kits.combos(),getRows:()=>rows,getOrders:()=>orders.all(),getKits:()=>kits.all(),
  kitTable:list=>kits.table(list),kitSizeText:i=>kits.sizeText(i),arrayText:i=>kits.arrayText(i),
  reason,redrawHere,openSaved,tell,quoteScreen:request=>quoteRequests.screen(request),setKeys,openFinder,foundLimit,moreFound,having,finder,number,orderNo:o=>orders.number(o),
  bindRows:(...args)=>estimates.bindRows(...args)})
const kits=createKitsView({host:app,products,safe,can,searchList,backLink,
  quoteTable:list=>quoteRequests.table(list),getRows:()=>rows,getEstimates:()=>estimates.all(),reason,redrawHere,openSaved})
const quoteRequests=createQuoteRequestsView({host:app,safe,can,customers,products,kits,searchList,backLink,number,stateBadge,
  ...memo,estimateLinks:(...args)=>estimates.links(...args),issueEstimate:(...args)=>estimates.issue(...args),letterEntry,keepLetter,reason,refocus,redrawHere,madeNote,
  getRows:()=>rows,unsaved:()=>unsaved(),setUnsaved:check=>{unsaved=check},shownHash:()=>shownHash})
const estimates=createEstimatesView({host:app,finder,safe,can,customers,products,kits,hasWords,having,searchList,backLink,
  number,stateBadge,openFinder,foundLimit,moreFound,mailPanel,bindMails,reason,refocus,redrawHere,openSaved,tell,load,refresh,
  ordersOf:e=>orders.ordersOf(e),orderLine:(...args)=>orders.line(...args),orderable:e=>orders.orderable(e),orderNo:o=>orders.number(o),estimatesOf:(...args)=>orders.estimatesOf(...args),
  confirmQuoted:(...args)=>orders.confirmQuoted(...args),findModel:id=>orders.findModel(id),modelTexts:m=>orders.modelTexts(m),quantityText:n=>orders.quantityText(n),
  getRows:()=>rows,getOrders:()=>orders.all(),shownHash:()=>shownHash,unsaved:()=>unsaved(),setUnsaved:check=>{unsaved=check}})
const orders=createOrdersView({host:app,finder,cancelDialog,safe,can,customers,products,estimates,
  getSpecs:()=>specs,getRows:()=>rows,getMessages:()=>messages,searchList,hasWords,having,backLink,number,stateBadge,...memo,mailPanel,bindMails,openFinder,foundLimit,moreFound,
  reason,refocus,redrawHere,openSaved,tell,unsaved:()=>unsaved(),setUnsaved:check=>{unsaved=check}})
const processes=createProcessesView({host:app,dialog:deleteDialog,safe,can,reason,
  paper:sheet=>specs.paper(sheet)})
const specs=createSpecificationsView({host:app,finder,processes,getOrders:()=>orders.all(),findModel:orders.findModel,orderLine:orders.line,orderNo:orders.number,safe,can,josa,
  nameKey,plainText,matchesSpec,openFinder,bothSides:products.bothSides,arrayText,quantityText:orders.quantityText,reason,load,refresh,setUnsaved:check=>{unsaved=check}})

startNavigation({load,unsaved:()=>unsaved()})

// 검사가 지금 자료와 상태를 읽는다(conftest의 desk_value). 화면은 쓰지 않는다.
export {customers,products,kits,quoteRequests,estimates,orders,specs,processes,rows,load,render,unsaved,lastRead,lastDraw,shownHash}
