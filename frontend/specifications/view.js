import {editors,extensionDraft,output} from '../common/publication.js'
// 사양 탭. 등록한 사양서의 목록과, 수주 대기 모델을 골라 채우는 사양서 양식이다. 양식의 값은 모두 글자다.
// 회사마다 다른 값은 여기에만 둔다. 비워 두면 양식의 칸에 사람이 적는다. 공정의 이름과 순서는 backend/processes/service.py에 있다.
import {createHolds} from './holds.js'
import {copyRows,ledgerRows,sizesOf} from './ledger.js'

export const sheetSetup={
  prints:[],      // 인쇄 종류로 고를 값. 첫 값이 기본이고 비우면 글자로 적는다.
  method:'',      // 도금 종류
  special:'',     // 특이사항의 앞에 적을 말. 모델의 특이사항은 그 아래에 잇는다.
  gap:specs=>'',  // 모델들의 사양으로 정하는 제품 간격
  loss:layers=>'',// 층수로 정하는 판넬 여백
  ledger:'',      // [내역 복사]의 이름 뒤에 괄호로 붙일 말
  steps:['작업자','받은 수량','받은 날','받은 시각','넘긴 수량','넘긴 날','넘긴 시각']
}
const ozText=value=>value&&value+'oz'
const sameSpecs=['layers','thickness','cu_inner','cu_outer']
// 1/3oz, 1oz, 1.2 mm처럼 수로 시작하면 그 크기로, 아니면 글자로 차례를 정한다. 적지 않은 값은 뒤에 둔다.
const amountOf=key=>{
  const [,top,bottom]=key.match(/^(\d+(?:\.\d+)?)(?:\/(\d+))?/)||[]
  return top===undefined?Infinity:top/(bottom||1)
}
const compareKeys=(a,b)=>!a-!b||(amountOf(a)<amountOf(b)?-1:amountOf(a)>amountOf(b)?1:a.localeCompare(b,'ko'))

const setCount=s=>s.array_none?1:s.array_cols?s.array_cols*s.array_rows:null
// 수량을 배열 개수로 나누어 올린다. 배열이나 수량을 모르면 빈칸이다.
function kitText(spec,quantity){
  const pcs=Number(String(quantity??'').replace(/,/g,'')),count=setCount(spec)
  return pcs>0&&count?Math.ceil(pcs/count).toLocaleString('ko-KR'):''
}

const headNames={print:'인쇄 종류',kind:'생산 구분',cut:'원판당 재단 수',per_panel:'판넬당 PCS',per_kit:'KIT당 PCS',per_sheet:'원판당 PCS',deliver:'납품 수량',put:'투입 수량',
  panel_width:'판넬 크기 가로',panel_height:'판넬 크기 세로',company:'고객사',plating:'도금 여부',layers:'층수',thickness:'두께',cu_inner:'내층 동박',cu_outer:'외층 동박',
  link:'내층 연결',special:'특이사항',gap:'제품 간격',loss_width:'판넬 여백 가로',loss_height:'판넬 여백 세로',panels:'판넬 수량',due:'납기',method:'도금 종류'}
// 줄의 칸과 너비(%). 맑은 고딕에서 30줄이 한 장에 들어가게 정했다.
const rowNames={name:['제품명',19.8],pcs_size:['PCS 크기',8.6],array:['ARRAY',6.2],kit_size:['KIT 크기',8.6],quantity:['수량',6.3],kit:['KIT',5.2],cu_outer:['외층 동박',4.9],
  psr_top:['PSR TOP',6.8],psr_bottom:['PSR BOT',6.8],silk_top:['SILK TOP',5.5],silk_bottom:['SILK BOT',5.5],finish:['표면처리',7.1],due:['납기',8.7]}

const noteOf=m=>(m.spec.note||'').trim()
// 글을 줄마다 견준다. 이어진 빈칸은 하나로 보고 앞뒤 빈칸과 빈 줄은 뺀다.
const linesOf=text=>(text||'').split('\n').map(line=>line.replace(/\s+/g,' ').trim()).filter(Boolean)
// 줄마다 이름표에 적을 이름과 특이사항. 이름은 모델이 아니라 표에 지금 적힌 제품명이라야 종이에서 이어진다.
// 이름이 비었거나, 이름이 같은데 특이사항이 다르면(없는 것도) 표의 줄 번호를 붙여 가른다.
function notedLines(rows){
  const lines=rows.map(({m,cells},i)=>{
    const name=linesOf(cells.name).join(' ')
    return {name,numbered:`${i+1}번 ${name}`.trim(),text:noteOf(m),note:linesOf(noteOf(m))}
  })
  const same=Map.groupBy(lines,line=>line.name),differs=line=>other=>other.note.join('\n')!==line.note.join('\n')
  return lines.map(line=>({...line,split:!line.name||same.get(line.name).some(differs(line)),alone:!lines.some(differs(line))}))
}
// 양식에 적을 글. 특이사항이 같은 모델끼리 이름을 줄이지 않고 모아 적고, 넣은 모델이 모두 같으면 내용만 적는다.
const noteTexts=lines=>[...Map.groupBy(lines.filter(line=>line.text),line=>line.note.join('\n')).values()]
  .map(same=>(same[0].alone?'':[...new Set(same.map(line=>line.split?line.numbered:line.name))].join(', ')+': ')+same[0].text)
/* 특이사항이 양식에 줄 전체로 그대로 있지 않은 모델. 일부만 같으면 다른 수치(150옴과 50옴)나 다른 모델의 것일 수 있어 없는 것으로 본다.
   ‘A, 2번 B: 내용’의 앞부분이 넣은 모델의 이름뿐이면 이름표이고, 그 줄은 거기 적힌 모델의 것이다. 이름표가 나오기 전의 줄은 넣은 모델이 모두 같을 때만 있는 것으로 본다.
   줄 번호를 적었으면 그 줄의 모델만, 번호로 갈라야 하는 이름에 번호가 없으면 누구의 것도 아니다. */
function missingNotes(rows,text){
  const all=notedLines(rows),names=[...new Set(all.map(line=>line.name))].sort((a,b)=>b.length-a.length)
  function labelOf(line){
    const owners=[]
    for(;;){
      const own=['',...line.match(/^\d+번/)||[]].flatMap(number=>names.map(name=>`${number} ${name}`.trim())).find(own=>own&&(line.startsWith(own+':')||line.startsWith(own+', ')))
      if(own===undefined)return null
      const last=line[own.length]===':'
      owners.push(own)
      line=line.slice(own.length+1).trim()
      if(last)return {owners,first:line}
    }
  }
  const lines=linesOf(text),labels=lines.map(labelOf),labeled=labels.findIndex(Boolean)
  return all.filter(({name,numbered,split,alone,note:[first,...rest]})=>{
    const mine=label=>label?.first===first&&(label.owners.includes(numbered)||!split&&label.owners.includes(name))
    return first&&!lines.some((line,i)=>(alone&&(labeled<0||i<=labeled)&&line===first||mine(labels[i]))&&rest.every((next,n)=>lines[i+1+n]===next))
  })
}

// 사양서 자료는 이 안에만 둔다. 다른 화면은 돌려주는 함수를 쓴다.
export function createSpecificationsView({host,finder,processes,customers,getOrders,getRows,getEstimates,findModel,orderLine,orderNo,safe,can,josa,nameKey,plainText,matchesSpec,
  openFinder,bothSides,arrayText,quantityText,reason,load,refresh,cancelDialog,searchList,backLink,stateBadge,redrawHere,refocus,unsaved,setUnsaved}){
  let specs=[]
  // 다른 화면이 사양서에 넣고 있는 모델과 그 사람의 이름
  let holders=new Map()
  const holds=createHolds(reason)
  const get=id=>specs.find(s=>s.id===id)
  // 수주 화면에서 모델이 든 사양서와 지금 있는 공정을 보인다.
  function link(id){
    const s=get(id)
    return s?`<a href="#specs/${id}">사양서 ${safe(s.number||('초안 #'+s.id))} ↗</a>${s.process?` ${processes.place(s)}`:''}`:''
  }

  // 불러오기의 필터로 쓰는 사양이다. [이름, 화면에 보일 값]
  const specFilters={
    material:['재질',s=>s.material],layers:['층수',s=>s.layers&&s.layers+'층'],thickness:['두께',s=>s.thickness&&s.thickness+' mm'],
    cu_inner:['내층',s=>s.layers&&s.layers<=2?'없음':ozText(s.cu_inner)],cu_outer:['외층',s=>ozText(s.cu_outer)],
    psr:['PSR',s=>bothSides(s.psr_top,s.psr_bottom)],finish:['표면처리',s=>s.finish]
  }
  const specValue=(spec,key)=>specFilters[key][1](spec)||'미입력'
  // 1.6과 1.60, 1oz와 1 OZ, 대소문자만 다른 값은 같은 것으로 본다. 적지 않은 값은 빈 글자다.
  function specKey(spec,key){
    const text=specFilters[key][1](spec)
    return text?(nameKey(text)||plainText(text)).replace(/\d+(\.\d+)?/g,n=>String(Number(n))):''
  }

  /* 수주 대기 모델 불러오기. first는 사양서의 첫 모델, used는 이미 넣은 모델 번호, add는 고른 모델과 창이 아직 열려 있는지 알려 주는 함수를 받아 넣고, 넣지 못했으면 그 까닭을 돌려주는 함수다.
     own은 고치고 있는 사양서다. 뺐지만 아직 저장하지 않은 모델은 투입이어도 다시 넣을 수 있다.
     칸의 필터에는 찾는 말과 다른 칸의 필터에 맞는 모델이 가진 값만 보인다. */
  function findWaiting(first,used,add,own){
    const filters={},chosen=new Set()
    // 납기가 이른 순이고 미정은 뒤에 둔다.
    const dueOf=m=>m.due_date||'9999-12-32'
    const gather=()=>getOrders().flatMap(o=>o.models).filter(m=>m.status==='대기'&&(!m.draft_id||m.draft_id===own)||own&&m.sheet_id===own)
      .sort((a,b)=>dueOf(a).localeCompare(dueOf(b))||a.id-b.id)
      .map(m=>({m,holder:used.has(m.id)?undefined:holders.get(m.id),names:[m.spec.name,m.order.customer,customers.get(m.order.customer_id).name,m.order.number,m.spec.material,m.spec.finish,m.spec.psr_top,m.spec.psr_bottom],
        keys:Object.fromEntries(Object.keys(specFilters).map(key=>[key,specKey(m.spec,key)]))}))
    let entries=gather(),gone=0
    const passes=(entry,but)=>Object.entries(filters).every(([key,value])=>key===but||entry.keys[key]===value)
    let shown=[]
    function options(hits,key){
      const values=new Map()
      for(const entry of hits.filter(entry=>passes(entry,key))){
        const value=values.get(entry.keys[key])||{text:specValue(entry.m.spec,key),count:0}
        value.count++
        values.set(entry.keys[key],value)
      }
      // 고른 값은 맞는 모델이 없어져도 남겨 풀 수 있게 한다.
      if(key in filters&&!values.has(filters[key])){
        const m=[...entries.map(entry=>entry.m),first].find(m=>m&&specKey(m.spec,key)===filters[key])
        values.set(filters[key],{text:m?specValue(m.spec,key):filters[key]||'미입력',count:0})
      }
      const sorted=[...values].sort(([a],[b])=>compareKeys(a,b))
      return `<option value="">전체</option>`+sorted.map(([value,{text,count}])=>
        `<option value="=${safe(value)}" ${filters[key]===value?'selected':''}>${safe(text)} (${count})</option>`).join('')
    }
    const form=openFinder('수주 대기 모델 불러오기','제품명, 고객사, 발주 번호, 사양 (예: 4층 1.6 금도금)',words=>{
      const hits=entries.filter(({m,names})=>matchesSpec(words,names,m.spec,[ozText(m.spec.cu_inner),ozText(m.spec.cu_outer)]))
      shown=hits.filter(entry=>passes(entry))
      return `<table class="waitingModels"><thead><tr><th><input type="checkbox" name="all" aria-label="보이는 모델 모두 고르기"></th><th>모델</th>
          ${Object.entries(specFilters).map(([key,[name]])=>`<th><label>${name}<select name="${key}" class="${key in filters?'on':''}">${options(hits,key)}</select></label></th>`).join('')}
          <th>ARRAY</th><th>수량</th><th>납기</th></tr></thead><tbody>
        ${shown.map(({m,holder})=>`<tr><td>${used.has(m.id)?'<small>들어 있음</small>':holder?`<small title="다른 사양서에 넣는 중입니다.">사용 중 · ${safe(holder)}</small>`:m.quantity===null?'<small title="발주에서 수량을 적어 주세요.">수량 없음</small>':`<input type="checkbox" value="${m.id}" aria-label="${safe(m.spec.name)} 고르기" ${chosen.has(m.id)?'checked':''}>`}</td>
          <td><b>${safe(m.spec.name)}</b><small>${safe(m.order.customer)} · ${orderNo(m.order)}</small></td>
          ${Object.keys(specFilters).map(key=>`<td>${safe(specValue(m.spec,key))}</td>`).join('')}
          <td>${arrayText(m.spec)}</td><td>${quantityText(m.quantity)}</td><td>${m.due_date||'미정'}</td></tr>`).join('')
          ||`<tr><td colspan="12">${entries.length?'조건에 맞는 모델이 없습니다.':'수주 대기 모델이 없습니다.'}</td></tr>`}</tbody></table>`
    },`<div role="status"></div><div class="productActions"><button type="button">닫기</button><button class="add">사양서에 넣기</button></div>`)
    finder.classList.add('wide')
    finder.onclose=()=>finder.classList.remove('wide')
    const {words}=form.elements,found=form.querySelector('.found'),status=form.querySelector('[role=status]'),submit=form.querySelector('.add')
    found.insertAdjacentHTML('beforebegin',`<div class="filterTools"><button type="button" class="quiet same">고른 모델과 같은 사양만</button>
      <button type="button" class="quiet clear">필터 지우기</button><small></small></div>`)
    const same=form.querySelector('.same'),clear=form.querySelector('.clear'),total=form.querySelector('.filterTools small')
    const boxes=()=>[...found.querySelectorAll('tbody input')]
    const base=()=>first||findModel([...chosen][0])
    function update(){
      const hidden=[...chosen].filter(id=>!shown.some(({m})=>m.id===id)).length
      total.textContent=`대기 모델 ${entries.length}개 가운데 ${shown.length}개`
      status.textContent=(gone?`고른 모델 가운데 ${gone}개는 그사이 대기 모델이 아니게 되었거나 다른 사람이 쓰고 있어 뺐습니다. `:'')+(hidden?`고른 모델 가운데 ${hidden}개는 지금 조건에 맞지 않아 보이지 않습니다. 넣을 때는 함께 들어갑니다.`:'')
      submit.textContent=chosen.size?`사양서에 넣기 (${chosen.size})`:'사양서에 넣기'
      submit.disabled=!chosen.size
      same.disabled=!base()
      clear.disabled=!Object.keys(filters).length
      found.querySelector('[name=all]').checked=boxes().length>0&&boxes().every(box=>box.checked)
      found.querySelector('[name=all]').disabled=!boxes().length
    }
    const show=words.oninput
    words.oninput=()=>{
      show()
      update()
    }
    same.onclick=()=>{
      for(const key of sameSpecs)filters[key]=specKey(base().spec,key)
      words.oninput()
    }
    clear.onclick=()=>{
      for(const key in filters)delete filters[key]
      words.oninput()
      words.focus()
    }
    found.onchange=event=>{
      const input=event.target
      if(input.matches('select')){
        if(input.value)filters[input.name]=input.value.slice(1)
        else delete filters[input.name]
        words.oninput()
        found.querySelector(`[name=${input.name}]`).focus()
        return
      }
      for(const box of input.name==='all'?boxes():[input]){
        box.checked=input.checked
        chosen[input.checked?'add':'delete'](Number(box.value))
      }
      update()
    }
    // 줄의 어디를 눌러도 고른다.
    found.onclick=event=>{
      if(!event.target.closest('input,label'))event.target.closest('tbody tr')?.querySelector('input')?.click()
    }
    form.onsubmit=async event=>{
      event.preventDefault()
      if(!chosen.size||form.inert)return
      // 먼저 쓰고 있는 사람이 없는지 서버가 답할 때까지 기다린다. 확인하지 못했으면 고른 것을 둔 채 다시 누르게 한다.
      form.inert=true
      const failed=await add([...chosen].map(findModel).filter(Boolean),()=>finder.open&&form.isConnected)
      if(!failed)return
      form.inert=false
      update()
      status.textContent=[failed,status.textContent].filter(Boolean).join(' ')
      submit.focus()
    }
    // 화면을 연 뒤에 올라온 모델도 보이게 다시 읽고, 달라졌으면 고른 것과 필터를 남긴 채 목록만 바꾼다. 읽지 못하면 있던 목록을 쓴다.
    async function reread(){
      // 방금 뺀 모델이 풀린 뒤에 읽는다.
      try{
        await holds.settled()
        while(!await refresh());
      }catch{return}
      if(!finder.open||!form.isConnected||form.inert)return
      const facts=()=>JSON.stringify(entries.map(({m,holder,names})=>[m.id,holder,m.quantity,m.due_date,m.spec,names])),before=facts()
      entries=gather()
      if(facts()===before)return
      for(const id of chosen)if(!entries.some(({m,holder})=>m.id===id&&m.quantity!==null&&!holder)){
        chosen.delete(id)
        gone++
      }
      const at=document.activeElement,top=found.scrollTop,kept=found.contains(at)&&(at.name?`[name="${at.name}"]`:at.value&&`[value="${at.value}"]`)
      finder.redraw()
      update()
      found.scrollTop=top
      if(kept)found.querySelector(kept)?.focus({preventScroll:true})
    }
    update()
    reread()
  }

  const modelCells=({spec,quantity,due_date})=>({name:spec.name,...sizesOf(spec),quantity:quantity===null?'':quantityText(quantity),kit:kitText(spec,quantity),
    cu_outer:ozText(spec.cu_outer)||'',psr_top:spec.psr_top||'',psr_bottom:spec.psr_bottom||'',silk_top:spec.silk_top||'',silk_bottom:spec.silk_bottom||'',
    finish:spec.finish||'',due:due_date||''})
  const sizeKeys=['pcs_size','array','kit_size']
  // 줄에 고친 값이 있는지. 크기 칸이 생기기 전에 저장한 줄(unsized)에서는 빈 크기를 고친 것으로 보지 않는다.
  function changedLine({m,cells,unsized}){
    const auto=modelCells(m)
    return Object.keys(rowNames).some(key=>(cells[key]||'')!==(auto[key]||'')&&(cells[key]||!unsized||!sizeKeys.includes(key)))
  }
  // 넣은 줄로 채우는 머리 칸이다.
  function autoCells(rows){
    const models=rows.map(({m})=>m),first=models[0]?.spec||{},loss=String(sheetSetup.loss(first.layers)??'')
    return {print:sheetSetup.prints[0]||'',layers:String(first.layers??''),thickness:String(first.thickness??''),
      cu_inner:ozText(first.cu_inner)||'',cu_outer:ozText(first.cu_outer)||'',company:[...new Set(models.map(m=>m.order.customer))].join(', '),
      due:models.map(m=>m.due_date).filter(Boolean).sort()[0]||'',special:[sheetSetup.special,...noteTexts(notedLines(rows))].filter(Boolean).join('\n'),method:sheetSetup.method,
      gap:models.length?String(sheetSetup.gap(models.map(m=>m.spec))):'',loss_width:loss,loss_height:loss}
  }
  // 한 장에 섞인 다른 사양을 알린다. 저장을 막지는 않는다.
  const groupsOf=(models,key)=>Map.groupBy(models,m=>specKey(m.spec,key))
  function mixedSpecs(models){
    return ['material',...sameSpecs].flatMap(key=>{
      const groups=groupsOf(models,key)
      if(groups.size<2)return []
      return [`${josa(specFilters[key][0],'이','가')} 다릅니다: ${[...groups.values()].map(([m,...rest])=>
        `${specValue(m.spec,key)} ${m.spec.name}${rest.length?` 외 ${rest.length}개`:''}`).join(' / ')}`]
    })
  }

  // 발행 자료(publication)가 생기기 전에 발행한 사양서의 담당자. 발주에 적힌 담당자, 처음 이은 받은 메일의 보낸 사람(고객사에 저장했으면 그 이름) 차례이고, 없으면 모델을 불러온 견적서에 적은 담당자다.
  function contactOf(m){
    const sender=m.order.mails.map(l=>customers.senderName(m.order.customer_id,getRows().find(row=>row.id===l.mid))).find(Boolean)
    return m.order.party.person||sender||getEstimates().find(e=>e.id===m.estimate_id)?.revisions.find(r=>r.revision===m.revision)?.sheet?.head?.person||''
  }

  /* 화면과 인쇄가 함께 쓰는 양식. 위쪽은 32칸 격자이고 edit이면 칸을 바로 고친다. fixed면 모델과 수량은 고치지 않는다. */
  function specPaper({number,typed,made,cells,lines,fixed,recalled},edit){
    const field=(key,name,text='')=>edit?`<div role="textbox" contenteditable="plaintext-only" data-key="${key}" aria-label="${safe(name)}" ${key==='special'?'aria-multiline="true"':''}>${safe(text)}</div>`:safe(text)
    const cell=(span,key,look='',rows=1)=>`<td colspan="${span}" rowspan="${rows}" class="${look}">${field(key,headNames[key],cells[key])}</td>`
    const label=(span,text,look='',rows=1)=>`<th colspan="${span}" rowspan="${rows}" class="${look}">${text}</th>`
    const {prints,steps}=sheetSetup
    const print=edit&&prints.length?`<select data-key="print" aria-label="인쇄 종류">${[...new Set([...prints,cells.print||''])].map(text=>
      `<option ${text===(cells.print||'')?'selected':''}>${safe(text)}</option>`).join('')}</select>`:field('print','인쇄 종류',cells.print)
    // 회수한 종이인 줄 알도록 양식 위에 크게 겹쳐 찍는다.
    return `${recalled?`<div class="recallMark">회수<small>${safe(recalled)}</small></div>`:''}<table class="specHead"><colgroup>${'<col>'.repeat(32)}</colgroup>
      <tr><td colspan="4" rowspan="3" class="qr">${number?`<img src="./spec-qr/${encodeURIComponent(number)}" alt="작지번호 QR">`:''}</td><td colspan="10" rowspan="3" class="print ${cells.print&&cells.print===prints[0]?'usual':''}">${print}</td>
        <td colspan="18" class="number">${number?safe(number):edit?`<div role="textbox" contenteditable="plaintext-only" data-key="number" aria-label="작지번호" data-empty="작지번호 (비워 두면 저절로 붙습니다)">${safe(typed)}</div>`:''}</td></tr>
      <tr>${label(4,'생산 번호')}<td colspan="6"></td>${label(4,'생산 구분')}${cell(4,'kind')}</tr>
      <tr><td colspan="18">${safe(made)}</td></tr>
      <tr>${label(3,'원판당<br>재단 수')}${label(3,'판넬당<br>PCS')}${label(3,'KIT당<br>PCS')}${label(3,'원판당<br>PCS')}${label(2,'납품<br>수량','',2)}${cell(2,'deliver','',2)}${label(2,'PCS','',2)}
        ${label(2,'투입<br>수량','',2)}${cell(2,'put','',2)}${label(2,'PCS','',2)}${label(8,'판넬 크기')}</tr>
      <tr>${cell(3,'cut')}${cell(3,'per_panel')}${cell(3,'per_kit')}${cell(3,'per_sheet')}${cell(3,'panel_width','red')}<td colspan="2" class="red">X</td>${cell(3,'panel_height','red')}</tr>
      <tr>${label(4,'작지번호')}<td colspan="6" class="red">${safe(number||'')}</td>${label(6,'고객사')}${cell(6,'company')}${label(4,'도금 여부')}${cell(6,'plating')}</tr>
      <tr class="tall">${label(4,'층수','yellow')}${cell(2,'layers','red')}${label(2,'층','yellow')}${label(2,'두께','yellow')}${cell(2,'thickness','red')}${label(2,'T','yellow')}
        ${label(3,'내층 동박','yellow')}${cell(2,'cu_inner','red')}${label(3,'외층 동박','yellow')}${cell(2,'cu_outer','red')}${label(3,'내층 연결','yellow')}${cell(5,'link','red')}</tr>
      <tr>${label(12,'특이사항')}${label(4,'제품 간격')}${cell(2,'gap','red')}${label(2,'mm')}${label(6,'판넬 여백')}${cell(2,'loss_width','red')}<td colspan="2" class="red">X</td>${cell(2,'loss_height','red')}</tr>
      <tr class="tall">${cell(12,'special','red')}${label(3,'판넬 수량','yellow')}${cell(2,'panels','red')}${label(2,'장','yellow')}${label(2,'납기','yellow')}${cell(4,'due','red')}
        ${label(3,'도금 종류','yellow')}${cell(4,'method','red')}</tr></table>
      <table class="specModels ${lines.length>1?'numbered':''}"><colgroup>${Object.values(rowNames).map(([,width])=>`<col style="width:${width}%">`).join('')}</colgroup>
        <thead><tr>${Object.values(rowNames).map(([name])=>`<th>${name}</th>`).join('')}</tr></thead><tbody>
        ${lines.map((line,i)=>`<tr data-line="${i}">${Object.entries(rowNames).map(([key,[name]])=>`<td>${fixed&&['quantity','kit'].includes(key)?safe(line.cells[key]||''):field(key,`${i+1}번 줄 ${name}`,line.cells[key])}${
          edit&&!fixed&&key==='due'?`<button type="button" class="drop" title="사양서에서 빼기" aria-label="${safe(line.cells.name)} 빼기">×</button>`:''}</td>`).join('')}</tr>`).join('')
          ||`<tr><td colspan="${Object.keys(rowNames).length}">${edit?'[수주 대기 모델 불러오기]로 모델을 넣어 주세요.':''}</td></tr>`}</tbody></table>
      <table class="specSteps"><tr><th>NO</th>${processes.list().map((_,i)=>`<th>${i+1}</th>`).join('')}</tr><tr><th>공정</th>${processes.list().map(p=>`<th>${safe(p.name).replace(/\([^)]*\)/g,'<b>$&</b>')}</th>`).join('')}</tr>
        ${steps.map(name=>`<tr><th>${name}</th>${'<td></td>'.repeat(processes.list().length)}</tr>`).join('')}</table>`
  }

  // 저장한 사양서를 읽기만 하는 양식. 인쇄와 공정 화면이 함께 쓴다.
  const paper=({number,made,head,rows,recalled})=>specPaper({number,made,cells:head.cells,lines:rows,recalled})

  // 저장한 사양서만 새 탭에 연다.
  function printSheet(id){
    let s=get(Number(id))
    if(!s?.number){
      host.innerHTML='<h1>사양서 보기</h1><section class="empty">사양서를 찾을 수 없습니다. <a href="#specs">사양서 목록 →</a></section>'
      return
    }
    if(s.publication)s={...s,...s.publication.document}
    const {number}=s
    document.title=['사양서',number,s.head.cells.company].filter(Boolean).join('_')
    host.innerHTML=`<style>@page{size:A4 portrait;margin:0}</style>
      <div class="printBar"><b>사양서 ${safe(number)}</b><small>인쇄 창에서 대상을 ‘PDF로 저장’으로 고르면 PDF로 남습니다.</small>
        <button type="button">인쇄</button></div><div id="papers"><section class="specPaper">${paper(s)}</section></div>`
    host.querySelector('.printBar button').onclick=async current=>{
      // QR이 빠진 종이를 뽑지 않는다.
      try{await host.querySelector('.qr img').decode()}catch{return alert('QR을 불러오지 못했습니다. 새로고침한 뒤 인쇄해 주세요.')}
      if(current())print()
    }
    output('spec',s.id,1,host.querySelector('.printBar'),host.querySelector('#papers'))
  }

  // 상태와 `…`. 회수했으면 누르면 사유가 보이고, 더 할 수 있는 일이 없다.
  const badge=s=>s.status==='회수'?cancelDialog.reasonButton('spec',s.id,s.number,stateBadge(s),'회수 사유'):stateBadge(s)
  const control=s=>!s.number||!can('specifications')||s.status==='회수'?badge(s):`<span class="state">${badge(s)}<button type="button" class="more" data-spec="${s.id}" aria-haspopup="menu" aria-label="${safe(s.number||('초안 #'+s.id))} 상태 변경">…</button></span>`
  const showReason=id=>cancelDialog.show(get(id).number,get(id).recall_reason,'회수 사유')
  // 상태 메뉴에 넣을 이름과 할 일이다.
  function menu(id){
    const s=get(id)
    return [['회수',()=>{
      if(unsaved()&&!confirm('저장하지 않은 내용은 사라집니다. 계속할까요?'))return
      cancelDialog.ask({title:'사양서 회수',name:s.number,reason:'회수 사유',unsure:'새로고침해 사양서의 상태를 확인해 주세요.',
        warn:`넣은 모델 ${s.rows.length}개가 수주 대기로 돌아갑니다. 회수는 되돌릴 수 없고, 현장에 있는 종이는 따로 거두어야 합니다.`,send:why=>recall(s,why)})
    }]]
  }
  // 회수하지 못했으면 그 까닭을 돌려준다.
  async function recall(s,why){
    const redraw=redrawHere()
    const result=await fetch('./spec-recall',{method:'POST',body:JSON.stringify({sheet:s.id,version:s.version,moves:s.moves,reason:why})})
    if(!result.ok)return reason(result,'회수하지 못했습니다. 새로고침해 확인해 주세요.')
    if(await redraw())refocus(`[data-why="spec/${s.id}"]`)
  }

  // 목록의 값은 모두 저장한 양식에서 읽는다. 회수한 뒤 발주나 모델이 지워져도 그대로 보인다.
  const namesOf=s=>s.rows.map(({cells})=>cells.name||'제품명 없음')
  const placeText=s=>s.status==='회수'?(s.recalled_from?safe(processes.name(s.recalled_from))+' <small>에서 멈춤</small>':'—'):s.process?processes.place(s):'—'
  function drawTable(list){
    return `<section><table class="specList"><tr><th>작지번호</th><th>고객사</th><th>모델</th><th>층수 · 두께</th><th>납기</th><th>작성일</th><th>지금 공정</th><th>상태</th></tr>
      ${list.map(s=>{
        const {cells}=s.head,names=namesOf(s)
        return `<tr><td><a href="#specs/${s.id}">${safe(s.number||('초안 #'+s.id))}</a></td><td>${safe(cells.company||'')}</td><td>${safe(names[0])}${names.length>1?` 외 ${names.length-1}개`:''}</td>
          <td>${safe([cells.layers&&cells.layers+'층',cells.thickness&&cells.thickness+' mm'].filter(Boolean).join(' · ')||'미입력')}</td><td>${safe(cells.due||'미정')}</td><td>${s.made}</td><td>${placeText(s)}</td><td>${control(s)}</td></tr>`
      }).join('')}</table></section>`
  }
  function renderList(){
    host.innerHTML=`<div class="productTitle"><h1>사양서 목록 <span>${specs.length}</span></h1><button type="button" id="newSpec" ${can('specifications')?'':'disabled title="사양서를 변경할 권한이 없습니다."'}>＋ 신규 발주</button></div><div id="list"></div>`
    host.querySelector('#newSpec').onclick=()=>{location.hash='specs/new'}
    searchList(host.querySelector('#list'),{page:'specs',name:'사양서',hint:'작지번호, 고객사, 모델명, 발주 번호',list:specs,
      texts:s=>[s.number,s.head.cells.company,...namesOf(s),...s.rows.map(row=>findModel(row.model)?.order.number)],
      states:['초안','등록','진행','회수'],stateOf:s=>s.status,draw:drawTable,none:'<section><center>등록한 사양서가 없습니다.</center></section>'})
  }

  // id가 new이면 새 사양서다. 저장하기 전에는 적은 값을 이 화면에만 둔다. 변경 권한이 없거나 회수했으면 양식을 보이기만 한다.
  function render(id,mode){
    if(!id)return renderList()
    if(mode==='print')return printSheet(id)
    let s=id!=='new'&&get(Number(id))
    if(id!=='new'&&!s){location.hash='specs';return}
    const source=mode==='copy'?s:null
    if(source){
      if(!source.number||!can('specifications')){location.hash='specs';return}
      s=null
    }
    const recalled=s?.recalled,editable=can('specifications')&&!recalled&&!s?.number
    // manual은 사람이 고쳐서 다시 계산하지 않는 칸이다.
    const sheet=s?{number:s.number,typed:s.requested_number||'',made:s.made,cells:{...s.head.cells},manual:new Set(s.head.manual),fixed:s.locked,recalled,lines:s.rows.map(row=>({m:findModel(row.model),cells:{...row.cells},unsized:!sizeKeys.some(key=>row.cells[key])}))}:
      {made:new Date().toLocaleDateString('sv-SE',{timeZone:'Asia/Seoul'}),cells:{},manual:new Set(),lines:[],typed:''}
    if(source){
      sheet.cells={...source.head.cells}
      sheet.manual=new Set(source.head.manual)
      sheet.lines=source.rows.flatMap(row=>{
        const m=findModel(row.model)
        return m?.status==='대기'&&!m.draft_id?[{m,cells:{...row.cells}}]:[]
      })
    }
    const barred=recalled?'disabled title="회수한 사양서입니다."':!editable?'disabled title="사양서를 변경할 권한이 없습니다."':sheet.fixed?'disabled title="공정에 들어간 뒤에는 모델을 더할 수 없습니다."':''
    const tools=`<div class="specTools"><small role="status"></small><button type="button" class="quiet copyRows">내역 복사${sheetSetup.ledger?`(${safe(sheetSetup.ledger)})`:''}</button><button type="button" class="quiet bring" ${barred}>수주 대기 모델 불러오기</button>
      <button type="button" class="quiet view" ${s?'':'disabled title="처음 저장한 뒤에 볼 수 있습니다."'}>사양서 보기 · PDF ↗</button><button type="button" class="save">사양서 저장</button></div>`
    host.innerHTML=`<div class="productTitle"><h1>${s?`사양서 ${safe(s.number||('초안 #'+s.id))}`:'사양서'}</h1></div>
      ${s?`<section class="detail">${backLink('specs')}<div class="specPlace">${control(s)} ${recalled?`<b>회수</b> ${recalled}　${s.recalled_from?`<b>멈춘 공정</b> ${safe(processes.name(s.recalled_from))}`:'공정에 넣기 전'}`:
        `<b>지금 공정</b> ${s.process?processes.place(s):s.recorded?'없음 (공정에서 뺐습니다)':'없음 (아직 찍지 않았습니다)'}`}</div><div class="specOrders">${
        [...Map.groupBy(sheet.lines.flatMap(line=>line.m||[]),m=>m.order)].map(([o,own])=>orderLine(o,own)).join('')}</div></section>`:`<p>${backLink('specs')}</p>`}
      ${tools}<div class="specNotes" role="status"></div><div class="specArea"><section class="specPaper"></section></div>`
    const paper=host.querySelector('.specPaper'),notes=host.querySelector('.specNotes'),copy=host.querySelector('.copyRows'),bring=host.querySelector('.bring'),save=host.querySelector('.save'),view=host.querySelector('.view')
    const status=host.querySelector('.specTools [role=status]')
    // 위로 옮겨 가도 적는 칸이 도구 줄에 가리지 않게 한다. 도구 줄은 좁은 화면에서 두 줄이 된다.
    new ResizeObserver(([{target}])=>paper.style.setProperty('--tools',target.offsetHeight+'px')).observe(host.querySelector('.specTools'))
    // 회수한 사양서의 모델은 그 뒤에 고치거나 지웠을 수 있어 저장한 칸만 보인다.
    const models=()=>recalled?[]:sheet.lines.map(line=>line.m)
    // 빈칸은 저장하지 않으므로 빼고 비교한다.
    const filled=cells=>Object.fromEntries(Object.entries(cells).filter(([,text])=>text).sort(([a],[b])=>a<b?-1:1))
    const draft=extensionDraft(s?.extensions||source?.extensions||{})
    const {changes}=draft
    const content=()=>JSON.stringify([changes,sheet.typed,filled(sheet.cells),sheet.lines.map(({m,cells})=>[m?.id,filled(cells)])])
    let saved,sent
    const dirty=()=>content()!==saved
    // 아직 저장하지 않아 다른 화면도 고를 수 있는 모델. 저장한 사양서에 든 것은 이미 투입이다.
    const adding=()=>sheet.lines.flatMap(({m})=>m?.status==="대기"&&(!s||m.draft_id!==s.id)?m.id:[])
    // 넣은 뒤에 다른 화면으로 넘어간 모델과 지금 쓰는 사람. 적은 값은 지우지 않고 알리기만 한다.
    let lost=new Map(),noted=''
    const hold=editable?holds.open(adding,list=>{
      // 저장의 답을 기다리는 동안에는 저장한 모델도 넘어간 것으로 나온다.
      if(sent!==undefined)return
      lost=new Map(list.map(({model,holder})=>[model,holder]))
      if(paper.isConnected)drawNotes()
    }):null
    function update(){
      save.disabled=draft.locked||!editable||!sheet.lines.length||!!s&&!dirty()
      copy.disabled=!s?.number||!!recalled
      bring.classList.toggle('quiet',sheet.lines.length>0)
      status.textContent=recalled?'회수한 사양서라 고칠 수 없습니다. 모델은 수주 대기로 돌아갔고, 다시 만들 때는 새 사양서로 만듭니다.':s?.number?'발행본입니다. 정정하려면 연결된 초안을 만드세요.':!editable?'조회 전용입니다. 사양서를 변경할 권한이 없습니다.':!s?'저장하면 초안이 모델을 확보합니다. 발행하면 작지번호가 정해지고 모델이 투입됩니다.':dirty()?'저장되지 않은 변경사항이 있습니다. 저장하면 제외한 모델을 다른 초안에 넣을 수 있습니다.':''
    }
    function drawNotes(){
      const taken=sheet.lines.filter(({m})=>m&&lost.has(m.id))
      const mixed=[...mixedSpecs(models()),...editable&&sheet.fixed?['공정에 들어간 사양서라 모델과 수량은 바꿀 수 없습니다. 나머지 칸은 고칠 수 있습니다.']:[],
        // 고친 뒤에 모델을 더 넣었거나 이미 저장한 사양서면 칸은 바꾸지 않고 알리기만 한다.
        ...noteTexts(editable?missingNotes(sheet.lines,sheet.cells.special):[]).map(text=>`특이사항에 이 내용이 그대로 있지 않습니다: ${text}`),
        ...taken.map(({m})=>`‘${m.spec.name}’ 모델은 ${lost.get(m.id)?`그사이 다른 사양서에 넣는 중입니다. (사용 중 · ${lost.get(m.id)})`:'이제 수주 대기 모델이 아닙니다.'} 적은 값은 남아 있고 저장할 때 다시 확인합니다.`)]
      const html=mixed.length?`<div class="note">${mixed.map(text=>`<div>${safe(text)}</div>`).join('')}</div>`:''
      // 1분마다 다시 볼 때 같은 글을 또 읽어 주지 않게 한다.
      if(noted!==html)notes.innerHTML=noted=html
      for(const row of paper.querySelectorAll('[data-line]'))row.classList.toggle('taken',taken.includes(sheet.lines[row.dataset.line]))
    }
    function draw(){
      paper.innerHTML=specPaper(sheet,editable)
      drawNotes()
      update()
    }
    // 모델을 넣거나 빼면 고치지 않은 머리 칸을 다시 채운다.
    function change(lines){
      sheet.lines=lines
      const auto=autoCells(lines)
      for(const key in auto)if(!sheet.manual.has(key))sheet.cells[key]=auto[key]
      draw()
      bring.focus()
    }
    bring.onclick=()=>findWaiting(models()[0],new Set(models().map(m=>m.id)),
      async(picked,open)=>{
        const {lost:refused,failed}=await hold.tell([...adding(),...picked.flatMap(m=>m.status==='대기'&&!m.draft_id?m.id:[])])
        // 답을 기다리는 사이 창을 닫았으면 넣지 않는다. 화면을 떠났으면 이미 모두 풀었다.
        if(!paper.isConnected)return
        if(!open())return void hold.tell()
        if(failed)return failed
        lost=new Map(refused.map(({model,holder})=>[model,holder]))
        finder.close()
        change([...sheet.lines,...picked.filter(m=>!lost.has(m.id)).map(m=>({m,cells:modelCells(m)}))])
        const missed=picked.filter(m=>lost.has(m.id))
        if(missed.length)status.textContent=missed.map(m=>`‘${m.spec.name}’ 모델은 ${lost.get(m.id)?`다른 사양서에 넣는 중이라 넣지 않았습니다. (사용 중 · ${lost.get(m.id)})`:'이제 수주 대기 모델이 아니라 넣지 않았습니다.'}`).join('\n')
      },s?.id)
    // 저장하지 않아도 화면에 보이는 값으로 복사한다.
    copy.onclick=()=>{
      const mixed=new Set(sameSpecs.filter(key=>groupsOf(models(),key).size>1))
      if(new Set(models().map(m=>m.order.customer)).size>1)mixed.add('company')
      const rows=ledgerRows(sheet.lines,{number:sheet.number,head:sheet.cells,mixed,contact:m=>s.publication?s.publication.document.models[m.id]?.contact??'':contactOf(m)})
      status.textContent=copyRows(rows)?`${sheet.lines.length}줄을 복사했습니다.${rows.missing.length?` 비어 있는 칸: ${rows.missing.join(', ')}`:''}`:'복사하지 못했습니다.'
    }
    let issue,cancel
    function lock(on){
      draft.lock(on)
      paper.inert=on
      save.disabled=on||!sheet.lines.length||!!s&&!dirty()
      bring.disabled=on||!!sheet.fixed
      view.disabled=on||!s?.number
      if(issue)issue.disabled=cancel.disabled=on
    }
    // 저장하지 못했거나 다시 읽지 못했으면 알릴 글을 돌려준다.
    async function submit(){
      const data={head:{cells:sheet.cells,manual:[...sheet.manual]},
        rows:sheet.lines.map(({m,cells})=>({model:m.id,cells,seen:{spec:m.spec,quantity:m.quantity,due_date:m.due_date}})),...s?{sheet:s.id,version:s.version,number:sheet.typed}:{number:sheet.typed,source:source?.id},extensions:changes,screen:hold.screen}
      const unknown='저장 결과를 확인하지 못했습니다. 사양서 목록을 새 탭에서 확인해 주세요.'
      // 답을 기다리는 사이 다른 화면으로 갔으면 그 화면을 옮기거나 다시 그리지 않는다. 자료는 화면을 옮길 때마다 새로 읽는다.
      const at=location.hash,left=()=>location.hash!==at||!paper.isConnected
      let result,message=unknown
      lock(true)
      sent=content()
      try{
        result=await fetch('./specs',{method:'POST',body:JSON.stringify(data)})
        const answer=result.ok?{}:await result.json().catch(()=>({})),why=answer.message
        // 까닭이 없는 5xx는 중간에서 온 답일 수 있어 저장됐는지 모른다.
        if(!result.ok&&(why||result.status<500)){
          message=why||'저장하지 못했습니다. 적은 값을 확인해 주세요.'
          // 다시 불러올 때 최신 모델이 보이게 한다. 적은 값은 그대로 둔다.
          if(!left())await refresh().catch(()=>false)
          // 적은 번호가 이미 있으면 적은 값을 둔 채 그 사양서를 새 탭에서 볼 수 있게 한다.
          if(answer.sheet)message=[why+' ',Object.assign(document.createElement('a'),{href:`#specs/${answer.sheet}`,target:'_blank',textContent:'그 사양서 보기 ↗'})]
        }
      }catch{}
      if(!result?.ok){
        lock(false)
        sent=undefined
        return message
      }
      // 저장했으면 새 화면을 그릴 때까지 잠가 두어 그사이 적은 값을 잃지 않게 한다. 다시 읽지 못했으면 잠근 채로 알린다.
      saved=sent
      hold.saved()
      const stale='저장했습니다. 새로고침해 주세요.'
      if(left())return stale
      try{
        if(!s)history.pushState(null,'',new URL(result.headers.get('Location'),location.href).hash)
        await load()
        if(location.hash===at)host.querySelector('.specTools [role=status]').textContent='저장했습니다.'
      }catch{return stale}
    }
    view.disabled=!s?.number
    if(s?.number&&can('specifications')){
      const revise=document.createElement('button')
      revise.textContent='정정 초안 만들기'
      view.after(revise)
      revise.onclick=()=>{location.hash='specs/'+s.id+'/copy'}
    }
    if(editable)editors('spec',host.querySelector('.specTools'),draft,
      ()=>({head:{cells:sheet.cells,manual:[...sheet.manual]},rows:sheet.lines.map(({m,cells})=>({model:m.id,cells}))}),
      values=>{
        if(Object.keys(values).some(key=>!(key in headNames)))throw Error('수정할 수 없는 제조 조건입니다.')
        for(const [key,value] of Object.entries(values)){
          if((sheet.cells[key]||'')===value)continue
          sheet.cells[key]=value
          sheet.manual.add(key)
        }
      },draw,status)
    if(s&&editable){
      cancel=document.createElement('button')
      cancel.textContent='초안 취소'
      cancel.onclick=async()=>{
        if(!confirm('초안을 지우고 확보한 모델을 풀까요?'))return
        const result=await fetch('./specs/'+s.id+'/cancel',{method:'POST',body:JSON.stringify({version:s.version})})
        if(!result.ok)return status.textContent=(await result.json()).message
        saved=content()
        location.hash='specs'
      }
      save.after(cancel)
      issue=document.createElement('button')
      issue.textContent='발행 · 투입'
      save.after(issue)
      // 발행이 확정된 화면에서는 조회만 다시 시도한다.
      async function showIssued(){
        status.textContent='발행했습니다. 발행본을 불러오는 중입니다.'
        try{
          await load()
        }catch{
          if(!issue.isConnected)return
          const retry=document.createElement('button')
          retry.textContent='다시 조회'
          retry.onclick=showIssued
          status.replaceChildren('발행했습니다. 발행본을 불러오지 못했습니다. ',retry)
        }
      }
      issue.onclick=async()=>{
        if(dirty())return status.textContent='변경 내용을 먼저 저장해 주세요.'
        if(!confirm('발행하고 모델을 투입할까요?'))return
        lock(true)
        try{
          const result=await fetch('./specs',{method:'POST',body:JSON.stringify({action:'issue',sheet:s.id,version:s.version})})
          if(!result.ok){
            const answer=await result.json()
            lock(false)
            status.textContent=answer.message||'발행할 수 없습니다.'
            if(answer.sheet){
              const link=document.createElement('a')
              link.href='#specs/'+answer.sheet
              link.target='_blank'
              link.textContent='그 사양서 보기'
              status.append(' ',link)
            }
            return
          }
        }catch(error){
          status.textContent=error.message
          lock(false)
          return
        }
        if(issue.isConnected)await showIssued()
      }
    }
    save.onclick=async()=>{
      const message=await submit()
      if(message)status.replaceChildren(...[message].flat())
    }
    // 견적서처럼 누른 즉시 새 탭을 열고, 고친 것이 있으면 저장한 뒤 보여 준다.
    view.onclick=async()=>{
      const tab=open('about:blank')
      if(!tab)return alert('새 탭을 열지 못했습니다. 브라우저의 팝업 차단을 확인해 주세요.')
      const message=dirty()&&await submit()
      if(message)status.replaceChildren(...[message].flat())
      // 저장했으면 이 화면을 다시 읽지 못했어도 새 탭에는 보인다.
      if(dirty())tab.close()
      else tab.location=new URL(`#specs/${s.id}/print`,location.href)
    }
    // KIT를 고치지 않은 줄은 고친 수량으로 다시 계산한다. 치는 도중의 수량과 우연히 같아질 수 있어 수량 칸에 들어올 때 한 번만 본다.
    let follows=false
    paper.addEventListener('focusin',event=>{
      const line=event.target.matches('[data-key=quantity]')&&sheet.lines[event.target.closest('[data-line]').dataset.line]
      if(line)follows=(line.cells.kit||'')===kitText(line.m.spec,line.cells.quantity)
    })
    paper.oninput=event=>{
      const box=event.target.closest('[data-key]'),{key}=box.dataset,line=sheet.lines[box.closest('[data-line]')?.dataset.line]
      const text=box.matches('select')?box.value:(key==='special'?box.innerText:box.innerText.replace(/\s+/g,' ')).trim()
      if(key==='number')sheet.typed=text
      else if(!line){
        sheet.cells[key]=text
        sheet.manual[text===autoCells(sheet.lines)[key]?'delete':'add'](key)
        if(key==='print')box.closest('td').classList.toggle('usual',!!text&&text===sheetSetup.prints[0])
        if(key==='special')drawNotes()
      }else{
        // 저절로 적은 특이사항은 고친 제품명을 따라간다. 다시 그리지 않아 쓰던 자리가 남는다.
        const follow=key==='name'&&!sheet.manual.has('special')&&(sheet.cells.special||'')===autoCells(sheet.lines).special
        line.cells[key]=text
        if(follow)paper.querySelector('[data-key=special]').textContent=sheet.cells.special=autoCells(sheet.lines).special
        if(key==='name')drawNotes()
        if(key==='quantity'&&follows)box.closest('tr').querySelector('[data-key=kit]').textContent=line.cells.kit=kitText(line.m.spec,text)
      }
      update()
    }
    paper.onclick=event=>{
      const drop=event.target.closest('.drop')
      if(!drop)return event.target.closest('td')?.querySelector('[data-key]')?.focus()
      const line=sheet.lines[drop.closest('tr').dataset.line]
      if(changedLine(line)&&!confirm(`‘${line.cells.name||'제품명 없음'}’ 줄에 고친 값이 있습니다. 사양서에서 뺄까요?`))return
      change(sheet.lines.filter(other=>other!==line))
      // 뺀 모델은 바로 다른 사람이 고를 수 있다.
      if(line.m)holders.delete(line.m.id)
      hold.again()
    }
    // Enter는 다음 칸으로 간다. 한글을 정하는 Enter와 여러 줄을 적는 특이사항은 그대로 둔다.
    paper.onkeydown=event=>{
      const box=event.target.closest('[contenteditable]')
      if(event.key!=='Enter'||event.isComposing||!box||box.dataset.key==='special')return
      event.preventDefault()
      const boxes=[...paper.querySelectorAll('[data-key]')],next=boxes[boxes.indexOf(box)+(event.shiftKey?-1:1)]
      next?.focus()
      if(next?.isContentEditable)getSelection().selectAllChildren(next)
    }
    // 붙여 넣은 줄바꿈 등은 칸을 떠날 때 저장할 모양으로 바꾼다.
    paper.addEventListener('focusout',event=>{
      const box=event.target.closest('[contenteditable]')
      if(!box)return
      const line=sheet.lines[box.closest('[data-line]')?.dataset.line]
      box.textContent=box.dataset.key==='number'?sheet.typed:(line||sheet).cells[box.dataset.key]||''
    })
    if(!s&&!source)sheet.cells=autoCells([])
    saved=content()
    setUnsaved(()=>paper.isConnected&&dirty()&&(content()!==sent||'saving'))
    draw()
  }

  return {replace:(list,held)=>{specs=list;holders=new Map(held.map(({model,holder})=>[model,holder]))},leave:holds.leave,get,link,menu,showReason,paper,render}
}
