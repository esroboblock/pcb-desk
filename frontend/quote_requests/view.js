// 제품 분석 목록과 견적요청의 상세, 품목, 상태. 요청 자체는 받은 메일의 목록(getRows)에 실려 오고 여기에는 품목만 보관한다.
// 목록에 함께 보이는 발주는 analysis.js가 맡는다.
import {createOrderAnalysis} from './analysis.js'

export function createQuoteRequestsView({host,cancelDialog,safe,can,customers,products,kits,searchList,backLink,number,stateBadge,
  memoPanel,bindMemo,memoOf,estimateLinks,issueEstimate,letterEntry,keepLetters,mailPanel,bindMails,mailsOf,partyPanel,bindParty,reason,refocus,redrawHere,madeNote,
  estimates,getRows,getOrders,getMessages,unsaved,setUnsaved,shownHash}){
let data=[]
const analysis=createOrderAnalysis({host,safe,can,customers,products,getOrders,getMessages,arrayText:kits.arrayText,stateBadge,backLink,
  memoPanel,bindMemo,memoOf,letterEntry,keepLetters,reason,redrawHere,setUnsaved})
const requests=()=>getRows().filter(r=>r.qid).sort((a,b)=>b.qid-a.qid)
// 원본 메일이 없는 직접 작성·복사·발주 후 견적도 같은 품목 검토 화면으로 보낸다.
function analysisRequests(){
  const requestsById=new Map(requests().map(r=>[r.qid,r]))
  for(const e of estimates()){
    const active=(e.reanalysis||[]).filter(r=>r.state==='분석')
    if(!active.length||e.stage!=='분석 중')continue
    const original=requestsById.get(e.id)
    requestsById.set(e.id,{...original,qid:e.id,number:e.number,created:e.created,customer_id:e.customer_id,
      customer:e.customer,party:e.party,quote_version:e.version,status:e.status,stage:e.stage,cancel_reason:e.cancel_reason,title:original?.title||'재분석 · '+e.customer,memo:original?.memo||'',
      direct:!original,reanalysis:active,issued:e.revisions.length>0,review_version:e.review_version})
  }
  return [...requestsById.values()]
}
const itemsOf=qid=>data.filter(i=>i.quote_id===qid)
const targets=request=>request.reanalysis?itemsOf(request.qid).filter(i=>request.reanalysis.some(r=>r.item===i.id)):itemsOf(request.qid)
// 다시 그린 표에 저장하지 않은 입력과 선택을 돌려준다. 그리기 직전에 불러야 자료를 읽는 동안 적은 값까지 남는다.
const savedValue=el=>el.options?([...el.options].find(o=>o.defaultSelected)||el.options[0]).value:el.defaultValue
const changed=el=>['checkbox','radio'].includes(el.type)?el.checked!==el.defaultChecked:el.value!==savedValue(el)
function keepDrafts(){
  const focused=document.activeElement,key=host.contains(focused)&&focused.dataset.draft
  const {selectionStart,selectionEnd,selectionDirection}=focused
  const drafts=[...host.querySelectorAll('[data-draft]')].filter(changed)
  return ()=>{
    for(const old of drafts){
      const el=host.querySelector(`[data-draft="${old.dataset.draft}"]`)
      if(!el||el.disabled)continue
      // 후보가 바뀐 제품은 이전에 골랐던 품목을 자동으로 확정하지 않는다.
      if(old.type==='radio'&&el.closest('fieldset').dataset.candidates!==old.closest('fieldset').dataset.candidates)continue
      el.checked=old.checked
      // 바뀐 근거를 이전 화면의 미저장 승계 선택으로 승인하지 않는다.
      if(old.value==='승계'&&el.dataset.source!==old.dataset.source)continue
      if(el.options&&![...el.options].some(option=>option.value===old.value))continue
      el.value=old.value
      el.dispatchEvent(new Event('change',{bubbles:true}))
    }
    // 누르기만 하고 아직 바꾸지 않은 칸에도 초점과 커서, 골라 둔 글자를 돌려준다.
    const el=key&&host.querySelector(`[data-draft="${key}"]`)
    if(!el||document.activeElement!==document.body)return
    el.focus({preventScroll:true})
    // 고르거나 표시하는 칸에는 커서가 없다.
    if(Number.isInteger(selectionStart))el.setSelectionRange(selectionStart,selectionEnd,selectionDirection)
  }
}
// 저장한 칸은 다시 그릴 때 새 값을 보여 준다. 보낸 뒤에 고친 칸은 적던 값으로 남긴다. key로 시작하는 칸을 함께 보낸다.
function sentDrafts(panel,key){
  const sent=[...panel.querySelectorAll(`[data-draft^="${key}"]`)].map(el=>({el,checked:el.checked,value:el.value}))
  return ()=>{
    for(const {el,checked,value} of sent){
      if(el.type==='checkbox')el.defaultChecked=checked
      else if(el.options){
        const current=el.value
        for(const option of el.options)option.defaultSelected=option.value===value
        el.value=current
      }else{
        const current=el.value
        el.defaultValue=value
        // 기본값을 바꾸면 현재값도 바뀔 수 있으므로 답을 기다리던 동안의 입력을 유지한다.
        if(el.value!==current)el.value=current
      }
    }
  }
}
// 품목 표에 적고 저장하지 않은 값이 있는지 본다. 조합하려고 고른 것은 세지 않는다.
const typed=()=>[...host.querySelectorAll('[data-draft]:not([data-pick],[data-default-item])')].some(changed)
// 재분석 중인 견적은 취소해도 직전 단계의 사양팀이 재개한다.
const editableStage=r=>!r.issued&&['접수','분석 중'].includes(r.stage||r.status)
const stateControl=r=>`<span class="state">${r.status==='취소'?cancelDialog.reasonButton('quote',r.qid,number(r),stateBadge(r)):stateBadge(r)}${!can('quotes')||!editableStage(r)?'':
  `<button type="button" class="more" data-state="${r.qid}" aria-haspopup="menu" aria-label="${number(r)} 상태 변경">…</button>`}</span>`
const unsure='새로고침해 견적요청 상태를 확인해 주세요.'
const sendState=data=>fetch('./quote-status',{method:'POST',body:JSON.stringify(data)})
// 취소하지 못했으면 그 까닭을 돌려준다. 다시 그리면 창이 닫혀 적던 사유가 사라지므로 화면은 그대로 둔다.
async function cancel(qid,why){
  const redraw=redrawHere()
  const result=await sendState({quote:qid,canceled:true,reason:why})
  if(!result.ok)return reason(result,'취소하지 못했습니다. 새로고침해 확인해 주세요.')
  if(await redraw())refocus(`[data-state="${qid}"]`)
}
async function resume(qid){
  const redraw=redrawHere()
  try{
    const result=await sendState({quote:qid,canceled:false})
    const message=result.ok?'':await reason(result,'상태를 바꾸지 못했습니다.')
    const drawn=result.status!==403&&await redraw().catch(error=>{if(result.ok)throw error})
    if(message)alert(message)
    else if(drawn)refocus(`[data-state="${qid}"]`)
  }catch(error){alert(error.saved||unsure)}
}
const requestOf=qid=>analysisRequests().find(r=>r.qid===qid)
function showReason(qid){
  const r=requestOf(qid)
  cancelDialog.show(number(r),r.cancel_reason)
}
// 상태 메뉴에 넣을 이름과 할 일이다.
function menu(qid){
  const r=requestOf(qid),canceled=r.status==='취소'
  return [[canceled?'재개':'취소',()=>{
    if(unsaved()&&!confirm('저장하지 않은 업무 메모는 사라집니다. 계속할까요?'))return
    if(canceled)resume(qid)
    else cancelDialog.ask({title:'견적요청 취소',name:number(r),send:why=>cancel(qid,why),unsure})
  }]]
}
// 제품 분석 목록의 줄. 등록한 때의 내림차순이고 때가 같으면 견적요청이 먼저다. key는 상세의 주소다.
const line=r=>({...r,key:r.qid,source:'견적',names:targets(r).map(p=>p.name)})
const lines=()=>[...analysisRequests().map(line),...analysis.lines()].sort((a,b)=>b.created.localeCompare(a.created))
const address=r=>r.qid?'quote/'+r.key+(r.reanalysis?'/analysis':''):'quotes/'+r.key
const table=list=>drawTable(list.map(line))
// 요청 칸은 견적요청과 발주가 함께 있는 목록에서만 보인다.
function drawTable(list,both=false){
  return `<table><tr><th>요청 번호</th><th>고객사</th><th>제목</th>${both?'<th>요청</th>':''}<th>제품 종류</th><th>업무 메모</th><th>등록 일시</th><th>상태</th></tr>
    ${list.map(r=>`<tr><td><a href="#${address(r)}">${number(r)}</a></td><td>${customers.link(r.customer_id,r.customer)}</td><td><a href="#${address(r)}">${safe(r.title)}</a></td>${both?`<td>${r.source}</td>`:''}<td>${r.names.length}개</td><td class="memoLine">${safe(r.memo.split('\n')[0])}</td><td>${r.created.slice(0,16)}</td><td>${both&&r.qid?stateControl(r):stateBadge(r)}</td></tr>`).join('')}</table>`
}
// 사양이 바뀌어 기존 근거가 사라지거나 같은 사양의 다른 근거가 잡히면 새 선택을 저장해야 한다.
function proofChanged(item){
  const source=item.available_source,proof=item.analysis_source
  return !source||source.kind!==proof?.kind||source.id!==proof?.id
}
function handoffState(items){
  const pending=items.flatMap((item,index)=>{
    const lost=item.analysis_result==='승계'&&proofChanged(item)
    if(['완료','불필요','승계'].includes(item.analysis_result)&&!lost)return []
    return [`${index+1}번 ${safe(item.name)}${lost?' (승계 근거 재검토 필요)':''}`]
  })
  return {pending,count:items.length}
}
function reviewCell(item,editable,again){
  const {id,name,type,analysis_result:result,available_source:source}=item
  const required=type==='신규'
  const evidence=item.confirmed_at?item.analysis_source:source
  const sourceName={order_model:'발주 모델',quote_item:'견적요청 품목',estimate:'견적서'}[evidence?.kind]
  if(!editable||(!again&&item.confirmed_at)){
    const label={분석:'분석 중',불필요:'재분석 불필요',승계:'기존 분석 승계',기존:'기존 견적서'}[result]||result
    const defaults=item.confirmed_at&&result==='완료'&&item.update_product
    const proof=result==='승계'&&sourceName?`<br><small>${sourceName} #${safe(evidence.id)}</small>`:''
    return `<td>${label}${proof}${defaults?'<br><small>제품 기본 사양 갱신</small>':''}${item.confirmed_at?`<br><small>확정　${safe(item.confirmed_at.slice(0,16))}</small>`:''}</td>`
  }
  const options=[['미검토','미검토'],['분석',required?'분석 중':'재분석 중'],['완료','분석 완료']]
  if(!required&&!again)options.push(['불필요','재분석 불필요'])
  if(!again&&(source||result==='승계'))options.push(['승계',source?'기존 분석 승계':'승계 근거 없음'])
  const stale=result==='승계'&&proofChanged(item)
  const warning=source?'승계 근거가 바뀌었습니다. 새 근거를 확인하고 검토를 다시 저장하세요.':'승계 근거가 사라졌습니다. 이 품목을 다시 분석해 주세요.'
  return `<td class="review">
    <div><select data-review="${id}" data-source="${source?source.kind+'/'+source.id:''}" data-draft="review/${id}/decision" aria-label="${safe(name)} 분석 검토">
      ${options.map(([value,label])=>`<option value="${value}" ${value===result?'selected':''} ${value==='미검토'||value==='승계'&&!source?'disabled':''}>${label}</option>`).join('')}
    </select><button type="button" data-save-review="${id}" disabled>검토 저장</button></div>
    ${stale?`<small>${warning}</small>`: ''}
    ${source?`<small>${sourceName} #${safe(source.id)}의 분석 결과를 이어 쓸 수 있습니다.</small>`:''}
    ${required?`<small data-auto-update>${item.default_options?'아래에서 제품 기본 사양을 선택하세요.':'신규는 견적의뢰 시 제품 기본 사양을 자동 갱신합니다.'}</small>`:
      `<label hidden><input type="checkbox" data-update-product="${id}" data-draft="review/${id}/update" ${item.update_product?'checked':''}> 제품 기본 사양 갱신</label>`}
  </td>`
}
// 기본 사양이 다른 완료 품목만 제품별로 묶는다. 견적의 각 품목은 그대로 인계한다.
function chooseDefaults(items){
  const groups=new Map()
  items.forEach((item,index)=>{
    if(!item.default_options?.length)return
    if(!groups.has(item.product_id))groups.set(item.product_id,[])
    groups.get(item.product_id).push({item,index})
  })
  return [...groups.entries()].map(([product,lines])=>{
    const candidates=safe(JSON.stringify(lines.map(({item})=>[item.id,item.review_version,item.default_options])))
    return `<fieldset class="defaultSpecs" data-candidates="${candidates}"><legend>${safe(lines[0].item.name)} · 제품 기본 사양 선택</legend>
      <small>견적에는 각 품목의 사양을 유지합니다. 제품 기본 사양으로 갱신할 품목을 하나 골라 주세요.</small>
      ${lines.map(({item,index})=>`<label><input type="radio" required name="default-${product}" value="${item.id}"
        data-default-item="${item.id}" data-draft="default/${item.id}">
        ${index+1}번 · ${safe(item.default_options.join(' · '))}</label>`).join('')}</fieldset>`
  }).join('')
}
function itemPanel(request){
  const items=targets(request)
  const editable=can('quotes')&&['접수','분석 중'].includes(request.status)
  const {combined,pickCell,kitCell}=kits.comboCells(items)
  if(request.reanalysis)return `<div id="products"><b>재분석 대상　<span>${items.length}</span></b>
    ${editable?'<p>제품명을 눌러 사양을 수정하고 분석 완료를 저장한 뒤 영업팀에 다시 넘겨 주세요.</p>':''}
    <div class="itemTable"><table><thead><tr><th>제품명</th><th>구분</th><th>제품 크기</th><th>ARRAY</th><th>분석 검토</th></tr></thead>
      <tbody>${items.map(i=>`<tr><td class="name"><button type="button" data-open="${i.id}">${safe(i.name)}</button></td>
       <td>${i.type}</td><td>${products.sizeText(i)}${i.thickness?` · 두께 ${safe(i.thickness)} mm`:''}</td>
       <td>${kits.arrayText(i)}</td>${reviewCell(i,editable,true)}</tr>`).join('')}</tbody></table></div>
       ${editable?chooseDefaults(items):''}<small role="status"></small></div>`
  return `<div id="products"><b>요청 제품　<span>${items.length}</span></b>
    ${editable&&items.length?'<small class="note">제품명을 눌러 사양을 확인하세요. 검토 결과를 저장한 뒤 견적의뢰를 하면 사양이 확정됩니다.</small>':''}
    <div class="itemTable"><table><thead><tr><th>선택</th><th>제품명</th><th>구분</th><th>제품 크기</th><th>ARRAY</th>${combined?'<th>KIT 사이즈 (mm)</th>':''}<th>분석 검토</th><th>관리</th></tr></thead>
    <tbody>${items.map(i=>{
      return `<tr>${pickCell(i)}<td class="name"><button type="button" class="textButton" data-open="${i.id}">${safe(i.name)}</button></td>
        <td>${i.type}</td><td>${products.sizeText(i)}${i.thickness?` · 두께 ${safe(i.thickness)} mm`:''}</td><td>${kits.arrayText(i)}</td>${kitCell(i)}${reviewCell(i,editable)}
        <td><button type="button" class="copy" data-copy="${i.id}">복사</button>
          <button type="button" class="remove" data-remove="${i.id}">삭제</button></td></tr>`
    }).join('')||'<tr><td colspan="7">[제품 찾기]로 등록된 제품을 넣거나 새 제품을 등록해 주세요.</td></tr>'}</tbody></table></div>
    <div class="tableActions"><button type="button" class="findItem">제품 찾기</button><button type="button" class="newProduct">＋ 제품 등록</button>
      <button type="button" class="combine" disabled title="제품을 2개 이상 선택해 주세요.">조합하기</button></div>
    ${editable?chooseDefaults(items):''}<small role="status"></small></div>`
}
// 제품 창을 연다. 왼쪽에 원본 메일과 추가 자료로 이은 메일을 보인다.
const openEditor=(request,options={})=>products.openEditor({request,...options,key:'quote/'+request.qid,
  mails:[...request.direct?[]:[{id:request.id,tag:'원본 메일'}],...mailsOf(request.qid).filter(l=>!l.original).map(l=>({id:l.mid,tag:'연결 메일'}))]})
function bindItems(request){
  const quote=request.qid
  const panel=host.querySelector('#products')
  if(!can('products'))panel.querySelectorAll('.newProduct,.copy').forEach(el=>el.disabled=true)
  if(!can('quotes')||!['접수','분석 중'].includes(request.status))panel.querySelectorAll('input,select,button:not([data-open])').forEach(el=>el.disabled=true)
  async function save(data,message,{url='./quote-items',saved}={}){
    const redraw=redrawHere(),keepSent=saved&&sentDrafts(panel,saved)
    const buttons=[...panel.querySelectorAll('button:enabled, .review select, .review input')]
    if(issue&&!issue.disabled)buttons.push(issue)
    buttons.forEach(b=>b.disabled=true)
    try{
      const result=await fetch(url,{method:'POST',body:JSON.stringify({quote,...data})})
      if(!result.ok){
        const why=await reason(result,'제품 정보를 확인해 주세요.')
        if(result.status===409&&url==='./quote-review')await redraw().catch(()=>{})
        return alert(why)
      }
      if(panel.isConnected&&location.hash===shownHash())keepSent?.()
      if(!await redraw())return
      const status=host.querySelector('#products [role="status"]')
      if(status)status.textContent=message
    }catch(error){
      if(error.saved&&panel.isConnected&&url==='./quote-review'){
        const status=panel.querySelector('[role=status]')
        const retry=document.createElement('button')
        retry.type='button'
        retry.textContent='다시 불러오기'
        retry.onclick=async()=>{
          retry.disabled=true
          try{await redrawHere()()}catch{retry.disabled=false}
        }
        status.textContent=error.saved
        status.after(retry)
      }else alert(error.saved||'서버 연결을 확인하고 새로고침해 주세요.')
    }finally{
      buttons.forEach(b=>b.disabled=false)
      if(panel.isConnected)syncIssue()
    }
  }
  const saveCombo=(data,message)=>save(data,message,{url:'./quote-combos',saved:data.combo?`combo/${data.combo}/`:'pick/'})
  const issue=host.querySelector('#issue')
  panel.querySelectorAll('[data-default-item]').forEach(choice=>choice.onchange=syncIssue)
  function syncIssue(){
    if(issue)issue.disabled=!!host.querySelector('#remainingReview')||!!panel.querySelector('.review button:enabled, [data-default-item]:invalid')
  }
  syncIssue()
  for(const item of targets(request)){
    const select=panel.querySelector(`[data-review="${item.id}"]`)
    if(!select)continue
    const cell=select.closest('td'),update=cell.querySelector('[data-update-product]'),button=cell.querySelector('button')
    function sync(){
      if(update){
        update.parentElement.hidden=select.value!=='완료'
        if(select.value!=='완료')update.checked=false
      }else cell.querySelector('[data-auto-update]').hidden=select.value==='승계'
      const inherit=select.value==='승계'
      const edited=changed(select)||update&&changed(update)||inherit&&proofChanged(item)
      button.disabled=!edited||inherit&&!item.available_source
      syncIssue()
    }
    cell.onchange=sync
    sync()
    button.onclick=()=>{
      const data={item:item.id,version:request.review_version??item.review_version,decision:select.value,update_product:!!update?.checked}
      if(data.decision==='승계')data.source=item.available_source
      save(data,'검토 결과를 저장했습니다.',{url:'./quote-review',saved:`review/${item.id}/`})
    }
  }
  if(request.reanalysis){
    panel.onclick=event=>{
      const id=Number(event.target.dataset.open)
      if(id)openEditor(request,{item:targets(request).find(i=>i.id===id)})
    }
    return
  }
  kits.bindCombos(panel,request,saveCombo)
  panel.querySelector('.findItem').onclick=()=>products.find(screen(request))
  panel.querySelector('.newProduct').onclick=()=>openEditor(request)
  panel.onclick=e=>{
    const {open,copy}=e.target.dataset
    if(open||copy)openEditor(request,{copy:!!copy,
      item:data.find(i=>i.id===Number(open||copy))})
    if(e.target.dataset.remove && confirm('이 견적요청에서 아이템을 삭제할까요?'))save({action:'remove',item:Number(e.target.dataset.remove)},'아이템을 삭제했습니다.')
    if(e.target.dataset.release)saveCombo({action:'release',combo:Number(e.target.dataset.release)},'조합을 해제했습니다.')
  }
}
// 제품 찾기가 제품을 넣을 견적요청이다. 발주 화면도 같은 이름의 함수를 넘긴다. add는 넣지 못한 까닭을 돌려준다.
const screen=(request,opened=location.hash)=>({place:'요청',quote:request.qid,customer_id:request.customer_id,
  used:()=>new Set(itemsOf(request.qid).map(i=>i.product_id)),
  variant:variant=>openEditor(request,{variant}),
  create:name=>openEditor(request,{name}),
  // 닫혔다는 신호는 늦게 올 수 있다. 그사이 다른 화면으로 옮겼거나 다른 칸을 눌렀으면 초점을 빼앗지 않는다.
  onClose(){
    if(location.hash!==opened||shownHash()!==opened||document.activeElement.matches('input,select,textarea'))return
    host.querySelector('#products .findItem')?.focus({preventScroll:true})
  },
  async add(p,array){
    const redraw=redrawHere()
    const result=await fetch('./quote-items',{method:'POST',body:JSON.stringify({quote:request.qid,action:'add',product:p.id,...array})})
    if(!result.ok)return reason(result,'제품을 추가하지 못했습니다. 새로고침해 확인해 주세요.')
    await redraw()
  }})
// 받은 메일을 견적요청으로 접수한다. contact면 보낸 사람을 고객사의 담당자로 함께 저장하고, person은 고른 담당자다. 떠난 뒤에 접수됐으면 알린다.
// 다른 사람이 먼저 접수했거나 이어 거절됐으면(409) true를 돌려준다.
async function register(mid,customerId,contact,person){
  const redraw=redrawHere()
  try{
    const response=await fetch('./quotes',{method:'POST',body:JSON.stringify({id:mid,customer:customerId,contact,contact_id:person})})
    if(!response.ok){
      alert(await reason(response,'변경하지 못했습니다. 연결 상태를 확인하세요.'))
      return response.status===409
    }
    if(!await redraw())alert(madeNote('quotes',mid))
  }catch(error){alert(error.saved?madeNote('quotes',mid):'제품 분석 목록을 새로고침해 등록 여부를 확인해 주세요.')}
}
function renderList(){
  host.innerHTML='<h1>제품 분석 목록</h1><div id="list"></div>'
  searchList(host.querySelector('#list'),{page:'quotes',name:'견적요청이나 발주',hint:'요청 번호, 고객사, 제목, 견적·발주, 제품명, 업무 메모',list:lines(),
    texts:r=>[number(r),r.legacy_number,r.customer,customers.get(r.customer_id)?.name,r.title,r.source,r.memo,...r.names],states:['접수','분석 중','견적 대기','작성 중','발행 완료','발송 완료','취소'],stateOf:r=>r.status,
    draw:found=>`<section>${drawTable(found,true)}</section>`,
    none:'<section><center>아직 등록된 견적요청이 없습니다.<p><a href="#mail">메일에서 등록하기 →</a></p></center></section>'})
}
function render(id){
  if(!id)return renderList()
  if(/^o\d+$/.test(id))return analysis.render(Number(id.slice(1)))
  const m=analysisRequests().find(r=>r.qid==id)
  if(!m){location.hash='quotes';return}
  const previous=m.direct?null:memoOf('quote',m.qid),restore=keepDrafts(),previousMails=host.querySelector(`#linkedMails[data-quote="${m.qid}"]`)
  const linkable=(can('quotes')||can('estimates'))&&m.status!=='취소'
  host.innerHTML=`<h1>제품 분석 상세</h1><section class="detail">${backLink('quotes')}<h2>${number(m)}　${stateControl(m)}</h2>${m.legacy_number?`<small>이전 번호　${safe(m.legacy_number)}</small>`:''}<small>등록　${m.created}</small>${partyPanel(m.party,linkable)}${m.direct?'':memoPanel('quote',m.qid,m)}${itemPanel(m)}${estimateLinks(m,handoffState(targets(m)))}${m.direct?'':`<div class="linked letters"><div>${letterEntry(m,'원본 메일')}${m.contact_id?`<small>담당자　${safe(customers.contact(m.contact_id)?.name||'이름 없음')}</small>`:''}</div></div>`}
    <div id="related">${mailPanel(linkable)}</div></section>`
  // 원본 메일은 위에 따로 있으므로 추가 자료로 이은 메일만 넣는다.
  bindMails({id:m.qid,original:m.id,mails:mailsOf(m.qid).filter(l=>!l.original)},linkable,'estimate',{previous:previousMails})
  host.querySelector('#linkedMails').dataset.quote=m.qid
  if(!m.direct)keepLetters(host.querySelector('.linked'),'quote/'+m.qid)
  if(m.direct)setUnsaved(()=>false)
  else setUnsaved(bindMemo('quote',m.qid,()=>getRows().find(r=>r.qid===m.qid),previous))
  bindItems(m)
  bindParty('quote',m.qid,()=>m.quote_version,m.party)
  restore()
  const issue=host.querySelector('#issue'),version=m.review_version??itemsOf(m.qid)[0]?.review_version
  if(issue)issue.onclick=()=>{
    if(host.querySelector('.review button:enabled'))return alert('품목 검토를 먼저 저장해 주세요.')
    if(typed())return alert('조합의 KIT 사이즈를 먼저 저장해 주세요.')
    if(unsaved())return alert('업무 메모를 먼저 저장해 주세요.')
    const choices=[...host.querySelectorAll('#products [data-default-item]')]
    if(choices.some(input=>!input.checkValidity()))return alert('제품별 기본 사양을 선택해 주세요.')
    issueEstimate(m.qid,version,issue,choices)
  }
}
return {replace:items=>{data=items},items:()=>data,list:requests,lines,table,render,menu,showReason,register,screen,typed}
}
