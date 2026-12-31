import {editors,extensionDraft,output} from '../common/publication.js'
import {hashQuery} from '../common/navigation.js'
import {quoteRequest} from '../common/api.js'
// 견적서의 목록과 상세, 표를 적는 화면, 상태와 리비전, 인쇄. 표의 규칙은 sheet.js에 있다.
// 이전에 만든 키트 견적서는 표(sheet) 대신 품목(lines)을 갖고 단가만 고친다.
import {sheetColumns,numberKeys,sheetLimit,leastRows,toNumber,cellOf,isManual,blocksOf,spreadOf,sheetSums,missingOf,
  sheetTable,sheetFrame,showHead,showTotal,sheetPages,sheetGrid} from './sheet.js'

export function createEstimatesView({host,finder,memoDialog,cancelDialog,safe,can,customers,products,kits,hasWords,having,searchList,backLink,number,stateBadge,
  openFinder,foundLimit,moreFound,mailPanel,bindMails,partyPanel,bindParty,reason,refocus,redrawHere,openSaved,tell,load,refresh,
  ordersOf,orderLine,orderable,orderNo,estimatesOf,confirmQuoted,findModel,modelTexts,quantityText,
  getRows,getOrders,shownHash,unsaved,setUnsaved}){
let data=[],mailLinks=new Map()
// 메일 없이 작성한 견적서는 견적요청(request)이 없고 고객사를 직접 갖는다. 받은 메일과 고객사를 새로 읽은 다음에 부른다.
function replace(catalog){
  mailLinks=Map.groupBy(catalog.mails,l=>l.estimate_id)
  data=catalog.estimates.map(e=>{
    const request=e.mid?getRows().find(r=>r.qid===e.id):undefined
    return {...e,request,reviews:(catalog.price_reviews||[]).filter(r=>r.quote_id===e.id),customer:e.party.customer,lines:catalog.lines.filter(i=>i.estimate_id===e.id),
      revisions:catalog.revisions.filter(r=>r.estimate_id===e.id).map(r=>{
        const corrections=catalog.unsends.filter(u=>u.estimate_id===e.id&&u.revision===r.revision)
        const sends=catalog.sends.filter(s=>s.estimate_id===e.id&&s.revision===r.revision)
          .map(s=>({...s,correction:corrections.find(c=>c.send_id===s.id)}))
        return {...r,sends,unsends:corrections}
      }),mails:mailsOf(e.id)}
  })
}
// 견적에 이은 메일. 견적서를 만들기 전의 견적도 읽을 수 있고, 그때는 원본 메일이 들어 있지 않다.
const mailsOf=id=>mailLinks.get(id)||[]
// 메일 연결은 견적서의 내용이 아니므로 취소한 견적만 막고, 접수와 분석을 맡은 사람도 바꾼다.
const linkable=e=>(can('estimates')||can('quotes'))&&e.status!=='취소'
const estimateNo=e=>e.number||("초안 #"+e.id)
const won=n=>n.toLocaleString('ko-KR')+'원'
const amount=(i,price)=>BigInt(i.quantity)*BigInt(price)
// 견적서는 작성을 마치기 전에만 취소할 수 있다. 새 리비전을 쓰던 중이면 그 작성분만 버리고 앞 리비전으로 돌아간다.
const estimateMenu=e=>['발행 완료','발송 완료'].includes(e.status)?null:
  e.status==='취소'&&e.stage==='분석 중'?null:
  e.status==='취소'?['재개','resume']:
  e.status==='분석 중'&&!e.revisions.length?null:
  e.revisions.length?['개정 폐기','discard','작성하던 새 리비전을 버리고 앞 리비전으로 돌아갈까요?']:['취소','cancel']
const estimateControl=e=>`<span class="state">${e.status==='취소'?cancelDialog.reasonButton('estimate',e.id,estimateNo(e),stateBadge(e)):stateBadge(e)}${can('estimates')&&estimateMenu(e)?
  `<button type="button" class="more" data-estimate="${e.id}" aria-haspopup="menu" aria-label="${estimateNo(e)} 상태 변경">…</button>`:''}</span>`
// stored는 바로 앞에서 견적서를 저장했는지다. 이어서 바꾸지 못했으면 저장은 된 것을 함께 알린다.
async function changeEstimate(e,action,version,stored,revision){
  const redraw=redrawHere()
  try{
    const result=await quoteRequest('./estimate-status',{method:'POST',body:JSON.stringify({estimate:e.id,action,version,revision})})
    const message=result.ok?'':await reason(result,'상태를 바꾸지 못했습니다.')
    // 거부되면 입력하던 값을 화면에 남긴다.
    const drawn=(result.ok||result.status!==403&&!unsaved())&&await redraw().catch(error=>{if(result.ok)throw error})
    // 5xx는 완료됐는지 모를 수 있어 저장한 것만 알린다.
    if(message)alert((!stored?'':result.status<500?'저장했지만 완료하지 못했습니다. ':'저장했습니다. ')+message)
    else if(drawn)refocus(`[data-estimate="${e.id}"]`)
    return result.ok
  }catch(error){alert(error.saved||(stored?'저장했습니다. ':'')+'새로고침해 견적서 상태를 확인해 주세요.')}
}
// 잘못 누른 발신 기록을 사유를 적고 되돌린다. 앞 리비전의 것도 되돌릴 수 있고 발주와 견적서의 내용은 그대로다.
function askUnsend(e,r,send){
  if(unsaved())return alert('저장하지 않은 내용이 있습니다. 먼저 저장해 주세요.')
  // 창에 보인 발주다. 서버에 더 있으면 되돌리지 않고 돌려주므로 그것으로 바꿔 다시 확인받는다.
  let used=ordersOf(e).filter(([,models])=>models.some(m=>m.estimate_id===e.id&&m.revision===r.revision)).map(([o])=>o)
  const warn=()=>used.length?`이 리비전으로 올린 발주가 있습니다: ${used.map(orderNo).join(', ')}. 발주는 바뀌지 않습니다.`:''
  cancelDialog.ask({title:'발송 기록 정정',name:`${estimateNo(e)} R${r.revision} · ${send.sent.slice(0,16)}`,reason:'정정 사유',
    warn:warn(),unsure:'새로고침해 발신 기록을 확인해 주세요.',send:async why=>{
      const failed=await unsend(e,r,send,why,used.map(o=>o.id))
      if(!failed?.orders)return failed?.message
      used=failed.orders
      return {message:failed.message,warn:warn()}
    }})
}
// 되돌리지 못했으면 그 까닭(message)과, 못 본 발주가 있을 때는 지금의 발주(orders)를 돌려준다.
async function unsend(e,r,send,why,seen){
  const redraw=redrawHere(),form=host.querySelector('#sheetForm'),shown=`[data-why="estimate/${e.id}/${r.revision}"]`
  const result=await quoteRequest('./estimate-status',{method:'POST',body:JSON.stringify({estimate:e.id,action:'unsend',revision:r.revision,send_id:send.id,version:e.version,orders:seen,reason:why})})
  if(!result.ok){
    const {orders}=await result.clone().json().catch(()=>({}))
    return {orders,message:await reason(result,'발신 기록을 되돌리지 못했습니다. 새로고침해 확인해 주세요.')}
  }
  if(!form){
    redraw.close()
    if(await redraw())refocus(shown)
    return
  }
  // 새 리비전을 적는 화면은 다시 그리면 답을 기다리는 동안 적은 값이 사라지므로 바뀐 곳만 고친다.
  if(!await refresh()||!form.isConnected)return
  const now=data.find(now=>now.id===e.id)
  host.querySelector('#orderLinks').innerHTML=orderPanel(now)
  host.querySelector('#revisions').outerHTML=revisionTable(now)
  redraw.close()
  refocus(shown)
}
host.addEventListener('click',event=>{
  const button=event.target.closest('[data-unsend],[data-send-revision]')
  if(!button||!can('estimates'))return
  const [id,revision,sendId]=(button.dataset.unsend||button.dataset.sendRevision).split('/').map(Number)
  const e=data.find(e=>e.id===id),r=e.revisions.find(row=>row.revision===revision)
  if(!r||e.status==='취소')return
  if(sendId)return askUnsend(e,r,r.sends.find(s=>s.id===sendId))
  if(unsaved())return alert('저장하지 않은 내용이 있습니다. 먼저 저장해 주세요.')
  if(!confirm(`R${revision}을 고객에게 보낸 것으로 기록할까요? 실제 메일은 보내지 않습니다.`))return
  button.disabled=true
  changeEstimate(e,'send',e.version,false,revision).finally(()=>button.disabled=false)
})
function showReason(id,revision){
  const e=data.find(e=>e.id===id)
  if(!revision)return cancelDialog.show(estimateNo(e),e.cancel_reason)
  const {unsends}=e.revisions.find(r=>r.revision===revision)
  cancelDialog.show(`${estimateNo(e)} R${revision}`,unsends.map(u=>
    `발송 #${u.send_id} · ${u.sent.slice(0,16)}
정정 ${u.undone.slice(0,16)} · ${u.actor||'기존 기록'}
${u.reason}`).join('\n\n'),'정정 사유')
}
// 상태 메뉴에 넣을 이름과 할 일이다.
function menu(id){
  const e=data.find(e=>e.id===id)
  const [name,action,question]=estimateMenu(e)
  return [[name,()=>{
    if(action==='cancel'){
      if(unsaved()&&!confirm('저장하지 않은 내용은 사라집니다. 취소할까요?'))return
      return cancelDialog.ask({title:'견적 취소',name:estimateNo(e),unsure:'새로고침해 상태를 확인해 주세요.',send:async reasonText=>{
        const redraw=redrawHere()
        const result=await quoteRequest('./estimate-status',{method:'POST',body:JSON.stringify({estimate:id,action,version:e.version,reason:reasonText})})
        if(!result.ok)return reason(result,'취소하지 못했습니다.')
        const searching=document.activeElement.matches('.search input')
        if(await redraw()&&!searching)refocus(`[data-estimate="${id}"]`)
      }})
    }
    const message=[unsaved()?'저장하지 않은 내용은 사라집니다.':'',question||(unsaved()?'견적서를 취소할까요?':'')].filter(Boolean).join(' ')
    if(!message||confirm(message))changeEstimate(e,action,e.version)
  }]]
}
function estimateLinks({qid,status,reanalysis},{count,pending}){
  const docs=data.filter(e=>e.id===qid)
  return `<footer><b>견적서 <span>${docs.length}</span></b>
    ${docs.map(e=>`<span class="state"><a href="#quote/${e.id}">${estimateNo(e)} →</a>${stateBadge(e)}</span>`).join('')}
    ${docs.length&&!reanalysis||!can('quotes')||!['접수','분석 중'].includes(status)?'':!count?'<small>품목을 추가하고 검토하면 견적의뢰를 할 수 있습니다.</small>':
      `${pending.length?`<small id="remainingReview">검토가 남은 품목　${pending.join(', ')}</small>`:''}
       <button id="issue" ${pending.length?'disabled':''}>${reanalysis?'재인계':'견적의뢰'}</button>`}
  </footer>`
}
async function issueEstimate(qid,version,button,choices=[]){
  const data={quote:qid,version}
  if(choices.length)data.default_items=choices.filter(input=>input.checked).map(input=>Number(input.value))
  choices.forEach(input=>input.disabled=true)
  button.disabled=true
  const redraw=redrawHere()
  let made=false
  try{
    const result=await quoteRequest('./estimates',{method:'POST',body:JSON.stringify(data)})
    if(!result.ok){
      const message=await reason(result,'저장된 제품을 확인해 주세요.')
      if(result.status===409)await redraw().catch(()=>{})
      return alert(message)
    }
    made=true
    // 견적의뢰 전후 주소가 같아도 확정된 같은 견적을 다시 그린다.
    if(location.hash==='#quote/'+qid+'/analysis'&&redraw.here()){
      location.hash='quote/'+qid
    }else if(location.hash==='#quote/'+qid&&redraw.here()){
      if(!await redraw())alert(`${qid}번 견적을 의뢰했습니다. 견적서 목록에서 확인해 주세요.`)
    }else await openSaved(result,redraw)
  }catch(error){
    alert(error.saved?'견적의뢰를 저장했습니다. 새로고침해 확인해 주세요.':'견적서 목록을 새로고침해 생성 여부를 확인해 주세요.')
  }finally{
    choices.forEach(input=>input.disabled=made)
    button.disabled=made
  }
}
// 제품 견적서는 표(sheet)를, 이전에 만든 키트 견적서는 품목(lines)을 갖는다.
const revisionName=n=>n?` R${n}`:''
// 발주로 불러올 때 먼저 고르는 리비전. 마지막으로 보낸 것이고, 보낸 것이 없으면 마지막으로 완료한 것이다. 서버와 같다.
const revisionToOrder=e=>e.revisions.find(r=>r.sent)||e.revisions[0]
const revisionLabel=r=>`R${r.revision}${r.sent?'':' (보내지 않음)'}`
// 건명은 첫 모델명에 나머지 줄 수를 붙인 값이다.
const modelsOf=r=>(r.sheet?r.sheet.rows.filter(row=>!row.fee).map(row=>row.cells.model):r.lines.map(i=>i.name)).filter(Boolean)
function subject(r){
  const [first,...rest]=modelsOf(r)
  return first?first+(rest.length?` 외 ${rest.length}건`:''):''
}
const itemCount=r=>(r.sheet?r.sheet.rows.filter(row=>!row.fee):r.lines).length+'종'
// 이미 발주에 이어진 견적서로 발주를 또 올리려 하면 묻는다.
host.addEventListener('click',event=>{
  const link=event.target.closest('[data-ordered]')
  if(link&&!confirm(`이 견적서는 이미 ${link.dataset.ordered}에 이어져 있습니다. 발주를 새로 올릴까요?`))event.preventDefault()
})
// 이 견적서에서 불러온 발주를 모두 보여 준다. 한 견적서로 여러 번 발주를 받을 수 있다. shown은 보고 있는 앞 리비전이다.
// 현재 작성본에서 삭제한 줄도 보낸 리비전과 함께 찾는다. 한 조합의 공통가는 한 출처마다 한 번만 보인다.
function orderSources(e,shown){
  const found=new Map()
  const versions=shown?[shown]:[{sheet:e.sheet},...e.revisions]
  for(const {revision,sheet} of versions)for(const price of sheet?.prices||[]){
    for(const id of price.sources||[]){
      if(!found.has(id))found.set(id,[])
      const links=found.get(id)
      if(links.some(({price:p})=>p.id===price.id&&p.position===price.position&&
        p.quantity===price.quantity&&p.unit===price.unit&&p.price===price.price&&p.amount===price.amount))continue
      links.push({revision,price})
    }
  }
  return found
}
function orderPanel(e,shown){
  const linked=ordersOf(e),ready=can('orders')&&orderable(e),r=shown||revisionToOrder(e)
  const origins=orderSources(e,shown)
  const sources=(order,models)=>models.flatMap(model=>{
    const links=origins.get(model.id)||[]
    const from=model.estimate_id===e.id&&model.price_line&&(!shown||shown.revision===model.revision)
    const labels=links.map(({revision,price})=>
      `${revision?'R'+revision:'현재'} ${price.position}번 줄`)
    if(from)labels.push(`발주 근거 R${model.revision} ${model.price_line.position}번 줄`)
    return labels.map(label=>`<a data-order-line="${model.id}" href="#orders/${order.id}?model=${model.id}">${label} · ${safe(model.spec.name)} · ${orderNo(order)} ↗</a>`)
  }).join('　')
  if(!linked.length&&!ready)return ''
  return `<footer class="linkedOrders"><b>수주</b><div>${linked.map(([o,models])=>orderLine(o,models,'')+sources(o,models)).join('')}
    ${ready?`<a href="#orders/new?quote=${e.id}${shown?'&revision='+shown.revision:''}" ${linked.length?`data-ordered="${linked.map(([o])=>orderNo(o)).join(', ')}"`:''}>＋ 발주 모델 추가</a>${r&&(e.revisions.length>1||e.status==='작성 중'||!r.sent)?`<small>${revisionLabel(r)}의 내용이 들어갑니다.</small>`:''}`:''}</div></footer>`
}
async function submitPrices(form,e,lines){
  const status=form.querySelector('[role=status]')
  const controls=[...form.elements],redraw=redrawHere()
  controls.forEach(c=>c.disabled=true)
  try{
    const result=await quoteRequest('./prices',{method:'POST',body:JSON.stringify({estimate:e.id,version:e.version,lines})})
    if(result.status===409){
      tell(status,'다른 요청이 견적서를 변경했습니다. 새로고침 후 변경 내용을 확인해 주세요.')
      return
    }
    if(!result.ok)return tell(status,await reason(result,'저장하지 못했습니다. 견적 품목과 수량을 확인해 주세요.'))
    const notice=await redraw()&&host.querySelector('#pricing [role=status]')
    if(notice)notice.textContent='저장했습니다.'
  }catch(error){tell(status,error.saved||'저장 결과를 확인하지 못했습니다. 새로고침해 확인해 주세요.')}
  finally{controls.forEach(c=>c.disabled=false)}
}
function estimateHead(e){
  const last=e.revisions[0]?.revision
  const phase=last?(e.status==='작성 중'?`R${last} 개정 중`:'R'+last):''
  const source=data.find(row=>row.id===e.copied_from)
  return `${backLink('estimates')}<h2>${estimateNo(e)}　<span id="estimateState">${estimateControl(e)}</span>　${safe(e.customer)}</h2>${partyPanel(e.party,linkable(e))}
    <footer>${e.request?`<a href="#quote/${e.id}/analysis">분석 내역 · ${safe(e.request.title)} ↗</a>`:e.reanalysis?.length?`<a href="#quote/${e.id}/analysis">분석 내역 ↗</a>`:'<small>원본 메일 없이 작성한 견적서</small>'}
      ${source?`<a href="#quote/${source.id}">복사 원본　${estimateNo(source)} ↗</a>`:''}
      ${e.legacy_number?`<small>이전 번호　${safe(e.legacy_number)}</small>`:''}
      ${phase?`<b>${phase}</b>`:''}<small>등록　${e.created}</small></footer>`
}
function revisionTable(e,shown){
  if(!e.revisions.length)return ''
  const editable=can('estimates')&&e.status!=='취소'
  return `<div id="revisions"><h3>발행본</h3><div><table><tr><th>발행본</th><th>상태</th><th>합계</th><th>발행 일시</th><th>발송 기록</th><th></th></tr>
    ${e.revisions.map(r=>{
      const key=`${e.id}/${r.revision}`
      const sent=r.sends.some(s=>!s.correction)
      return `<tr><td>R${r.revision}</td><td>${stateBadge({status:sent?'발송 완료':'발행 완료'})}</td><td>${won(sheetSums(r.sheet.rows).total)}</td>
        <td>${r.completed.slice(0,16)}</td><td>
          ${r.sends.map(s=>`<div class="sentAt">#${s.id}　${s.sent.slice(0,16)}　${safe(s.sender||'기존 기록')}
            ${s.correction?`<small>정정　${s.correction.undone.slice(0,16)} · ${safe(s.correction.actor||'기존 기록')} · ${safe(s.correction.reason)}</small>`:
              editable?`<button type="button" class="quiet" data-unsend="${key}/${s.id}" aria-label="R${r.revision} 발송 #${s.id} 정정">정정</button>`:''}</div>`).join('')}
          ${r.unsends.length?cancelDialog.reasonButton('estimate',key,`R${r.revision}`,'<em>정정 이력</em>','정정 사유'):''}
          ${editable?`<button type="button" data-send-revision="${key}" aria-label="R${r.revision} 발송 기록">${sent?'재발송 기록':'발송 기록'}</button>`:''}</td>
        <td>${r.revision===shown?'보는 중':`<a href="#quote/${e.id}/${r.revision}">보기 →</a>`}</td></tr>`
    }).join('')}</table></div></div>`
}
const fixedSheet=()=>sheetFrame('<div class="sheetScroll"></div>')
function showSheet(host,sheet){
  host.querySelector('.sheetScroll').innerHTML=sheetTable(sheet.rows,{least:leastRows})
  showHead(host,sheet.head)
  showTotal(host,sheetSums(sheet.rows))
}
// 읽기만 하는 견적서에서 고른 줄로 가 잠시 색으로 알린다.
function showPrice(sheet,grid){
  const query=hashQuery(),price=Number(query.get('price')),item=Number(query.get('item'))
  if(!price)return
  const index=sheet.rows.findIndex(row=>row.price_id===price&&(!item||row.quote_item===item))
  if(index<0)return
  if(grid)grid.select(index,'price')
  else showLine(index)
}
function showLine(r){
  const line=host.querySelector(`.sheetItems [data-line="${r}"]`)
  line.scrollIntoView({block:'center'})
  line.classList.remove('spotted')
  void line.offsetWidth
  line.classList.add('spotted')
}
// 견적 메모는 견적서 양식에 넣지 않고 아래에 따로 보여 준다.
const memoNotes=rows=>rows.flatMap((row,r)=>row.memo?[`<small class="note">견적 메모　${r+1}번 줄　${safe(row.memo)}</small>`]:[]).join('')
function renderRevision(e,n){
  const r=e.revisions.find(r=>r.revision===n)
  if(!r){location.hash='quote/'+e.id;return}
  host.innerHTML=`<h1>견적서 R${n}</h1><section class="detail">
    <a href="#quote/${e.id}">← 견적서 ${estimateNo(e)}</a><h2>${estimateNo(e)}　R${n}　${stateBadge({status:r.sent?'발송 완료':'발행 완료'})}　${safe(e.customer)}</h2>
    ${fixedSheet()}${memoNotes(r.sheet.rows)}<footer>${printLink(e.id,n)}</footer>${orderPanel(e,r)}${revisionTable(e,n)}</section>`
  showSheet(host,r.sheet)
  showPrice(r.sheet)
}
// 영업의 판단과 재인계 후 확인에는 저장한 가격을 공통으로 보여 준다.
// 안전 정수 범위를 넘은 수량과 가격은 서버가 십진 문자열로 보낸다.
const priceNumber=(value,suffix='')=>value===null?'미입력':BigInt(value).toLocaleString('ko-KR')+suffix
const dimensions=(a,b)=>a&&b?a+' × '+b:''
function previous(item){
  if(!item.before)return '최초 등록'
  const b=item.before
  return [b.spec?.name,b.spec?.material,b.spec?.layers&&b.spec.layers+'층',b.spec?.thickness&&b.spec.thickness+' mm',
    b.array_none?'단품':dimensions(b.array_cols,b.array_rows),b.combo_id?'조합 KIT '+dimensions(b.combo_width,b.combo_height):dimensions(b.kit_width,b.kit_height)].filter(Boolean).join(' · ')
}
function reanalysisPanel(e,rows,dirty=()=>false){
  const box=host.querySelector('#reanalysis'),work=e.reanalysis||[]
  const editable=can('estimates')&&['작성 중','견적 대기'].includes(e.status)
  box.hidden=!work.length
  if(!work.length)return
  const queue=state=>work.filter(item=>item.state===state)
  const decisions=queue('판단'),confirmations=queue('가격'),analysis=queue('분석')
  const changed=new Set(work.map(i=>i.item))
  // 합친 칸은 첫 줄의 값을 보이되 조합 ARRAY는 각 구성품의 원래 배열을 쓴다.
  const keys=Object.keys(sheetColumns).filter(key=>!numberKeys.includes(key)&&key!=='note')
  const specs=Object.fromEntries(keys.map(key=>[key,blocksOf(rows,key).flatMap(([start,end])=>
    Array(end-start).fill(cellOf(rows[start],key)))]))
  const spec=item=>{
    const i=rows.findIndex(row=>row.quote_item===item.item)
    if(i<0)return '조합에서 제외 · '+safe(previous(item))
    const row=rows[i]
    const values=keys.slice(1).flatMap(key=>{
      const value=key==='array'&&row.combo?row.own:specs[key][i]
      const label=key==='kit_size'&&row.combo?'조합 KIT':sheetColumns[key]
      return value?[label+' '+value]:[]
    })
    return `<b>${safe(specs.model[i])}</b><small>변경 전　${safe(previous(item))}</small>
      <small>현재　${safe(values.join(' · '))}</small>`
  }
  // 공급가액을 합친 칸은 표시용 합계다. 가격 검토에는 저장된 가격 행 자체의 수량과 금액을 쓴다.
  const stored=new Map((e.sheet.prices||[]).map(line=>[line.id,line]))
  const prices=new Map()
  for(const [start,end] of blocksOf(rows,'price')){
    const id=rows[start].price_id,price=stored.get(id)
    if(!price||prices.has(id)||!rows.slice(start,end).some(row=>changed.has(row.quote_item)))continue
    prices.set(id,`<li>${safe(specs.model.slice(start,end).join(' + '))}${end-start>1?' 공통':''}
     　${priceNumber(price.quantity)} ${price.unit} × ${priceNumber(price.price,'원')}　
      공급가액 ${priceNumber(price.amount,'원')}</li>`)
  }
  const choice=item=>`<label>${spec(item)}
    <select data-decision="${item.item}" aria-label="${item.item}번 품목 재분석" ${item.mandatory?'disabled':''}>
      ${item.mandatory?'':'<option value="">판단 선택</option><option value="skip">사양과 가격 확인 · 재분석 생략</option>'}
      <option value="required">${item.mandatory?'최초 분석 필수':'재분석 의뢰'}</option>
    </select></label>`
  box.innerHTML=`<h3>사양 변경과 가격 확인</h3>
    <div class="specPrices"><div>
      ${decisions.map(choice).join('')}
      ${analysis.map(item=>`<div>${spec(item)}<small>분석 중</small></div>`).join('')}
      ${confirmations.map(item=>`<label>${spec(item)}<span><input type="checkbox" data-confirm-price="${item.item}"> 가격 확인</span></label>`).join('')}
    </div><div><b>저장된 가격</b><ul>${[...prices.values()].join('')||'<li>입력한 가격이 없습니다.</li>'}</ul></div></div>
    <footer>${analysis.length?`<a href="#quote/${e.id}/analysis">재분석 내역 →</a>`:''}
    ${editable&&decisions.length?'<button type="button" data-decide>판단 저장</button>':''}
    ${editable&&confirmations.length?'<button type="button" data-confirm-prices>확인한 가격 저장</button>':''}
    <small role="status"></small></footer>`
  const decision=box.querySelector('[data-decide]'),confirm=box.querySelector('[data-confirm-prices]')
  const inputs=[...box.querySelectorAll('[data-decision]')],checks=[...box.querySelectorAll('[data-confirm-price]')]
  function sync(){
    if(decision)decision.disabled=inputs.some(input=>!input.value)
    if(confirm)confirm.disabled=!checks.every(input=>input.checked)
  }
  box.onchange=sync
  sync()
  if(!editable)box.querySelectorAll('select,input').forEach(el=>el.disabled=true)
  async function submit(data){
    const status=box.querySelector('[role=status]'),redraw=redrawHere()
    if(dirty()){
      status.textContent='먼저 견적서의 변경 내용을 저장해 주세요.'
      return
    }
    const controls=box.parentElement
    controls.inert=true
    box.querySelectorAll('[data-review-reload]').forEach(button=>button.remove())
    try{
      const result=await quoteRequest('./estimate-status',{method:'POST',body:JSON.stringify({estimate:e.id,version:e.version,...data})})
      if(!result.ok){
        const why=await reason(result,'저장하지 못했습니다. 변경한 사양과 가격을 확인해 주세요.')
        status.textContent=why
        if(result.status===409){
          const reopen=document.createElement('button')
          reopen.type='button'
          reopen.dataset.reviewReload=''
          reopen.textContent='최신 사양과 가격 다시 확인'
          reopen.onclick=()=>redraw().catch(error=>tell(status,error.message))
          status.after(reopen)
        }
        return
      }
      if(!await redraw()&&box.isConnected)status.textContent='저장했습니다. 새로고침해 결과를 확인하세요.'
    }catch(error){status.textContent=error.saved||'저장 결과를 확인하지 못했습니다. 새로고침해 확인해 주세요.'}
    finally{controls.inert=false}
  }
  if(decision)decision.onclick=()=>submit({action:'decide',decisions:inputs.map(el=>({item:Number(el.dataset.decision),required:el.value==='required'}))})
  if(confirm)confirm.onclick=()=>submit({action:'confirm_prices',items:checks.filter(c=>c.checked).map(c=>Number(c.dataset.confirmPrice))})
}

// 완료, 발신, 취소하거나 분석 중인 견적서는 읽기만 한다.
function renderFixedSheet(e){
  const open=!['취소','분석 중'].includes(e.status)
  const notes={'분석 중':'사양팀에서 재분석을 진행 중입니다.','발행 완료':'발행한 견적서는 고칠 수 없습니다. 고치려면 개정을 시작해 주세요.','발송 완료':'고객에게 보낸 견적서입니다. 고치려면 개정을 시작해 주세요.',
    '견적 대기':'검토가 끝난 견적입니다. 작성을 시작하면 가격과 거래 조건을 입력할 수 있습니다.',취소:open?'취소한 견적서입니다. 재개하면 이어서 고칠 수 있습니다.':'취소한 견적입니다. 재개하면 취소 전 단계로 돌아갑니다.'}
  host.innerHTML=`<h1>견적서 상세</h1><section class="detail">${estimateHead(e)}
    ${e.reviews.map(review=>`<small class="note">${review.position}번 줄 가격 확인 필요 · ${safe(review.reason)}</small>`).join('')}
    <section id="reanalysis" hidden></section>
    ${fixedSheet()}${memoNotes(e.sheet.rows)}
    <footer id="estimateActions"><small>${can('estimates')?notes[e.status]:'조회 전용입니다.'}</small><span>${['발행 완료','발송 완료'].includes(e.status)?printLink(e.id,e.revisions[0]?.revision):''}${e.status==='견적 대기'?'<button type="button" data-act="start">작성 시작</button>':''}
      ${['발행 완료','발송 완료'].includes(e.status)?'<button type="button" class="quiet" data-act="revise">개정 시작</button>':''}
      ${open?'<button type="button" class="quiet" data-act="copy">새 견적으로 복사</button>':''}</span></footer>
    ${relatedPanel(false,linkable(e))}${orderPanel(e)}${revisionTable(e)}</section>`
  bindParty('quote',e.id,()=>e.version,e.party)
  showSheet(host,e.sheet)
  showPrice(e.sheet)
  reanalysisPanel(e,e.sheet.rows)
  if(can('estimates'))bindActions(e)
  else host.querySelectorAll('#estimateActions button').forEach(button=>button.remove())
  bindRelated(e,{mailEditable:linkable(e),lines:()=>e.sheet.rows,show:showLine})
}
// hold는 답을 기다리는 동안 이 칸 밖의 버튼을 막고 푼다.
function bindActions(e,version=()=>e.version,hold=()=>{}){
  const panel=host.querySelector('#estimateActions')
  panel.onclick=async event=>{
    const action=event.target.dataset.act
    if(!action)return
    if(action==='copy'&&unsaved())return alert('저장하지 않은 내용이 있습니다. 먼저 저장해 주세요.')
    const buttons=[...panel.querySelectorAll('button:enabled')],redraw=redrawHere()
    let made=false
    buttons.forEach(b=>b.disabled=true)
    hold(true)
    try{
      if(action!=='copy')return await changeEstimate(e,action,version())
      const result=await quoteRequest('./estimates',{method:'POST',body:JSON.stringify({copy:e.id})})
      if(!result.ok)return alert(await reason(result,'견적서를 복사하지 못했습니다. 새로고침해 확인해 주세요.'))
      await openSaved(result,redraw)
    }catch(error){
      made=!!error.saved
      alert(error.saved||'견적서 목록을 새로고침해 생성 여부를 확인해 주세요.')
    }finally{
      buttons.forEach(b=>b.disabled=made&&b.dataset.act==='copy')
      hold(false)
    }
  }
}
function renderSheet(e){
  host.innerHTML=`<h1>견적서 상세</h1><section class="detail">${estimateHead(e)}
    <section id="reanalysis" hidden></section>
    <form id="sheetForm">
      <div class="gridTools"></div>
      ${sheetFrame('<div class="sheetScroll"></div>',true)}
      <div id="sheetNotes" aria-live="polite"></div>
      <div class="sheetOptions">
        <label>안내 문구<textarea name="notice" rows="3" maxlength="200" placeholder="견적서 위쪽 가운데에 빨간 글씨로 들어갑니다."></textarea></label>
        <div><label>작성일<input type="date" name="date" max="9999-12-31"></label>
          <label for="validDays">유효기간</label><div class="validDays">작성일로부터 <input id="validDays" name="valid_days" inputmode="numeric" pattern="[0-9]*" maxlength="4"> 일
            <label><input type="checkbox" name="valid_off"> 작성하지 않음</label></div></div>
      </div>
      <footer><small role="status"></small><button type="button" class="quiet" id="openPrint">견적서 보기 · PDF</button><button type="submit" class="quiet">저장</button>
        <button type="button" data-act="complete">저장하고 발행</button><small id="completeNote"></small></footer>
    </form>
    <footer id="estimateActions"><span><button type="button" class="quiet" data-act="copy">새 견적으로 복사</button></span></footer>${relatedPanel(true)}<div id="orderLinks">${orderPanel(e)}</div>${revisionTable(e)}</section>`
  const form=host.querySelector('#sheetForm'),status=form.querySelector('footer [role=status]')
  const fields=Object.keys(e.sheet.head).map(key=>form.elements[key])
  const head=()=>Object.fromEntries(fields.map(el=>[el.name,el.type==='checkbox'?el.checked:el.value.trim()]))
  for(const el of fields){
    if(el.type==='checkbox')el.checked=e.sheet.head[el.name]
    else el.value=e.sheet.head[el.name]
  }
  let version=e.version
  bindParty('quote',e.id,()=>version,e.party)
  const grid=sheetGrid(form.querySelector('.sheetScroll'),form.querySelector('.gridTools'),e.sheet.rows,()=>update(),memoDialog)
  const draft=extensionDraft(e.extensions)
  const {changes}=draft
  const content=()=>JSON.stringify([head(),grid.rows(),changes])
  let saved=content(),sent,held=false,completing=false
  const dirty=()=>content()!==saved
  const review=rows=>reanalysisPanel(e,rows,dirty)
  review(e.sheet.rows)
  showPrice(e.sheet,grid)
  const hold=on=>{held=on;checkComplete()}
  bindActions(e,()=>version,hold)
  const drawProducts=bindRelated(e,{editable:true,lines:()=>grid.all(),show:(r,key)=>grid.select(r,key),insert})
  // 완료를 보낸 뒤에 넣은 줄은 리비전에 들어가지 않으므로, 열어 둔 창이나 늦게 온 답이 넣으려 하면 넣지 않고 알린다.
  function insert(row){
    if(!completing)return grid.insert(row)
    alert(`완료를 시작한 뒤라 ‘${cellOf(row,'model')}’ 사양을 넣지 않았습니다. 완료되지 않았으면 다시 넣어 주세요.`)
    return null
  }
  function lock(on){
    draft.lock(on)
    completing=form.inert=on
    host.querySelectorAll('#sheetProducts header button').forEach(button=>{button.disabled=on})
  }
  // 완료할 수 없는 까닭을 적고 단추를 막는다. 완료할 수 있으면 참이다.
  function checkComplete(){
    const missing=missingOf(grid.all())
    const message=!grid.rows().length?'견적서에 품목을 입력해 주세요.':
      missing.length?`빠진 값을 입력해 주세요: ${missing.slice(0,3).join(', ')}${missing.length>3?' 등':''}`:
      e.reanalysis?.length?'품목 분석 판단과 가격 확인을 마친 뒤 발행할 수 있습니다.':''
    form.querySelector('#completeNote').textContent=message||'발행하면 발주 모델로 불러올 수 있습니다.'
    form.querySelector('[data-act=complete]').disabled=held||!!message
    return !message
  }
  function update(){
    const rows=grid.all(),sums=sheetSums(rows)
    showHead(form,head())
    showTotal(form,sums)
    const wrong=rows.flatMap((row,r)=>numberKeys.filter(key=>cellOf(row,key)&&toNumber(cellOf(row,key),key)===null).map(key=>`${r+1}번 줄 ${sheetColumns[key]}`))
    const kits=spreadOf(rows,'kit')
    const mixed=blocksOf(rows,'price').filter(([start,end])=>end-start>1&&!isManual(rows[start],'amount')&&new Set(kits.slice(start,end)).size>1)
      .map(([start,end])=>`${start+1}~${end}번 줄`)
    const revised=rows.flatMap((row,r)=>row.revised?r+1+'번 줄':[])
    // 작성 중인 상태는 견적서 양식 밖에 알린다.
    form.querySelector('#sheetNotes').innerHTML=[
      ...e.reviews.map(review=>review.position+'번 줄 가격 확인 필요 · '+safe(review.reason)),
      sums.missing===sums.count?'단가 입력 전':sums.missing?`입력분 소계 (단가 미입력 ${sums.missing}줄)`:'',
      wrong.length?'숫자가 아니어서 계산하지 않았습니다.　'+wrong.join(', '):'',
      mixed.length?`단가를 병합했는데 KIT 수량이 줄마다 달라 공급가액을 계산하지 않았습니다. 공급가액을 직접 적어 주세요.　${mixed.join(', ')}`:'',
      revised.length?`모델명이나 사양을 바꿔 구분을 반복에서 수정으로 바꿨습니다.　${revised.slice(0,5).join(', ')}${revised.length>5?` 외 ${revised.length-5}줄`:''}`:'',
    ].filter(Boolean).map(note=>`<small class="note">${note}</small>`).join('')
    status.textContent=dirty()?'저장되지 않은 변경사항이 있습니다.':''
    drawProducts()
    checkComplete()
  }
  setUnsaved(()=>dirty()&&(content()!==sent||'saving'))
  form.oninput=event=>{if(fields.includes(event.target))update()}
  form.onsubmit=event=>{
    event.preventDefault()
    store()
  }
  // 팝업 차단에 걸리지 않도록 누른 즉시 새 탭을 열고 저장한 뒤 견적서를 보여 준다.
  form.querySelector('#openPrint').remove()
  editors('estimate',form,draft,()=>({head:head(),rows:grid.rows()}),values=>{
    const entries=Object.entries(values)
    if(entries.some(([key])=>!fields.includes(form.elements[key])||form.elements[key].type==='checkbox'))throw Error('수정할 수 없는 견적 조건입니다.')
    for(const [key,value] of entries)form.elements[key].value=value
  },update,status)

  // 적은 것을 저장한 뒤 이어서 완료한다. 저장하지 못했거나 그사이 더 바뀌었거나 떠났으면 완료하지 않는다.
  form.querySelector('[data-act=complete]').onclick=async()=>{
    grid.commit()
    if(held||!form.reportValidity()||!checkComplete())return
    if(!confirm(`발행하면 이 내용이 R${(e.revisions[0]?.revision||0)+1}로 남고 고칠 수 없습니다. 발행할까요?`))return
    // 복사했는데 열지 못해 잠긴 단추는 완료하지 못했어도 다시 켜지 않는다.
    const copy=host.querySelector('#estimateActions [data-act=copy]'),copied=copy.disabled,first=e.status==='견적 대기'&&version===e.version
    const stored=dirty()||first
    copy.disabled=true
    hold(true)
    try{
      if(stored&&!await store())return
      if(!form.isConnected||location.hash!==shownHash())return alert(`${estimateNo(e)} 견적서를 저장했지만 완료하지 않았습니다.`)
      if(dirty()||e.reanalysis?.length)return
      lock(true)
      await changeEstimate(e,'complete',version,stored)
    }finally{
      copy.disabled=copied
      // 완료되어 다시 그렸으면 이 표에는 끝까지 넣지 않는다.
      if(form.isConnected)lock(false)
      hold(false)
    }
  }
  async function store(){
    grid.commit()
    draft.lock(true)
    form.inert=true
    sent=content()
    const submittedChanges={...changes}
    const submitted=grid.rows()
    try{
      const result=await quoteRequest('./estimate-sheet',{method:'POST',body:JSON.stringify({estimate:e.id,version,head:head(),rows:submitted,return_rows:true,extensions:submittedChanges})})
      if(result.status===409){
        const message=await reason(result,'다른 화면에서 이 견적서를 먼저 저장했습니다.')
        if(!form.isConnected||location.hash!==shownHash())return alert(message)
        status.innerHTML=`${safe(message)} 입력한 값은 이 화면에 남아 있습니다.
          <a href="#quote/${e.id}" target="_blank" rel="noopener">최신 내용 확인 (새 탭)</a>　<a href="#quote/${e.id}" class="reopen">최신 내용으로 다시 열기</a>`
        status.querySelector('.reopen').onclick=event=>{
          event.preventDefault()
          if(confirm('이 화면에 입력한 값을 버리고 최신 내용을 열까요?'))load()
        }
        return
      }
      if(!result.ok){
        tell(status,await reason(result,'저장하지 못했습니다. 입력한 값을 확인해 주세요.'))
        return
      }
      const {rows,reanalysis=[],prices}=await result.json()
      e.sheet.prices=prices
      e.reanalysis=reanalysis
      version++
      e.version=version
      saved=sent
      // 떠났으면 옮겨 간 견적서의 상태와 버튼을 건드리지 않는다.
      if(!form.isConnected){
        await refresh().catch(()=>{})
        return true
      }
      // 답을 기다리는 동안 찾기 창으로 넣은 줄은 보내지 않았으므로 저장한 것으로 보지 않는다.
      const added=content()!==sent
      draft.saved(submittedChanges)
      grid.savedRows(submitted,rows)
      review(rows)
      if(reanalysis.length&&!added)host.querySelector('#reanalysis').scrollIntoView({block:'nearest'})
      if(!added){
        grid.tidy()
        saved=content()
      }
      update()
      const now=data.find(o=>o.id===e.id)
      if(now)host.querySelector('#estimateState').innerHTML=estimateControl(Object.assign(now,{version,status:'작성 중'}))
      status.textContent=added?'저장했습니다. 저장하는 동안 바뀐 내용은 아직 저장하지 않았습니다. 다시 저장해 주세요.':'저장했습니다.'
      // 지운 줄의 수주 모델은 연결이 끊긴다.
      if(await refresh().catch(()=>{})&&form.isConnected)host.querySelector('#orderLinks').innerHTML=orderPanel(data.find(now=>now.id===e.id)||e)
      return true
    }catch{tell(status,'저장 결과를 확인하지 못했습니다. 최신 내용을 새 탭에서 확인해 주세요.')}
    finally{
      draft.lock(false)
      form.inert=false
      sent=undefined
    }
  }
  update()
}
const printLink=(id,revision)=>`<a class="printLink" href="#quote-print/${id}${revision?'/'+revision:''}" target="_blank">견적서 보기 · PDF ↗</a>`
// 저장한 견적서만 새 탭에 연다. 번호와 리비전은 화면에만 보이고 종이에는 넣지 않는다.
function renderPrint(id,revision){
  const e=data.find(e=>e.id===Number(id))
  const shown=e?.revisions.find(r=>r.revision===Number(revision||e.revision||e.revisions[0]?.revision))
  if(!shown?.sheet){
    host.innerHTML='<h1>견적서 보기</h1><section class="empty">견적서를 찾을 수 없습니다. <a href="#estimates">견적서 목록 →</a></section>'
    return
  }
  const {head,rows}=shown.sheet
  document.title=['견적서',head.company,head.date].filter(Boolean).join('_')
  host.innerHTML=`<style>@page{size:A4 landscape;margin:0}</style>
    <div class="printBar"><b>${estimateNo(e)}${revisionName(shown.revision)}</b>${revision?'':stateBadge(e)}<small>인쇄 창에서 대상을 ‘PDF로 저장’으로 고르면 PDF로 남습니다.</small>
      ${!revision&&['견적 대기','작성 중'].includes(e.status)?'<span class="note">아직 완료하지 않은 견적서입니다. 고객에게 보내기 전에 완료해 주세요.</span>':''}
      <button type="button">인쇄</button></div><div id="papers"></div>`
  host.querySelector('.printBar button').onclick=()=>window.print()
  sheetPages(host.querySelector('#papers'),{head,rows})
  output('estimate',e.id,shown.revision,host.querySelector('.printBar'),host.querySelector('#papers'))
}
// 메일과 견적요청 없이 고객사만 골라 빈 견적서를 만든다.
function startEstimate(){
  // 줄마다 고른 담당자. 찾는 말을 바꿔 다시 그려도 남긴다.
  const people=new Map()
  const form=openFinder('신규 견적','고객사명',words=>{
    const list=customers.search(words)
    return list.slice(0,foundLimit).map(c=>`<div class="hit" data-hit="${c.id}"><div><b>${safe(c.name)}</b><div class="contactPick">${customers.contactSelect(c.id,people.get(c.id))}${customers.addContactButton()}</div></div>
      <button type="button" data-customer="${c.id}">선택</button></div>`).join('')+moreFound(list.length)
      ||`<small>${words.trim()?`${safe(having(words.trim()))}고객사가 없습니다.`:'등록된 고객사가 없습니다.'}</small>`
  },customers.addButton()+'<div role="status"></div><div class="productActions"><small>고객사를 고르면 빈 견적서가 만들어집니다.</small><button type="button">닫기</button></div>')
  const found=form.querySelector('.found'),status=form.querySelector('[role=status]'),{words}=form.elements
  // 추가만으로 견적서를 만들지 않는다. 추가한 고객사를 찾아 두고 [선택]으로 초점을 옮긴다.
  customers.bindAdd(form,()=>words.value,id=>{
    words.value=customers.get(id).name
    words.oninput()
    found.querySelector(`[data-customer="${id}"]`)?.focus()
  })
  const hitOf=el=>Number(el.closest('[data-hit]').dataset.hit)
  found.onchange=event=>{people.set(hitOf(event.target),Number(event.target.value)||null)}
  found.onclick=async event=>{
    if(event.target.matches('.addContact')&&!found.inert){
      const customer=hitOf(event.target)
      return customers.openContact({customer,done:id=>{
        people.set(customer,id)
        finder.redraw()
        found.querySelector(`[data-customer="${customer}"]`)?.focus()
      }})
    }
    const button=event.target.closest('[data-customer]')
    if(!button||found.inert)return
    found.inert=true
    const redraw=redrawHere()
    let made=false
    try{
      const result=await quoteRequest('./estimates',{method:'POST',body:JSON.stringify({customer:hitOf(button),contact_id:people.get(hitOf(button))??null})})
      if(!result.ok){
        tell(status,await reason(result,'견적서를 만들지 못했습니다. 새로고침해 확인해 주세요.'))
        return
      }
      await openSaved(result,redraw)
    }catch(error){
      made=!!error.saved
      tell(status,error.saved||'견적서 목록을 새로고침해 생성 여부를 확인해 주세요.')
    }finally{found.inert=made}
  }
}
function renderEstimates(id,revision){
  if(!id){
    host.innerHTML=`<div class="productTitle"><h1>견적서 목록 <span>${data.length}</span></h1><button type="button" id="newEstimate">＋ 신규 견적</button></div><div id="list"></div>`
    const create=host.querySelector('#newEstimate')
    create.disabled=!can('estimates')
    create.onclick=startEstimate
    searchList(host.querySelector('#list'),{page:'estimates',name:'견적서',hint:'견적서 번호, 고객사, 견적요청 번호, 건명, 모델명',list:data,
      texts:e=>[estimateNo(e),e.legacy_number,e.customer,customers.get(e.customer_id).name,e.request?.legacy_number,e.request?.title,subject(e),...modelsOf(e)],
      states:['견적 대기','작성 중','분석 중','발행 완료','발송 완료','취소'],stateOf:e=>e.status,
      none:'<section><center>아직 작성한 견적서가 없습니다.<p><a href="#quotes">견적요청에서 생성하기 →</a></p></center></section>',
      draw:found=>`<section><table><tr><th>견적서 번호</th><th>고객사</th><th>견적요청</th><th>건명</th><th>품목</th><th>합계</th><th>작성 일시</th><th>상태</th></tr>
      ${found.map(e=>{
        const m=e.request
        const sums=e.sheet&&sheetSums(e.sheet.rows)
        const total=(sums?!sums.count||sums.missing:e.lines.some(i=>i.price===null))?'단가 입력 중':
          won(sums?sums.total:e.lines.reduce((sum,i)=>sum+amount(i,i.price),0n))
        return `<tr><td><a href="#quote/${e.id}">${estimateNo(e)}</a></td>
          <td>${customers.link(e.customer_id,e.customer)}</td><td>${m?`<a href="#quote/${m.qid}/analysis">분석 내역</a>`:''}</td>
          <td class="subject">${safe(subject(e))}</td><td>${itemCount(e)}</td><td>${total}</td><td>${e.created.slice(0,16)}</td><td>${estimateControl(e)}</td></tr>`
      }).join('')}</table></section>`})
    return
  }
  const e=data.find(e=>e.id===Number(id))
  if(!e){location.hash='estimates';return}
  if(revision)return renderRevision(e,Number(revision))
  if(e.sheet)return can('estimates')&&e.status==='작성 중'&&!e.reanalysis?.some(r=>r.state==='분석')?renderSheet(e):renderFixedSheet(e)
  host.innerHTML=`<h1>견적서 상세</h1><section class="detail">${estimateHead(e)}
    <form id="pricing">
      <div class="itemTable"><table>
        <thead><tr><th>키트 · 구성</th><th>키트 수량</th><th>키트당 단가 (원)</th><th>금액</th><th>관리</th></tr></thead>
        <tbody></tbody>
      </table></div>
      <div class="fields"><select aria-label="추가 키트"></select><button type="button" id="addKit">키트 추가</button></div>
      <div class="sum" aria-live="polite"></div>
      <footer><small role="status"></small><button type="submit">견적서 저장</button></footer>
    </form><div id="related">${mailPanel(linkable(e))}</div>${orderPanel(e)}</section>`
  bindMails(e,linkable(e))
  bindParty('quote',e.id,()=>e.version,e.party)
  const form=host.querySelector('#pricing')
  const status=form.querySelector('[role=status]')
  const body=form.querySelector('tbody')
  const select=form.querySelector('select')
  const add=form.querySelector('#addKit')
  const lines=e.lines.map(i=>({...i}))
  let dirty=false,saving=false
  function calculate(){
    let total=0n,missing=0
    lines.forEach((line,index)=>{
      const row=body.rows[index]
      const [qty,price]=row.querySelectorAll('input')
      const validQty=Number.isSafeInteger(Number(qty.value))&&Number(qty.value)>0
      line.quantity=validQty?Number(qty.value):0
      const validPrice=/^[0-9]+$/.test(price.value)&&Number.isSafeInteger(Number(price.value))
      price.setCustomValidity(price.value&&!validPrice?'0 이상의 정수 단가를 입력해 주세요.':'')
      line.price=validPrice?Number(price.value):null
      const valid=validQty&&validPrice
      const value=valid?amount(line,line.price):0n
      row.querySelector('.amount').textContent=valid?won(value):'—'
      total+=value
      if(!valid)missing++
    })
    form.querySelector('.sum').textContent=(missing?'입력분 소계　':'합계　')+won(total)
  }
  function changed(){
    dirty=true
    status.textContent='저장되지 않은 변경사항이 있습니다.'
    calculate()
  }
  function draw(){
    body.innerHTML=lines.map((i,index)=>`<tr>
      <td><a href="#kits/${i.kit_id}">${safe(i.code)} · ${safe(i.name)}</a><small>${safe(i.composition)}</small></td>
      <td><input aria-label="${index+1}행 키트 수량" type="number" min="1" max="9007199254740991" required value="${i.quantity||''}"></td>
      <td><input aria-label="${index+1}행 단가" inputmode="numeric" pattern="[0-9]+" placeholder="단가 입력" value="${i.price??''}"></td>
      <td class="amount"></td><td><button type="button" data-index="${index}">제외</button></td></tr>`).join('')
    const choices=kits.all().filter(k=>k.customer_id===e.customer_id&&!lines.some(i=>i.kit_id===k.id))
    select.innerHTML=choices.map(k=>`<option value="${k.id}">${kits.no(k)} · ${kits.name(k)} · ${kits.summary(k)}</option>`).join('')
    add.parentElement.hidden=!choices.length
    form.querySelector('[type=submit]').disabled=!lines.length
    calculate()
  }
  body.oninput=changed
  body.onclick=ev=>{
    if(ev.target.dataset.index===undefined)return
    lines.splice(Number(ev.target.dataset.index),1)
    draw()
    changed()
  }
  add.onclick=()=>{
    const k=kits.all().find(k=>k.id===Number(select.value))
    if(!k)return
    const original=e.lines.find(i=>i.kit_id===k.id)
    lines.push(original?{...original}:{kit_id:k.id,code:kits.no(k),name:k.name||products.get(k.items[0].product).name+(k.items.length>1?' 외 '+(k.items.length-1)+'종':''),
      quantity:1,price:null,parts:k.items,composition:k.cols+'×'+k.rows+' · '+k.items.map(i=>products.get(i.product).code+' × '+i.quantity).join(', ')})
    draw()
    changed()
  }
  draw()
  setUnsaved(()=>dirty&&(!saving||'saving'))
  if(can('estimates')&&e.status==='견적 대기'){
    form.insertAdjacentHTML('afterend','<footer id="estimateActions"><button type="button" data-act="start">작성 시작</button></footer>')
    bindActions(e)
  }
  if(!can('estimates')||e.status!=='작성 중'){
    for(const control of form.elements)control.disabled=true
    status.textContent=!can('estimates')?'조회 전용입니다.':e.status==='취소'?'취소한 견적서입니다. 재개하면 이어서 고칠 수 있습니다.':'[작성 시작]을 눌러 수량과 단가를 입력하세요.'
  }
  form.onsubmit=event=>{
    event.preventDefault()
    saving=true
    submitPrices(form,e,lines).finally(()=>{saving=false})
  }
}
const relatedPanel=(editable,mailEditable=editable)=>`<div id="related">${mailPanel(mailEditable)}
    <div id="sheetProducts"><header><h3>견적 제품 <span></span></h3>${editable?'<div><button type="button" class="quiet findRow">제품 찾기</button><button type="button" class="quiet findOrder">수주 모델 불러오기</button></div>':''}</header>
      <div class="chips"></div></div></div><div id="specBubble" class="specs" popover></div>`
// lines는 지금 표의 줄, show는 그 줄로 가기, insert는 빈 줄에 넣고 줄 위치를 돌려주는 함수다. 자리가 없으면 false, 넣지 않고 알렸으면 null이다.
function bindRelated(e,{editable=false,mailEditable=editable,lines,show,insert}){
  bindMails(e,mailEditable)
  const panel=host.querySelector('#sheetProducts')
  if(editable){
    panel.querySelector('.findRow').onclick=()=>products.findForEstimate(e,insert,show)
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
function openBubble(chip,group,rows,show){
  const bubble=host.querySelector('#specBubble')
  bubble.innerHTML=group.map(r=>{
    const p=products.get(rows[r].product)
    const spec=rows[r].spec
    return `<section><header><b>${safe(cellOf(rows[r],'model')||'모델명 없음')}</b><button type="button" class="quiet" data-line="${r}">${r+1}번 줄로</button></header>
      ${p||spec?`<small>${p?safe(p.code)+' · ':''}${spec?"견적서에 저장된 품목 사양":"제품에 저장된 값"}</small>${products.specTable(spec||p)}`:'<small>등록된 제품과 연결되지 않은 줄이라 저장된 사양이 없습니다.</small>'}</section>`
  }).join('')
  bubble.onclick=event=>{
    const line=event.target.dataset.line
    if(line===undefined)return
    bubble.hidePopover()
    show(Number(line))
  }
  bubble.style.maxHeight=''
  bubble.showPopover()
  // 위아래 가운데 넓은 쪽에 화면을 벗어나지 않는 높이로 놓는다.
  const spot=chip.getBoundingClientRect(),{width}=bubble.getBoundingClientRect()
  const above=spot.top-16,below=innerHeight-spot.bottom-16
  bubble.style.maxHeight=Math.max(above,below)+'px'
  const height=bubble.offsetHeight
  bubble.style.left=Math.max(8,Math.min(spot.left,document.documentElement.clientWidth-width-8))+scrollX+'px'
  bubble.style.top=(above>below?spot.top-height-8:spot.bottom+8)+scrollY+'px'
}
// 같은 고객사의 수주 모델을 찾아 사양과 수량을 빈 줄에 넣는다. 취소했거나 분석 중인 모델은 넣을 수 없다.
function findOrdered(e,lines,insert,show){
  const models=getOrders().filter(o=>o.customer_id===e.customer_id).flatMap(o=>o.models).filter(m=>!['취소','분석'].includes(m.status))
  const form=openFinder('수주 모델 불러오기','모델명, 발주 번호, 사양, 메모',words=>{
    const used=new Set(lines().map(row=>row.order_model))
    const list=models.filter(m=>hasWords(words,modelTexts(m)))
    return list.slice(0,foundLimit).map(m=>{
      const made=estimatesOf(m,e.id)
      return `<div class="hit"><div><b>${safe(m.spec.name)}</b><small>${products.facts(m.spec)}</small>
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
        status.textContent=await reason(result,'넣지 못했습니다. 새로고침해 확인해 주세요.',true)
        return
      }
      const row=await result.json()
      if(!form.isConnected)return
      const line=insert(row)
      if(line===null)return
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
return {replace,all:()=>data,mailsOf,orderSources,number:estimateNo,revisionName,revisionLabel,revisionToOrder,modelsOf,subject,itemCount,links:estimateLinks,issue:issueEstimate,menu,showReason,
  render:renderEstimates,print:renderPrint,bindRows}
}
