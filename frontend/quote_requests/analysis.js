// 제품 분석의 발주. 발주에 올린 신규 모델의 사양을 확인해 적고 모델마다 분석을 마친다. 견적요청은 view.js가 그린다.
// 분석을 마칠 때 비어 있으면 묻는 사양이다.
const wanted={material:'재질',layers:'층수',thickness:'두께',cu_outer:'외층 동박',width:'PCS 크기'}

export function createOrderAnalysis({host,safe,can,customers,products,getOrders,getMessages,arrayText,stateBadge,backLink,
  memoPanel,bindMemo,memoOf,letterEntry,keepLetters,reason,redrawHere,setUnsaved}){
// 분석 대상과 분석 이력이 있는 모델만 모은다.
const targetsOf=o=>o.models.filter(m=>m.analysis)
// 발주의 상태는 저장하지 않고 분석할 모델로 정한다.
function stateOf(targets){
  const left=targets.filter(m=>m.status!=='취소')
  return left.some(m=>m.status==='분석')?'접수':left.length?'완료':'취소'
}
// 제품 분석 목록의 줄. 견적요청의 줄과 같은 이름의 값을 갖는다. 메일이 없는 발주는 모델명을 제목으로 쓴다.
function lines(){
  const titles=new Map(getMessages().map(m=>[m.id,m.title]))
  return getOrders().all().flatMap(o=>{
    const targets=targetsOf(o),names=targets.map(m=>m.spec.name)
    return targets.length?[{key:'o'+o.id,number:getOrders().number(o),customer_id:o.customer_id,customer:o.customer,
      title:titles.get(o.mails[0]?.mid)||names[0]+(names.length>1?` 외 ${names.length-1}개`:''),
      source:'발주',names,memo:o.memo,created:o.created,status:stateOf(targets)}]:[]
  })
}
function modelRow(m){
  const {modelBadge,modelControl,quantityText}=getOrders()
  // 분석을 마친 모델의 상태는 수주에서 바꾼다.
  const update=m.status==='분석'&&m.type!=='신규'&&can('quotes')&&can('products')
  const open=m.status==='분석'||m.status==='취소'&&m.analysis==='분석'
  return `<tr><td class="name"><button type="button" class="textButton" data-open="${m.id}">${safe(m.spec.name)}</button></td><td>${m.type}</td>
    <td>${products.sizeText(m.spec)}</td><td>${arrayText(m.spec)}</td><td>${quantityText(m.quantity)}</td><td>${m.due_date||'미정'}</td>
    <td>${open?modelControl(m):modelBadge(m)}</td>
    <td>${update?`<label><input type="checkbox" data-update-product="${m.id}"> 제품 기본 사양 갱신</label>`:''}${m.status==='분석'?`<button type="button" data-finish="${m.id}" aria-label="${safe(m.spec.name)} 분석 완료" ${can('quotes')?'':'disabled'}>분석 완료</button>`:m.analysis==='완료'?'<small>분석 마침</small>':'—'}</td></tr>`
}
// 화면이 읽은 사양과 구분(seen)을 함께 보내 그사이 다른 사람이 바꾼 모델을 덮어쓰지 않는다.
const request=(m,spec,type,done)=>({model:m.id,seen:{spec:m.spec,type:m.type},spec,type,done})
async function finish(m,button){
  const empty=Object.keys(wanted).filter(key=>m.spec[key]===null).map(key=>wanted[key])
  if(empty.length&&!confirm(`아직 적지 않은 사양이 있습니다: ${empty.join(', ')}. 분석을 마칠까요?`))return
  const redraw=redrawHere(),update=host.querySelector(`[data-update-product="${m.id}"]`)
  button.disabled=true
  if(update)update.disabled=true
  try{
    const result=await fetch('./order-analysis',{method:'POST',body:JSON.stringify({...request(m,m.spec,m.type,true),
      update_product:!!update?.checked})})
    if(!result.ok){
      const message=await reason(result,'분석을 마치지 못했습니다. 새로고침해 확인해 주세요.')
      if(result.status===409)await redraw().catch(()=>{})
      return alert(message)
    }
    if(await redraw())host.querySelector('#products>[role=status]').textContent=`‘${m.spec.name}’ 모델의 분석을 마쳤습니다. 이제 수주 대기입니다.`
  }catch(error){alert(error.saved||'새로고침해 모델의 상태를 확인해 주세요.')}
  finally{button.disabled=false;if(update)update.disabled=false}
}
// 제품 창이 사양을 저장할 곳이다. 제품을 고칠 수 없으면 구분과 이 발주에만 있는 값만 바꾼다.
const screen={analysis:true,
  body:(data,m)=>request(m,getOrders().toSpec(can('products')?data:{...m.spec,...data}),data.type,false)}
function render(id){
  const o=getOrders().all().find(o=>o.id===id),targets=o?targetsOf(o):[]
  if(!targets.length){location.hash='quotes';return}
  // 발주 상세에도 같은 메모 칸이 있다. 그 화면에서 적다가 버린 메모는 옮기지 않는다.
  const previous=host.querySelector('#analysis')&&memoOf('order',o.id)
  const messages=new Map(getMessages().map(m=>[m.id,m])),mails=o.mails.filter(l=>messages.has(l.mid))
  host.innerHTML=`<h1>제품 분석 상세</h1><section class="detail" id="analysis">${backLink('quotes')}
    <h2>${getOrders().number(o)}　${stateBadge({status:stateOf(targets)})}　${customers.link(o.customer_id,o.customer)}</h2>
    <small>등록　${o.created}　<a href="#orders/${o.id}">발주 상세 ↗</a></small>${memoPanel('order',o.id,o)}
    <div id="products"><b>분석할 모델　<span>${targets.length}</span></b>
      <div class="itemTable"><table class="models"><thead><tr><th>모델</th><th>구분</th><th>제품 크기</th><th>ARRAY</th><th>수량</th><th>납기</th><th>상태</th><th>관리</th></tr></thead>
        <tbody>${targets.map(modelRow).join('')}</tbody></table></div><small role="status"></small></div>
    ${getOrders().estimatePanel(o)}
    <div class="linked letters">${mails.map(l=>`<div>${letterEntry(messages.get(l.mid),'연결 메일')}${l.note?`<small>메모　${safe(l.note)}</small>`:''}</div>`).join('')}</div></section>`
  keepLetters(host.querySelector('.linked'),'order/'+o.id)
  const typed=bindMemo('order',o.id,()=>getOrders().all().find(now=>now.id===o.id),previous)
  setUnsaved(typed)
  getOrders().bindEstimates(o,()=>typed()?'업무 메모를 먼저 저장해 주세요.':'')
  host.querySelector('#products').onclick=event=>{
    const {open,finish:done}=event.target.dataset,m=targets.find(m=>m.id===Number(open||done))
    if(open)products.openEditor({order:screen,item:m,mails:o.mails.map(l=>({id:l.mid,tag:'연결 메일'})),key:'order/'+o.id})
    else if(done)finish(m,event.target)
  }
}
return {lines,render}
}
