import {createProductEditor} from './editor.js'

export function createProductsView({host:app,safe,can,customers,plainText,hasWords,searchList,backLink,quoteTable,
  getQuoteItems,getCombos,getRows,getOrders,getKits,kitTable,kitSizeText,arrayText,comboCells,
  reason,load,keepDrafts,quoteScreen,setKeys,openFinder,foundLimit,moreFound,having,finder,number,orderNo,bindRows}){
let data=[]
// 제품 찾기의 규칙. 제품명, 코드, 재질은 띄어쓰기와 붙임표, 밑줄이 달라도 같은 것으로 보고 칸마다 따로 비교한다.
const crossed=text=>plainText(text).replace(/[×*]/g,'x')
const nameKey=text=>crossed(text).replace(/[\s_-]+/g,'')
// 층수, 두께, 크기는 앞에서부터 맞아야 한다. '4층'으로 14층을, '1.6'으로 11.6 mm를 찾지 않는다.
// 제품명에 숫자가 많으므로 크기는 '100x'처럼 x를 적은 낱말만 비교한다.
function matchesProduct(words,p){
  const names=[p.name,p.code,p.material].filter(Boolean)
  const specs=[p.layers&&p.layers+'층',p.thickness&&p.thickness+'mm'].filter(Boolean),size=p.width?`${p.width}x${p.height}mm`:''
  return crossed(words).trim().replace(/(\d)\s*x\s*(?=\d|$)/g,'$1x').replace(/(\d)\s+(?=층|mm)/g,'$1').split(/\s+/).every(word=>{
    const key=nameKey(word)
    return specs.some(text=>text.startsWith(word))||word.includes('x')&&size.startsWith(word)||names.some(text=>key?nameKey(text).includes(key):crossed(text).includes(word))
  })
}

const {specFields,detailFields,bindSpecs,submitProduct,open:openProductDialog}=createProductEditor({
  app,safe,can,setKeys,customers,getProduct:id=>getProduct(id),getProducts:()=>data,getQuoteItems,getCombos,
  reason,load,keepDrafts,quoteScreen,findItem:(...args)=>findItem(...args),nameKey,productFacts:p=>productFacts(p)})
const customerLink=(id,name)=>customers.link(id,name)
const ownerName=p=>customers.get(p.customer_id).name
function ownerLink(p){
  return customerLink(p.customer_id,ownerName(p))
}
function productTable(items,list){
  const related=p=>{
    const used=getQuoteItems().filter(l=>l.product_id===p.id)
    return list.filter(r=>used.some(l=>l.quote_id===r.qid))
  }
  return `<table class="catalog">
        <tr><th>제품 코드</th><th>제품명</th><th>고객사</th><th>재질</th><th>층수</th><th>두께</th><th>제품 크기</th><th>연결 견적요청</th></tr>
        ${items.map(p=>`<tr>
          <td><a href="#products/${p.id}">${safe(p.code)}</a></td>
          <td><a href="#products/${p.id}">${safe(p.name)}</a></td>
          <td>${ownerLink(p)}</td><td>${safe(p.material||"—")}</td><td>${p.layers?p.layers+"층":"—"}</td><td>${p.thickness?p.thickness+" mm":"—"}</td><td>${sizeText(p)}</td><td>${related(p).length}건</td>
        </tr>`).join('')}
      </table>`
}
const usesProduct=(qid,pid)=>getQuoteItems().some(l=>l.quote_id===qid&&l.product_id===pid)
const sizeText=p=>p.width?`${p.width} × ${p.height} mm`:'미입력'
const getProduct=id=>data.find(p=>p.id===Number(id))
const productLabel=p=>safe(customers.get(p.customer_id).name+' · '+p.code+' · '+p.name)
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
const productFacts=p=>safe([p.code,p.material,p.layers&&p.layers+'층',p.thickness&&p.thickness+' mm',p.width&&sizeText(p)].filter(Boolean).join(' · '))
const productHint='제품명, 제품 코드, 사양 (예: 4층 1.6 100x80)'
function findProduct(e,insert,show){
  const form=openFinder('제품 찾기',productHint,words=>{
    const list=data.filter(p=>p.customer_id===e.customer_id&&matchesProduct(words,p))
    return list.slice(0,foundLimit).map(p=>`<div class="hit"><div><b>${safe(p.name)}</b>
        <small>${productFacts(p)}</small></div>
        <button type="button" data-product="${p.id}">넣기</button></div>`).join('')+moreFound(list.length)
      ||`<small>${words.trim()?`${safe(having(words.trim()))}제품이 이 고객사에 없습니다.`:'이 고객사에 등록된 제품이 없습니다.'}</small>`
  },'<div role="status"></div><div class="productActions"><small>빈 줄에 사양과 지난 요청의 ARRAY, KIT 크기를 넣습니다. 수량과 단가는 표에서 적습니다.</small><button type="button">닫기</button></div>')
  bindRows(form,e,'product','',insert,row=>show(row,'pcs'))
}
// 등록된 제품을 찾아 넣는다. 지난 요청과 발주 가운데 최근에 적은 ARRAY와 KIT 크기를 보여 주고 그 값 그대로 넣는다.
function findItem(screen,words=''){
  let source,list,lastOf,countOf,adding=false
  const order=(a,b)=>(a?.at||'').localeCompare(b?.at||'')||(a?.quote_id||0)-(b?.quote_id||0)
  // 저장한 뒤 자료를 다시 읽었을 때만 새로 모은다. 지금 요청이나 발주와 취소한 것은 지난 기록이 아니다.
  function gather(){
    source=getQuoteItems()
    lastOf=new Map()
    countOf=new Map()
    const past=new Map(getRows().filter(r=>r.qid&&r.qid!==screen.quote&&r.status!=='취소').map(r=>[r.qid,r]))
    const uses=getQuoteItems().filter(i=>past.has(i.quote_id)).map(i=>({...i,at:past.get(i.quote_id).created,from:'요청',no:number(past.get(i.quote_id))}))
    for(const o of getOrders().filter(o=>o.id!==screen.order))for(const m of o.models)
      if(m.status!=='취소')uses.push({...m.spec,product_id:m.product_id,at:m.created,from:'발주',no:orderNo(o)})
    for(const use of uses){
      const last=lastOf.get(use.product_id)
      countOf.set(use.product_id,(countOf.get(use.product_id)||0)+1)
      if(order(use,last)>=0)lastOf.set(use.product_id,use)
    }
    list=data.filter(p=>p.customer_id===screen.customer_id).sort((a,b)=>order(lastOf.get(b.id),lastOf.get(a.id)))
  }
  // 조합했던 제품은 조합의 KIT 크기가 아니라 그 품목에 적은 크기만 가져온다.
  function lastText(p){
    const last=lastOf.get(p.id)
    if(!last)return '지난 요청 없음 · ARRAY 1 × 1'
    const more=countOf.get(p.id)-1
    return safe([`지난 ${last.from} ${last.at.slice(0,10)}`,last.no,`ARRAY ${arrayText(last)}`,
      `KIT ${kitSizeText(last)}${!last.kit_width&&last.combo_id?' (조합)':''}`+(more?` 외 ${more}건`:'')].map(text=>text.replaceAll(' ','\u00a0')).join(' · '))
  }
  const form=openFinder('제품 찾기',productHint,text=>{
    if(source!==getQuoteItems())gather()
    const hits=list.filter(p=>matchesProduct(text,p)),name=text.trim(),used=screen.used()
    return hits.slice(0,foundLimit).map(p=>`<div class="hit item"><div><b>${safe(p.name)}</b><small>${productFacts(p)}</small>
        ${p.note?`<small>${safe(p.note.split('\n')[0])}</small>`:''}<small>${lastText(p)}</small></div>
        ${used.has(p.id)?'<em>이미 들어 있음</em>':''}${used.has(p.id)&&!screen.repeat?'':`<button type="button" data-add="${p.id}">추가</button>`}</div>`).join('')+moreFound(hits.length)
      ||`<small>${name?`${safe(having(name))}제품이 이 고객사에 없습니다.`:'이 고객사에 등록된 제품이 없습니다.'}</small>${can('products')?'<button type="button" class="newProduct">＋ 제품 등록</button>':''}`
  },'<div role="status"></div><div class="productActions"><small>지난 ARRAY와 KIT 크기를 함께 넣습니다.</small><button type="button">닫기</button></div>')
  const found=form.querySelector('.found'),status=form.querySelector('[role=status]'),search=form.elements.words
  finder.stay=location.hash
  if(words){
    search.value=words
    finder.redraw()
  }
  async function add(pid){
    if(adding)return
    const last=lastOf.get(pid),button=found.querySelector(`[data-add="${pid}"]`)
    adding=found.inert=true
    try{
      const {array_none,array_cols,array_rows,kit_width,kit_height}=last||{array_none:false,array_cols:1,array_rows:1,kit_width:null,kit_height:null}
      const message=await screen.add(getProduct(pid),{array_none,array_cols,array_rows,kit_width,kit_height})
      if(message){
        status.textContent=message
        return
      }
      status.textContent=`‘${getProduct(pid).name}’ 제품을 ${screen.place}에 넣었습니다.`
      search.focus()
      search.select()
    }catch{status.textContent='추가 결과를 확인하지 못했습니다. 새로고침해 확인해 주세요.'}
    finally{
      adding=found.inert=false
      if(button.isConnected)button.focus()
    }
  }
  found.onclick=event=>{
    const button=event.target.closest('button')
    if(button?.dataset.add)return add(Number(button.dataset.add))
    if(!button)return
    const name=search.value.trim().slice(0,100)
    finder.close()
    screen.create(name)
  }
  // 발주 화면에서는 이어서 수량을 적는다.
  finder.onclose=()=>(app.querySelector('#orderForm [name=quantity]:invalid')||app.querySelector('.findItem'))?.focus({preventScroll:true})
}
function renderCatalog(id,list){
  if(!id){
    app.innerHTML=`<div class="productTitle"><h1>제품 목록 <span>${data.length}</span></h1><button class="newProduct" ${can('products')?'':'disabled'}>＋ 제품 등록</button></div><div id="list"></div>`
    searchList(app.querySelector('#list'),{page:'products',name:'제품',hint:'제품 코드, 제품명, 고객사, 재질, 특이사항',list:data,
      texts:p=>[p.code,p.name,ownerName(p),p.material,p.note],
      draw:found=>`<section>${productTable(found,list)}</section>`,none:'<section class="empty">등록된 제품이 없습니다.</section>'})
    app.querySelector(".newProduct").onclick=()=>openProductDialog()
    return
  }
  const p=data.find(p=>p.id===Number(id))
  if(!p){location.hash='products';return}
  const relatedKits=getKits().filter(k=>k.items.some(i=>i.product===p.id))
  const requests=list.filter(r=>usesProduct(r.qid,p.id))
  app.innerHTML=`<h1>제품 상세</h1>
    <section class="detail">
      ${backLink('products')}
      <div><small>제품 코드　${safe(p.code)}</small><h2>${safe(p.name)}</h2></div><footer><b>고객사　${ownerLink(p)}</b>${can('products')?`<a href="#kits/new/${p.id}">＋ 이 제품으로 키트 만들기</a>`:'조회 전용'}</footer>
      <form id="productSpecs" class="measure">${specFields()}${detailFields()}
        <div class="productActions"><small role="status"></small><button type="submit">사양 저장</button></div></form>
    </section>
    ${relatedKits.length?'<h3>구성 키트</h3>'+kitTable(relatedKits):''}
    <h3>연결된 견적요청 <span>${requests.length}</span></h3>
    <section>${requests.length?quoteTable(requests):
      '<center>연결된 견적요청이 없습니다.<p><a href="#quotes">견적요청 목록으로 이동 →</a></p></center>'}</section>`
  const specs=app.querySelector('#productSpecs')
  bindSpecs(specs,p)
  if(!can('products'))specs.querySelector('button').disabled=true
  specs.onsubmit=event=>{
    event.preventDefault()
    submitProduct(specs,'./product-specs',{product:p.id})
  }
}

function productPanel(request){
  const qid=request.qid
  const items=getQuoteItems().filter(i=>i.quote_id===qid)
  const {combined,pickCell,kitCell}=comboCells(items)
  return `<div id="products"><b>요청 제품　<span>${items.length}</span></b>
    ${request.status==='완료'?'<small class="note">여기서 고친 내용은 이미 만든 견적서에 반영되지 않습니다.</small>':''}
    <div class="itemTable"><table><thead><tr><th>선택</th><th>제품명</th><th>구분</th><th>제품 크기</th><th>ARRAY</th>${combined?'<th>KIT 사이즈 (mm)</th>':''}<th>관리</th></tr></thead>
    <tbody>${items.map(i=>{
      const p=getProduct(i.product_id)
      return `<tr>${pickCell(i,p)}<td class="name"><button type="button" class="textButton" data-open="${i.id}">${safe(p.name)}</button></td>
        <td>${i.type}</td><td>${sizeText(p)}</td><td>${arrayText(i)}</td>${kitCell(i)}
        <td><button type="button" class="copy" data-copy="${i.id}">복사</button>
          <button type="button" class="remove" data-remove="${i.id}">삭제</button></td></tr>`
    }).join('')||'<tr><td colspan="6">[제품 찾기]로 등록된 제품을 넣거나 새 제품을 등록해 주세요.</td></tr>'}</tbody></table></div>
    <div class="tableActions"><button type="button" class="findItem">제품 찾기</button><button type="button" class="newProduct">＋ 제품 등록</button>
      <button type="button" class="combine" disabled title="제품을 2개 이상 선택해 주세요.">조합하기</button></div>
    <small role="status"></small></div>`
}

return {requestPanel:productPanel,replace:items=>{data=items},all:()=>data,get:getProduct,table:productTable,label:productLabel,
  ownerName,ownerLink,sizeText,uses:usesProduct,render:renderCatalog,openEditor:openProductDialog,
  find:findItem,findForEstimate:findProduct,facts:productFacts,specTable,nameKey,matches:matchesProduct}
}
