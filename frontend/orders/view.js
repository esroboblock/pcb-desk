import {quoteRequest} from '../common/api.js'
// 수주 목록과 발주 모델을 적는 화면. 모델의 사양(spec)은 제품과 같은 이름의 값이라 제품 창과 사양 표를 그대로 쓴다.
import {hashQuery} from '../common/navigation.js'

const productKeys=['name','note','material','layers','thickness','cu_inner','cu_outer','psr_top','psr_bottom','silk_top','silk_bottom','finish','width','height',
  'drill_holes','min_drill','min_line','min_gap','vcut','via']
export const setKeys=['array_none','array_cols','array_rows','kit_width','kit_height']
export function createOrdersView({host:app,finder,cancelDialog,safe,can,customers,products,estimates,getSpecs,getRows,getMessages,searchList,hasWords,having,backLink,number,stateBadge,partyPanel,bindParty,
  memoPanel,bindMemo,memoOf,mailPanel,bindMails,pickMails,askUnread,registered,openFinder,foundLimit,moreFound,reason,refocus,redrawHere,reread,openSaved,tell,unsaved,setUnsaved}){
let orders=[]
function replace(catalog){
  // 가격 행 한 개가 여러 수주 모델을 공통 출처로 가질 수 있다.
  const made=new Map()
  for(const e of estimates.all())if(e.status!=='취소'){
    const ids=new Set((e.sheet?.rows||[]).map(row=>row.order_model).filter(Boolean))
    for(const id of estimates.orderSources(e).keys())ids.add(id)
    for(const id of ids){
      if(!made.has(id))made.set(id,[])
      made.get(id).push(e)
    }
  }
  orders=catalog.orders.map(data=>{
    const o={...data,customer:data.party.customer,mails:catalog.order_mails.filter(l=>l.order_id===data.id)}
    o.models=catalog.order_models.filter(m=>m.order_id===o.id).map(m=>({...m,order:o,made:made.get(m.id)||[]}))
    return o
  })
}
const modelBadge=m=>m.status==='취소'?cancelDialog.reasonButton('model',m.id,m.spec.name,stateBadge(m)):stateBadge(m)
const modelControl=m=>!can('orders')?modelBadge(m):`<span class="state">${modelBadge(m)}<button type="button" class="more" data-model="${m.id}" aria-haspopup="menu" aria-label="${safe(m.spec.name)} 상태 변경">…</button></span>`
// 대기인 모델만 투입할 수 있다. 분석 중인 모델은 제품 분석에서 마쳐야 대기가 된다.
const modelMenu={분석:[['취소','취소']],대기:[['투입','투입'],['취소','취소']],투입:[['대기로 되돌리기','대기']],취소:[['재개','대기']]}
// 상태 메뉴에 넣을 이름과 할 일이다.
function menu(id){
  const m=findModel(id)
  return modelMenu[m.status].map(([label,status])=>[label,()=>{
    if(unsaved()&&!confirm('저장하지 않은 내용은 사라집니다. 계속할까요?'))return
    if(status==='취소')cancelDialog.ask({title:'모델 취소',name:m.spec.name,send:why=>changeModel(m,status,why),unsure:'새로고침해 모델의 상태를 확인해 주세요.'})
    else changeModel(m,status).then(message=>message&&alert(message),error=>alert(error.saved||'새로고침해 모델의 상태를 확인해 주세요.'))
  }])
}
// 바꾸지 못했으면 그 까닭을 돌려준다.
async function changeModel(m,status,why=''){
  const redraw=redrawHere()
  const result=await fetch('./order-status',{method:'POST',body:JSON.stringify({model:m.id,version:m.order.version,status,reason:why})})
  if(!result.ok)return reason(result,'상태를 바꾸지 못했습니다. 새로고침해 확인해 주세요.')
  if(await redraw())refocus(`[data-model="${m.id}"]`)
}
function showReason(id){
  const m=findModel(id)
  cancelDialog.show(m.spec.name,m.cancel_reason)
}
const modelStates=['분석','대기','투입','취소']
// 투입하거나 취소하기 전의 모델만 고치거나 뺄 수 있다.
const editable=line=>['분석','대기'].includes(line.status)
const orderNo=o=>o.number||'번호 없음'
const modelCounts=models=>modelStates.flatMap(status=>{
  const n=models.filter(m=>m.status===status).length
  return n?[`<em class="${{분석:'drafting',투입:'working',취소:'canceled'}[status]||''}">${status} ${n}</em>`]:[]
}).join(' ')
const orderLine=(o,models=o.models,about=' · '+safe(o.customer))=>`<div><a href="#orders/${o.id}">${orderNo(o)}${about} ↗</a> ${modelCounts(models)}</div>`
const findModel=id=>orders.flatMap(o=>o.models).find(m=>m.id===Number(id))
const quantityText=n=>n===null?'미정':n.toLocaleString('ko-KR')
// 제품 창의 입력을 저장할 때와 같은 모양으로 바꾼다.
function toSpec(data){
  const spec=Object.fromEntries([...productKeys,...setKeys].map(key=>[key,typeof data[key]==='string'?data[key].trim()||null:data[key]??null]))
  for(const key of ['cu_inner','cu_outer'])spec[key]=spec[key]?.replace(/\s*oz$/i,'')||null
  spec.array_none=!!spec.array_none
  return spec
}
const specButton=(spec,open=false)=>`<button type="button" class="specToggle" aria-expanded="${open}">${products.facts(spec)||'미입력'}</button>`
const specRow=(cells,detail)=>`<tr class="specRow"><td colspan="${cells}"><div class="specs">${detail}</div></td></tr>`
// 모델을 불러온 견적서와 이 모델로 만든 견적서다. 만든 견적서(made)는 견적서의 줄이 기억하는 모델 번호로 찾는다.
const estimatesOf=(m,except)=>[...new Set([estimates.all().find(e=>e.id===m.estimate_id),...m.made||[]])]
  .filter(e=>e&&e.status!=='취소'&&e.id!==except)
function confirmQuoted(models,current){
  const quoted=models.flatMap(m=>{
    const numbers=estimatesOf(m,current).map(estimates.number)
    return numbers.length?[`${m.spec.name} · ${numbers.join(', ')}`]:[]
  })
  return !quoted.length||confirm(`이미 견적서가 있는 모델이 있습니다.\n${quoted.join('\n')}\n\n${current?'이 견적서에도 넣을까요?':'견적서를 새로 만들까요?'}`)
}
// 넘긴 모델로 견적서 하나를 만든다. 견적서는 그때의 사양을 옮겨 적으므로 분석 중인 모델과 취소한 모델은 빼고, 먼저 알린다.
// 만드는 동안 단추를 잠그고(lock), 만들었는데 열지 못했으면 하나 더 만들지 않게 잠근 채로 둔다.
async function makeEstimate(models,lock){
  const ready=models.filter(quotable)
  const left=[['분석 중','분석'],['취소','취소']].map(([name,state])=>[name,models.filter(m=>m.status===state).length]).filter(([,count])=>count).map(([name,count])=>`${name} ${count}개`).join(', ')
  if(!ready.length)return alert(`견적서에 넣을 모델이 없습니다.${left&&` (${left})`}`)
  if(left&&!confirm(`모델 ${ready.length}개로 견적서를 만듭니다.\n빠지는 모델: ${left}\n\n만들까요?`))return
  if(!confirmQuoted(ready))return
  const redraw=redrawHere()
  let made=false
  lock(true)
  try{
    const result=await fetch('./estimates',{method:'POST',body:JSON.stringify({order_models:ready.map(m=>m.id)})})
    if(!result.ok)return alert(await reason(result,'견적서를 만들지 못했습니다. 새로고침해 확인해 주세요.'))
    await openSaved(result,redraw)
  }catch(error){
    made=!!error.saved
    alert(error.saved||'견적서 목록을 새로고침해 생성 여부를 확인해 주세요.')
  }finally{lock(made)}
}
// 발주와 이어진 견적서와 [견적서 작성]. 발주 상세와 제품 분석 상세 아래에 둔다.
const quotable=m=>!['분석','취소'].includes(m.status)
function estimatePanel(o){
  const linked=[...new Set(o.models.flatMap(m=>estimatesOf(m)))],ready=o.models.some(quotable)
  return `<footer class="orderEstimates"><b>견적서 <span>${linked.length}</span></b>
    ${linked.map(e=>`<span class="state"><a href="#quote/${e.id}">${estimates.number(e)} →</a>${stateBadge(e)}</span>`).join('')}
    ${!can('estimates')?'':`${ready?'':`<small>${o.models.some(m=>m.status==='분석')?'제품 분석을 마치면 견적서를 만들 수 있습니다.':'견적서에 넣을 모델이 없습니다.'}</small>`}
      <button type="button" id="quoteOrder" ${ready?'':'disabled'}>견적서 작성</button>`}</footer>`
}
// check는 먼저 저장할 것이 있으면 그 까닭을 돌려준다.
function bindEstimates(o,check){
  const button=app.querySelector('#quoteOrder')
  if(button)button.onclick=()=>{
    const message=check()
    if(message)return alert(message)
    makeEstimate(o.models,on=>{button.disabled=on})
  }
}
const ordersOf=e=>orders.flatMap(o=>{
  const models=o.models.filter(m=>estimatesOf(m).some(other=>other.id===e.id))
  return models.length?[[o,models]]:[]
})
const quoteAmount=value=>value==null?'미입력':BigInt(value).toLocaleString('ko-KR')
function priceText(line){
  return `${line.position}번 줄${line.combo_id?' · 조합 공통가':''} · ${quoteAmount(line.quantity)} ${line.unit} × ${line.price==null?'단가 미입력':quoteAmount(line.price)+'원'}`
}
function sourceLink(model){
  const links=[]
  for(const e of estimatesOf(model)){
    const from=e.id===model.estimate_id,revision=from?model.revision:null
    const base='#quote/'+e.id+(revision?'/'+revision:''),name='견적서 '+safe(estimates.number(e))+estimates.revisionName(revision)
    if(from&&model.price_id&&model.price_line){
      links.push(`<a data-price-link href="${base}?price=${model.price_id}&item=${model.quote_item_id}">${name} · ${priceText(model.price_line)} ↗</a>`)
    }else if(from){
      links.push(`<a href="${base}">${name} ↗</a>${revision?' <small>가격 줄 확인 필요</small>':''}`)
    }
    const origins=estimates.orderSources(e).get(model.id)||[]
    for(const {price,revision:rev} of origins){
      const label=rev?'이전 R'+rev:'현재'
      links.push(`<a data-price-link href="#quote/${e.id}${rev?'/'+rev:''}?price=${price.id}">작성 견적 ${safe(estimates.number(e))} · ${label} · ${priceText(price)} ↗</a>`)
    }
    if(!from&&!origins.length)
      links.push(`<a href="${base}">${name} ↗</a>`)
  }
  return links.join('　')
}
// 한 품목을 수량별로 견적했으면 그중 실제 근거가 될 한 줄을 담당자가 고른다.
function priceOptions(models){
  const groups=new Map(),lines=[]
  for(const model of models){
    if(!model.quote_item_id||!model.price_id||!model.price_line){
      lines.push(model)
      continue
    }
    const key=model.quote_item_id
    if(!groups.has(key)){
      const group={...model,choices:[]}
      groups.set(key,group)
      lines.push(group)
    }
    groups.get(key).choices.push(model)
  }
  return lines.map(line=>{
    if(!line.choices)return line
    if(line.choices.length===1)return line.choices[0]
    // 고르기 전에는 첫 수량이나 임의의 가격을 저장할 수 없다.
    return {...line,quantity:null,price_id:null,price_line:null}
  })
}
function priceChoice(line,name){
  if(!line.choices)return ''
  return `<select data-price-choice aria-label="${name} 견적 가격" required>
    <option value="" disabled ${line.price_id?'':'selected'}>견적 가격 선택</option>
    ${line.choices.map(row=>`<option value="${row.price_id}" ${line.price_id===row.price_id?'selected':''}>${priceText(row.price_line)}</option>`).join('')}
  </select>`
}
function analysisChoice(line,name){
  if(line.analysis==='분석')return '<small>분석을 마치면 대기로 이동</small>'
  if(!line.product_id)return '<small>제품 미등록 · 최초 분석 필수</small>'
  if(line.type==='신규')return '<small>완료한 분석과 사양이 같으면 결과 승계</small>'
  const needed=line.analysis_required===true
  return `<select name="analysis_required" aria-label="${name} 재분석">
    <option value="no" ${needed?'':'selected'}>재분석 불필요 · 대기</option><option value="yes" ${needed?'selected':''}>재분석 필요 · 분석</option></select>`
}
const modelTexts=({spec,order,...m})=>[spec.name,order.number,getSpecs().get(m.sheet_id)?.number,m.type,spec.material,spec.layers&&spec.layers+'층',spec.thickness&&spec.thickness+' mm',
  spec.finish,spec.width&&products.sizeText(spec),spec.note,order.memo]
// 완료한 리비전이 있는 견적서만 발주로 불러온다. 새 리비전을 작성하는 중이어도 된다. 이전 키트 견적서는 완료가 없으므로 취소하지 않았으면 된다.
const orderable=e=>e.status!=='취소'&&(!e.sheet||e.revisions.length>0)
// 사양을 누르면 그 줄 아래를 펼치거나 접고, 펼쳤는지 돌려준다.
function toggleSpec(button,detail){
  const row=button.closest('tr'),open=button.getAttribute('aria-expanded')!=='true'
  button.setAttribute('aria-expanded',open)
  if(open)row.insertAdjacentHTML('afterend',specRow(row.cells.length,detail))
  else row.nextElementSibling.remove()
  return open
}

function renderOrders(id){
  if(id==='new'&&can('orders'))return renderOrder()
  const order=id&&orders.find(o=>o.id===Number(id))
  if(order)return renderOrder(order)
  if(id){location.hash='orders';return}
  const chosen=new Set()
  const models=orders.flatMap(o=>o.models),empty=orders.filter(o=>!o.models.length),titles=new Map(getMessages().map(m=>[m.id,m.title]))
  app.innerHTML=`<div class="productTitle"><h1>수주 목록 <span>${models.length}</span></h1><div><button type="button" class="quiet" id="quoteModels" title="고른 모델의 사양과 수량으로 견적서를 만듭니다." disabled>견적서 작성</button>
      <button type="button" id="newOrder">＋ 발주 모델 추가</button></div></div>
    ${empty.length?`<p class="note">모델을 적지 않은 이전 발주가 ${empty.length}건 있습니다.　${empty.map(o=>
      `<a href="#orders/${o.id}">${o.number||safe(titles.get(o.mails[0]?.mid)||'번호 없음')} · ${safe(o.customer)}</a>`).join('　')}</p>`:''}<div id="list"></div>`
  const newOrder=app.querySelector('#newOrder'),quoteModels=app.querySelector('#quoteModels')
  newOrder.disabled=!can('orders')
  newOrder.onclick=()=>{location.hash='orders/new'}
  const host=app.querySelector('#list')
  searchList(host,{page:'orders',name:'모델',hint:'모델명, 고객사, 발주 번호, 사양, 메모, 메일 제목',list:models,
    texts:m=>[...modelTexts(m),m.order.customer,customers.get(m.order.customer_id).name,...m.order.mails.map(l=>titles.get(l.mid))],
    states:modelStates,stateOf:m=>m.status,
    none:!can('orders')?'<section>아직 올린 발주 모델이 없습니다.</section>':'<section><center>아직 올린 발주 모델이 없습니다.<p><a href="#orders/new">발주 모델 추가하기 →</a></p></center></section>',
    draw:found=>`<section><table class="models"><tr><th class="pick"><input type="checkbox" ${can('estimates')?'':'disabled'} aria-label="보이는 모델 모두 고르기" ${found.every(m=>chosen.has(m.id))?'checked':''}></th><th>모델</th><th>구분</th><th>사양</th><th>수량</th><th>등록일</th><th>상태</th></tr>
      ${found.map(m=>`<tr data-id="${m.id}"><td class="pick"><input type="checkbox" ${can('estimates')?'':'disabled'} value="${m.id}" aria-label="${safe(m.spec.name)} 고르기" ${chosen.has(m.id)?'checked':''}></td><td class="name"><a href="#orders/${m.order.id}">${safe(m.spec.name)}</a><small>${customers.link(m.order.customer_id,m.order.customer)}</small></td>
        <td>${m.type}</td><td>${specButton(m.spec)}</td><td>${quantityText(m.quantity)}</td><td>${m.created.slice(0,10)}</td><td>${modelControl(m)}</td></tr>`).join('')}</table></section>`})
  const boxes=()=>[...host.querySelectorAll('.pick input[value]')]
  // 견적서를 만드는 중이거나 만들고 열지 못했다. 그동안 다른 모델을 골라도 단추를 다시 켜지 않는다.
  let locked=false
  function choose(){
    const all=host.querySelector('th input')
    if(all)all.checked=boxes().every(box=>box.checked)
    quoteModels.disabled=locked||!can('estimates')||!chosen.size
    quoteModels.textContent=chosen.size?`견적서 작성 (${chosen.size})`:'견적서 작성'
  }
  host.onchange=event=>{
    const box=event.target
    if(!box.closest('.pick'))return
    for(const one of box.closest('th')?boxes():[box]){
      one.checked=box.checked
      chosen[box.checked?'add':'delete'](Number(one.value))
    }
    choose()
  }
  quoteModels.onclick=()=>{
    if(locked)return
    makeEstimate([...chosen].map(findModel).filter(Boolean),on=>{
      locked=on
      choose()
    })
  }
  host.onclick=event=>{
    const button=event.target.closest('.specToggle')
    if(!button)return
    const m=findModel(button.closest('tr').dataset.id)
    toggleSpec(button,`${products.specTable(m.spec)}<h4>발주</h4><dl><div><dt>발주 번호</dt><dd><a href="#orders/${m.order.id}">${orderNo(m.order)}</a></dd></div>
      <div><dt>납기</dt><dd>${m.due_date||'미정'}</dd></div><div><dt>견적서</dt><dd>${sourceLink(m)||'없음'}</dd></div>
      ${m.sheet_id?`<div><dt>사양서</dt><dd>${getSpecs().link(m.sheet_id)}</dd></div>`:''}
      ${m.cancel_reason?`<div><dt>취소 사유</dt><dd>${safe(m.cancel_reason)}</dd></div>`:''}</dl>`)
  }
}

// o가 없으면 새 발주다. 올리거나 저장하기 전에는 적은 값을 이 화면에만 둔다.
function renderOrder(o){
  const query=hashQuery(),from=o?null:getRows().find(r=>r.id===Number(query.get('mail')))
  const first=o?null:estimates.all().find(e=>e.id===Number(query.get('quote')))
  const received=from?orders.filter(o=>o.mails.some(l=>l.mid===from.id)):[]
  let owner=o?o.customer_id:customers.get(first?.customer_id||Number(query.get('customer'))||from?.customer_id)?.id
  let lines=(o?.models||[]).map(m=>({...m}))
  let notices=[]
  const mails=new Map(from?[[from.id,'']]:[])
  const analyzing=o?o.models.filter(m=>m.status==='분석').length:0
  // 모델을 저장하거나 상태를 바꿔 다시 그려도 저장하지 않은 업무 메모와 메일 메모는 옮긴다.
  // 제품 분석에도 같은 메모 칸이 있다. 그 화면에서 적다가 버린 메모는 옮기지 않는다.
  const previousMemo=o&&app.querySelector('#orderForm')&&memoOf('order',o.id),previousMails=previousMemo&&app.querySelector('#linkedMails')
  app.innerHTML=`<h1>${o?'발주 상세':'발주 모델 추가'}</h1><section class="detail">${backLink('orders')}
    ${o?`<div><h2>${orderNo(o)}　${customers.link(o.customer_id,o.customer)}</h2><small>받은 날　${o.created}</small></div>`:'<div id="orderOwner"></div>'}
    ${o&&!can('orders')?'':'<div class="contactPick" hidden></div>'}${o?partyPanel(o.party,can('orders')):''}${o?'':'<div class="contactSave" hidden></div>'}
    ${received.length?`<div class="note">이 메일로 이미 올린 발주가 있습니다. 모델을 더하려면 그 발주를 열어 주세요.${received.map(o=>orderLine(o)).join('')}</div>`:''}
    ${memoPanel('order',o?.id||'new',o||{memo:''},!!o)}
    <div id="products"><b>발주 모델　<span></span></b>
      ${analyzing?`<small class="note">분석 중인 모델 ${analyzing}개는 제품 분석을 마치면 대기가 됩니다.　<a href="#quotes/o${o.id}">제품 분석 ↗</a></small>`:''}
      <form id="orderForm"><div class="itemTable"><table class="models"><thead><tr><th>모델</th><th>구분</th><th>사양</th><th>수량</th><th>납기</th>${o?'<th>상태</th>':''}<th>관리</th></tr></thead><tbody></tbody></table></div>
        <div id="orderNotes"></div>
        <div class="tableActions"><button type="button" class="findItem">제품 찾기</button><button type="button" class="quiet" id="findEstimate">견적서 불러오기</button><button type="button" class="newProduct">＋ 제품 등록</button></div>
        <footer><small role="status"></small><button>${o?'저장':'수주 대기로 올리기'}</button></footer></form></div>
    ${o?estimatePanel(o):''}
    <div id="related">${mailPanel(can('orders'))}</div></section>`
  const form=app.querySelector('#orderForm'),body=form.querySelector('tbody'),status=form.querySelector('[role=status]'),submit=form.querySelector('footer button')
  const memo=app.querySelector('#memoText'),host=app.querySelector('#orderOwner')
  // 메일에서 왔으면 보낸 주소를 고객사의 담당자로 저장할지 고른다. 그 메일을 빼면 묻지 않는다.
  const contact=from&&customers.contactChoice(app.querySelector('.contactSave'),from,query.has('contact')?query.get('contact')==='1':undefined)
  const drawContact=()=>contact?.show(can('orders')&&mails.has(from.id)?owner:undefined,!!person.value())
  // 올리기 전에는 여기에만 두고, 올린 발주에서는 고르는 대로 저장한다.
  const pick=app.querySelector('.contactPick'),person=pick&&customers.contactPicker(pick,o?{given:o.contact_id||0,changed:()=>saveContact(),blocked:()=>unsavedNote()}:
    {mail:from,given:query.has('person')?Number(query.get('person')):undefined,changed:drawContact})
  const open=()=>lines.filter(editable)
  function toModel({id,product_id,type,spec,quantity,due_date,initial,copy,estimate_id,revision,quote_item_id,price_id,analysis_required}){
    const model={id,product:product_id,type,spec,quantity,due_date,initial,copy,estimate:estimate_id,revision,quote_item_id,price_id}
    if(product_id&&type!=='신규'&&analysis_required!==undefined)model.analysis_required=analysis_required
    return model
  }
  const content=()=>JSON.stringify([owner,o?'':[memo.value,person.touched()],o?[]:[...mails],open().map(toModel)])
  let saved=content(),sent,made=false
  const dirty=()=>content()!==saved
  const cells=o?7:6
  const detail=line=>products.specTable(line.spec)+(line.cancel_reason?`<h4>취소 사유</h4><p>${safe(line.cancel_reason)}</p>`:'')
  function draw(){
    app.querySelector('#products>b span').textContent=lines.length
    body.innerHTML=lines.map((line,i)=>{
      const fixed=!can('orders')||!editable(line),name=safe(line.spec.name||'모델명 없음'),source=[sourceLink(line),getSpecs().link(line.sheet_id)].filter(Boolean).join('　')
      return `<tr data-line="${i}"><td class="name"><button type="button" class="textButton" data-act="open">${name}</button>${!can('products')&&!line.product_id?'<small>제품 미연결</small>':''}${source?`<small>${source}</small>`:''}${priceChoice(line,name)}${fixed?'':analysisChoice(line,name)}</td>
        <td>${line.type}</td><td>${specButton(line.spec,!!line.open)}</td>
        <td>${fixed?quantityText(line.quantity):`<input type="number" name="quantity" min="1" max="9007199254740991" required aria-label="${name} 수량" value="${line.quantity??''}">`}</td>
        <td>${fixed?line.due_date||'미정':`<input type="date" name="due_date" max="9999-12-31" aria-label="${name} 납기" value="${line.due_date||''}">`}</td>
        ${o?`<td>${line.id?modelControl(line):'<small>저장 전</small>'}</td>`:''}
        <td><button type="button" class="copy" data-act="copy" ${can('orders')&&can('products')?'':'disabled'}>복사</button>${fixed?'':' <button type="button" class="remove" data-act="remove">삭제</button>'}</td></tr>${line.open?specRow(cells,detail(line)):''}`
    }).join('')||`<tr><td colspan="${cells}">${owner?'[제품 찾기]로 등록된 제품을 넣거나 새 제품을 등록해 주세요.':'고객사를 고르면 모델을 추가할 수 있습니다.'}</td></tr>`
    form.querySelector('#orderNotes').innerHTML=notices.length?`<div class="note">${notices.map(note=>`<div>${safe(note)}</div>`).join('')}</div>`:''
    form.querySelectorAll('.tableActions button').forEach(button=>button.disabled=!owner||!can('orders')||button.matches('.newProduct')&&!can('products'))
    update()
  }
  function update(){
    const needsProduct=!can('products')&&open().some(line=>!line.product_id)
    const needPrice=lines.some(line=>line.choices&&!line.price_id)
    submit.disabled=made||!can('orders')||needsProduct||needPrice||(o?!dirty():!owner||!lines.length)
    status.textContent=needPrice?'각 품목에서 발주 기준이 되는 견적 가격을 골라 주세요.':needsProduct?'제품 등록 권한이 없습니다. 제품이 연결되지 않은 모델을 빼고 저장해 주세요.':o&&dirty()?'저장되지 않은 변경사항이 있습니다.':''
  }
  function push(...added){
    lines.push(...added.map(line=>({product_id:null,quantity:null,due_date:null,status:'대기',estimate_id:null,revision:null,analysis_required:false,...line,initial:line.product_id?line.spec:undefined})))
    draw()
  }
  // 견적서의 가격 후보를 넣는다. 리비전이 없으면 서버가 고른다. 넣지 못하면 그 까닭을 돌려준다.
  async function bring(e,revision){
    const result=await fetch(`./estimate-models/${e.id}${revision?'?revision='+revision:''}`)
    if(!result.ok)return reason(result,'견적서를 불러오지 못했습니다. 새로고침해 확인해 주세요.',true)
    const read=await result.json()
    if(!form.isConnected||owner!==e.customer_id)return
    // 저장을 보낸 뒤에 넣은 줄은 화면을 다시 그리면서 사라진다.
    if(form.inert)return alert('저장하는 중이라 견적서의 모델을 넣지 않았습니다. 저장이 끝난 뒤 다시 불러와 주세요.')
    notices.push(...read.notices.map(note=>`${estimates.number(e)}　${note}`))
    push(...priceOptions(read.models))
  }
  function findEstimates(){
    const list=estimates.all().filter(e=>e.customer_id===owner&&orderable(e))
    const finding=openFinder('견적서 불러오기','견적서 번호, 건명, 모델명',words=>{
      const hits=list.filter(e=>hasWords(words,[estimates.number(e),...estimates.modelsOf(e)]))
      return hits.slice(0,foundLimit).map(e=>{
        const used=ordersOf(e).map(([o])=>orderNo(o))
        return `<div class="hit"><div><b>${safe(estimates.number(e))}　${safe(estimates.subject(e))}</b><small>${[e.status,e.created.slice(0,10),estimates.itemCount(e),
          e.request&&'견적요청 '+safe(number(e.request))].filter(Boolean).join(' · ')}</small>${used.length?`<small>이어진 발주　${used.join(', ')}</small>`:''}
          ${e.revisions.length>1?`<select aria-label="${safe(estimates.number(e))} 리비전">${e.revisions.map(r=>
            `<option value="${r.revision}" ${r===estimates.revisionToOrder(e)?'selected':''}>${estimates.revisionLabel(r)}</option>`).join('')}</select>`:e.revisions[0]&&!e.revisions[0].sent?`<small>${estimates.revisionLabel(e.revisions[0])}</small>`:''}</div>
          <button type="button" data-estimate-id="${e.id}">불러오기</button></div>`
      }).join('')+moreFound(hits.length)||`<small>${words.trim()?`${safe(having(words.trim()))}견적서가 없습니다.`:'이 고객사에 완료하거나 발신한 견적서가 없습니다.'}</small>`
    },'<div role="status"></div><div class="productActions"><small>별도 비용을 뺀 모델을 모두 넣습니다. 필요 없는 줄은 지워 주세요.</small><button type="button">닫기</button></div>')
    const found=finding.querySelector('.found')
    found.onclick=async event=>{
      const id=Number(event.target.dataset.estimateId)
      if(!id||found.inert)return
      const e=list.find(e=>e.id===id),used=ordersOf(e).map(([o])=>orderNo(o))
      if(used.length&&!confirm(`이 견적서는 이미 ${used.join(', ')}에 이어져 있습니다. 그래도 불러올까요?`))return
      found.inert=true
      const message=await bring(e,event.target.closest('.hit').querySelector('select')?.value).catch(()=>'서버 연결을 확인해 주세요.')
      found.inert=false
      if(message)finding.querySelector('[role=status]').textContent=message
      else if(finding.isConnected)finder.close()
    }
    finder.onclose=()=>(body.querySelector('[name=quantity]:invalid')||form.querySelector('#findEstimate')).focus({preventScroll:true})
  }
  // 제품 창과 제품 찾기가 모델을 넣을 곳이다.
  const screen={place:'발주',order:o?.id,get customer_id(){return owner},used:()=>new Set(lines.map(line=>line.product_id)),
    create:name=>products.openEditor({order:screen,name}),
    onClose:()=>(form.querySelector('[name=quantity]:invalid')||form.querySelector('.findItem'))?.focus({preventScroll:true}),
    keep(data,line,copy){
      const spec=toSpec(can('products')?data:{...line.spec,...data})
      if(!line)return push({type:data.type,spec,copy})
      if(line.type!==data.type||Object.keys(spec).some(key=>spec[key]!==line.spec[key])){
        if(line.analysis==='분석'||data.type==='신규')delete line.analysis_required
        else if(line.type==='신규')line.analysis_required=true
        else if(line.analysis_required===undefined)line.analysis_required=line.analysis==='분석'
      }
      Object.assign(line,{type:data.type,spec})
      draw()
    },
    add(p,array){
      push({product_id:p.id,type:'반복',spec:toSpec({...p,...array})})
      finder.redraw()
    }}
  form.querySelector('.findItem').onclick=()=>products.find(screen)
  form.querySelector('.newProduct').onclick=()=>screen.create('')
  form.querySelector('#findEstimate').onclick=findEstimates
  body.oninput=event=>{
    const input=event.target,line=lines[input.closest('tr').dataset.line]
    if(input.hasAttribute('data-price-choice')){
      const chosen=line.choices.find(c=>c.price_id===Number(input.value))
      // 선택한 근거와 실제 수량은 분리한다. 선택 후 수량을 고쳐도 견적 단가는 그대로다.
      Object.assign(line,{price_id:chosen.price_id,quote_item_id:chosen.quote_item_id,price_line:chosen.price_line,quantity:chosen.quantity})
      draw()
      body.querySelector(`[data-line="${lines.indexOf(line)}"] [name=quantity]`).focus()
      return
    }
    if(input.name==='analysis_required')line.analysis_required=input.value==='yes'
    else line[input.name]=input.value===''?null:input.name==='quantity'?Number(input.value):input.value
    update()
  }
  body.onclick=event=>{
    const button=event.target.closest('button'),row=button?.closest('[data-line]')
    if(!row)return
    const line=lines[row.dataset.line],{act}=button.dataset
    if(button.matches('.specToggle'))line.open=toggleSpec(button,detail(line))
    else if(act==='remove'&&confirm(`‘${line.spec.name}’ 모델을 뺄까요?`)){
      lines=lines.filter(other=>other!==line)
      draw()
    }else if(act==='open'||act==='copy')products.openEditor({order:screen,item:line,copy:act==='copy'})
  }
  function pickOwner(id){
    owner=id
    drawOwner()
    draw()
    form.querySelector('.findItem').focus()
  }
  function drawOwner(){
    person.show(owner)
    drawContact()
    const c=customers.get(owner)
    if(c){
      host.innerHTML=`<div><b>고객사　${safe(c.name)}</b><button type="button" class="quiet">바꾸기</button></div>${customers.active(c.id)?'':'<small class="note">사용하지 않는 고객사라 새 발주를 올릴 수 없습니다. 고객사 상세에서 [다시 사용]을 눌러 주세요.</small>'}`
      host.querySelector('button').onclick=()=>{
        if(lines.length&&!confirm('고객사를 바꾸면 적은 모델을 모두 비웁니다. 바꿀까요?'))return
        lines=[]
        notices=[]
        owner=undefined
        drawOwner()
        draw()
        host.querySelector('input').focus()
      }
      return
    }
    host.innerHTML='<label>고객사 (필수)<input type="search" autocomplete="off" placeholder="고객사 이름을 적고 골라 주세요."></label><div class="found" hidden></div>'+customers.addButton()
    const input=host.querySelector('input'),found=host.querySelector('.found')
    const hits=()=>input.value.trim()?customers.search(input.value):[]
    customers.bindAdd(host,()=>input.value,pickOwner)
    input.oninput=()=>{
      const list=hits()
      found.hidden=!input.value.trim()
      found.innerHTML=list.slice(0,foundLimit).map(c=>`<div class="hit"><div><b>${safe(c.name)}</b></div><button type="button" data-customer="${c.id}">선택</button></div>`).join('')+moreFound(list.length)
        ||`<small>${safe(having(input.value.trim()))}고객사가 없습니다.</small>`
    }
    // 한글을 이어 치는 중의 Enter는 글자를 정하는 것이라 고르지 않는다.
    input.onkeydown=event=>{
      if(event.key!=='Enter'||event.isComposing)return
      event.preventDefault()
      const [first,...rest]=hits()
      if(first&&!rest.length)pickOwner(first.id)
    }
    found.onclick=event=>{
      const {customer}=event.target.dataset
      if(customer)pickOwner(Number(customer))
    }
  }
  form.onsubmit=async event=>{
    event.preventDefault()
    if(submit.disabled||form.inert)return
    const models=open().map(toModel),nameless=lines.findIndex(line=>editable(line)&&!line.spec.name)
    if(nameless>=0){
      status.textContent=`${nameless+1}번 줄의 모델명을 적어 주세요.`
      return
    }
    // 담당자로 저장할지는 화면에 보이던 대로 한다. 아래에서 고른 메일로 바뀌지 않는다.
    const known=contact?.value()?from.id:null
    // 새 발주는 메모와 메일, 고객사도 함께 보내므로 답이 올 때까지 모두 잠근다.
    const parts=o?[form]:[form,host,pick,app.querySelector('.contactSave'),memo.form,app.querySelector('#related')],lock=on=>parts.forEach(el=>{el.inert=on})
    // 이은 메일 없이 새로 올릴 때 이 고객사에서 온 미등록 메일이 있으면 먼저 고르게 한다. 메일을 보낸 고객사를 모르면 묻지 못한다.
    if(!o&&!mails.size){
      const {here}=redrawHere()
      let chosen
      do{
        // 적는 동안 온 메일도 보이게 자료를 새로 읽는다. 다시 그리지 않으므로 적은 값은 남는다.
        let read=true
        lock(true)
        status.textContent='새로 온 메일을 확인하는 중입니다.'
        await reread().catch(()=>{read=false})
        lock(false)
        if(!here())return
        status.textContent=''
        const waiting=getRows().filter(m=>!registered(m)&&customers.sentBy(owner,m))
        chosen=!read?await askUnread():waiting.length?await pickMails(waiting):[]
      }while(chosen==='again')
      if(!chosen)return submit.focus()
      for(const mid of chosen)await linkMail(mid)
    }
    const data=o?{order:o.id,version:o.version,models}:{customer:owner,memo:memo.value,mails:[...mails].map(([mail,note])=>({mail,note})),models,contact:known,contact_id:person.value()}
    const redraw=redrawHere()
    lock(true)
    sent=content()
    try{
      const result=await quoteRequest(o?'./order-models':'./orders',{method:'POST',body:JSON.stringify(data)})
      if(!result.ok){
        tell(status,await reason(result,'저장하지 못했습니다. 적은 값을 확인해 주세요.'))
        return
      }
      saved=sent
      made=!o
      if(!o)return await openSaved(result,redraw)
      if(await redraw())app.querySelector('#orderForm [role=status]').textContent='저장했습니다.'
    }catch(error){tell(status,error.saved||'저장 결과를 확인하지 못했습니다. 수주 목록을 새 탭에서 확인해 주세요.')}
    finally{
      // 올린 발주를 열지 못했으면 잠근 채로 두어 같은 발주를 하나 더 올리지 않게 한다.
      lock(made)
      if(made)submit.disabled=true
      sent=undefined
    }
  }
  if(host)drawOwner()
  draw()
  const memoDirty=o?bindMemo('order',o.id,()=>orders.find(now=>now.id===o.id),previousMemo):()=>false
  // 보내고 답을 기다리는 값과 따로 적은 메모를 구분한다.
  setUnsaved(()=>{
    const left=[dirty()&&(content()!==sent||'saving'),memoDirty()]
    return left.includes(true)||left.find(Boolean)||false
  })
  const unsavedNote=()=>dirty()?'저장하지 않은 발주 모델이 있습니다. 먼저 저장해 주세요.':memoDirty()?'업무 메모를 먼저 저장해 주세요.':''
  if(o)bindEstimates(o,unsavedNote)
  if(o){
    person?.show(o.customer_id)
    bindParty('order',o.id,()=>o.version,o.party)
  }
  async function saveContact(){
    const note=unsavedNote(),failed=message=>{
      if(pick.isConnected)person.reset()
      alert(message)
    }
    if(note)return failed(note)
    // 다시 그리면 적던 모델이 사라지므로 표도 함께 잠근다. 업무 메모와 메일 메모는 다시 그려도 옮겨진다.
    const redraw=redrawHere()
    form.inert=pick.inert=true
    try{
      const result=await fetch('./order-contacts',{method:'POST',body:JSON.stringify({order:o.id,version:o.version,contact_id:person.value()})})
      if(!result.ok)return failed(await reason(result,'담당자를 바꾸지 못했습니다. 새로고침해 확인해 주세요.'))
      if(await redraw())refocus('.contactPick select')
    }catch(error){error.saved?alert(error.saved):failed('저장 결과를 확인하려면 새로고침해 주세요.')}
    finally{form.inert=pick.inert=false}
  }
  const linkMail=bindMails(o||{mails:[...mails].map(([mid,note])=>({mid,note}))},can('orders'),'order',{previous:previousMails,keep:o?null:({action,mail,note=''})=>{
    if(action==='remove')mails.delete(mail)
    else mails.set(mail,note)
    drawContact()
  }})
  // 메일에서 왔으면 발주 내용을 보면서 적을 수 있게 펼쳐 둔다.
  if(from)app.querySelector('#linkedMails details').open=true
  if(o&&query.has('model')){
    const i=lines.findIndex(line=>line.id===Number(query.get('model')))
    const target=body.querySelector(`tr[data-line="${i}"]`)
    if(target){
      target.classList.add('spotted')
      target.scrollIntoView({block:'center'})
    }
  }
  if(first)return bring(first,query.get('revision')).then(message=>{
    if(message)status.textContent=message
    saved=content()
  },()=>{status.textContent='견적서를 불러오지 못했습니다. 새로고침해 주세요.'})
}

return {replace,all:()=>orders,number:orderNo,line:orderLine,counts:modelCounts,findModel,modelBadge,modelControl,toSpec,quantityText,modelTexts,estimatesOf,confirmQuoted,estimatePanel,bindEstimates,ordersOf,orderable,menu,showReason,render:renderOrders}
}
