// KIT 단일 저장소, 목록·상세·구성 편집·배치도. 제품은 공개 조회만 사용한다.
const arrayText=i=>i.array_none?'없음':i.array_cols?`${i.array_cols} × ${i.array_rows}`:'미입력'
const kitSizeText=i=>i.kit_width?`${i.kit_width} × ${i.kit_height} mm`:'미입력'

export function createKitsView({host:app,products,safe,can,searchList,backLink,quoteTable,getRows,getEstimates,reason,redrawHere,reread,openSaved}){
let data=[],combos=[]
const getProduct=id=>products.get(id)
const productLabel=p=>products.label(p)
const ownerName=p=>products.ownerName(p)
const ownerLink=p=>products.ownerLink(p)
const sizeText=p=>products.sizeText(p)
const kitSummary=k=>`${k.cols}×${k.rows} · ${k.items.map(i=>safe(getProduct(i.product).code)+' × '+i.quantity).join(', ')}`
const kitNo=k=>'K-'+String(k.id).padStart(4,'0')
const kitTitle=k=>k.name||getProduct(k.items[0].product).name+(k.items.length>1?' 외 '+(k.items.length-1)+'종':'')
const kitName=k=>safe(kitTitle(k))
function sizeFields(p){
  return `<label>가로 (mm)<input type="number" name="width" min="0" step="any" required value="${p.width??''}"></label>
    <label>세로 (mm)<input type="number" name="height" min="0" step="any" required value="${p.height??''}"></label>`
}
function kitDiagram(k){
  if(!k.width)return '<small>키트 크기를 입력하면 도형이 표시됩니다.</small>'
  const scale=Math.min(600/k.width,320/k.height)
  const w=k.width*scale,h=k.height*scale
  const cw=w/k.cols,ch=h/k.rows
  const palette=['#2965cc','#008271','#964eb1','#b66715','#ac365c']
  const color=n=>palette[n%palette.length]
  let content='',pos=0,scaled=false
  const dense=cw<3||ch<3||k.cols*k.rows>2000
  if(!dense)k.items.forEach((item,n)=>{
    const p=getProduct(item.product)
    // 예전에 가로와 세로를 바꿔 저장한 키트는 제품을 돌려야 칸에 맞는다.
    const fitOf=(width,height)=>width?Math.min(1,cw/(width*scale),ch/(height*scale)):1
    const [width,height]=fitOf(p.height,p.width)>fitOf(p.width,p.height)?[p.height,p.width]:[p.width,p.height]
    const fit=fitOf(width,height)
    if(fit<0.999999)scaled=true
    const pw=width?width*scale*fit:cw*.9
    const ph=height?height*scale*fit:ch*.9
    for(let j=0;j<item.quantity;j++,pos++){
      const x=(pos%k.cols+.5)*cw,y=(Math.floor(pos/k.cols)+.5)*ch
      content+=`<rect x="${x-pw/2}" y="${y-ph/2}" width="${pw}" height="${ph}"
        fill="${color(n)}" fill-opacity=".14" stroke="${color(n)}" ${p.width?'':'stroke-dasharray="4 3"'}>
        <title>${safe(p.code)} · ${sizeText(p)}</title></rect>`
      if(pw>32&&ph>18){
        const label=pw>p.code.length*12+10?safe(p.code):String(n+1)
        content+=`<text x="${x}" y="${y+4}" fill="${color(n)}" font-size="12">${label}</text>`
      }
    }
  })
  return `<figure class="drawing">
    <svg viewBox="-88 ${-56-Math.max(0,55-h/2)} ${w+112} ${Math.max(110,h)+78}" role="img" aria-label="키트 크기 ${sizeText(k)}, 가로 ${k.cols}개 세로 ${k.rows}개" text-anchor="middle">
      <g stroke="#586b84" fill="none"><path d="M0 -8V-33 M${w} -8V-33 M0 -25H${w} M-8 0H-32 M-8 ${h}H-32 M-25 0V${h}"/></g>
      <g font-size="14" fill="#223953" font-weight="bold">
        <text x="${w/2}" y="-34">${k.width} mm</text>
        <text transform="translate(-39 ${h/2}) rotate(-90)">${k.height} mm</text>
      </g>
      <rect width="${w}" height="${h}" fill="white" stroke="#263d56" stroke-width="2"/>
      ${content}
    </svg>
    <figcaption>${k.items.map((i,n)=>`<b style="color:${color(n)}">${n+1}. ${safe(getProduct(i.product).code)} × ${i.quantity}개</b>`).join('')}
    <small>${dense?'배열이 촘촘해 외곽만 표시합니다.':'제품 수량에 따른 예시 배치입니다.'}
    ${scaled?'칸보다 큰 제품은 축소해 표시했습니다.':''}
    ${!dense&&k.items.some(i=>!getProduct(i.product).width)?'점선은 크기 미입력 제품입니다.':''}</small></figcaption>
  </figure>`
}
function kitTable(list){
  return `<section><table><tr><th>키트 번호</th><th>키트명</th><th>고객사</th><th>가로 × 세로</th><th>크기</th></tr>
    ${list.map(k=>`<tr><td><a href="#kits/${k.id}">${kitNo(k)}</a></td>
      <td><a href="#kits/${k.id}">${kitName(k)}</a></td><td>${ownerLink(k)}</td><td>${k.cols} × ${k.rows}개</td><td>${sizeText(k)}</td></tr>`).join('')}</table></section>`
}
// 새 키트를 만들었으면 참을 돌려준다. 열지 못했어도 하나 더 만들지 않게 부른 쪽이 단추를 잠가 둔다.
async function saveDimensions(form,url,extra,read){
  const fields=Object.fromEntries(new FormData(form))
  const width=Number(fields.width),height=Number(fields.height)
  if(!(width>0&&height>0))return alert('가로와 세로 크기를 0보다 크게 입력해 주세요.')
  const redraw=redrawHere()
  let made=false
  try{
    const res=await fetch(url,{method:'POST',body:JSON.stringify({...extra,width,height,...read})})
    if(!res.ok){
      alert(await reason(res,'입력한 크기와 수량을 확인해 주세요.'))
      // 먼저 바뀐 것이 있으면 자료만 새로 읽고 적은 값은 그대로 둔다.
      if(res.status===409)await reread().catch(()=>{})
      return false
    }
    if(read)read.seen={...read.seen,...extra,width,height}
    made=!extra.id
    await openSaved(res,redraw,made)
  }catch(error){alert(error.saved||'저장 결과를 확인하려면 새로고침해 주세요.')}
  return made
}
function renderKits(id,mode){
  if(!id){
    app.innerHTML=`<h1>키트 목록 <span>${data.length}</span></h1>
      <footer>제품 상세에서 키트 만들기를 시작하세요.<a href="#products">제품 선택 →</a></footer><div id="list"></div>`
    searchList(app.querySelector('#list'),{page:'kits',name:'키트',hint:'키트 번호, 키트명, 고객사, 구성 제품명',list:data,
      texts:k=>[kitNo(k),kitTitle(k),ownerName(k),...k.items.map(i=>getProduct(i.product).name)],
      draw:kitTable,none:'<section class="empty">등록된 키트가 없습니다.</section>'})
    return
  }
  const k=data.find(k=>k.id===Number(id))
  const first=getProduct(id==='new'?mode:k?.items[0].product)
  if(!first){location.hash='kits';return}
  if(!k&&!can('products')){location.hash='kits';return}
  if(k&&(mode!=='edit'||!can('products'))){
    const related=getRows().filter(r=>r.qid&&getEstimates().some(e=>e.quote_id===r.qid&&e.lines.some(i=>i.kit_id===k.id)))
    app.innerHTML=`<h1>키트 상세</h1><section class="detail">
      ${backLink('kits')}<h2>${kitNo(k)}　${kitName(k)}</h2>
      <footer><b>고객사　${ownerLink(k)}</b><b>가로 ${k.cols}개 × 세로 ${k.rows}개</b>크기　${sizeText(k)}${can('products')?`<a href="#kits/${k.id}/edit">수정</a>`:''}</footer>
      ${kitDiagram(k)}
      <table><tr><th>구성 제품</th><th>제품 크기</th><th>수량</th></tr>
      ${k.items.map(i=>`<tr><td><a href="#products/${i.product}">${productLabel(getProduct(i.product))}</a></td>
        <td>${sizeText(getProduct(i.product))}</td><td>${i.quantity}개</td></tr>`).join('')}</table></section>
    <h3>견적서로 연결된 견적요청 <span>${related.length}</span></h3>
    <section>${related.length?quoteTable(related):'<div class="empty">연결된 견적요청이 없습니다.</div>'}</section>`
    return
  }
  const extra=k?k.items.slice(1).map(i=>({...i})):[]
  app.innerHTML=`<h1>키트 ${k?'수정':'만들기'}</h1><section class="detail">
    <a href="${k?'#kits/'+k.id:'#products/'+first.id}">← 돌아가기</a>
    <h2>${productLabel(first)}</h2>
    <form class="measure" id="kitForm">
      <div class="fields">
        <label>가로 개수<input type="number" name="cols" min="1" required value="${k?.cols??1}"></label>
        <label>세로 개수<input type="number" name="rows" min="1" required value="${k?.rows??1}"></label>
        ${sizeFields(k||{})}
      </div>
      <small>키트 크기를 직접 입력하세요. 적은 순서대로 저장합니다.</small>
      <div id="composition"></div>
      <div class="fields"><select aria-label="추가 제품"></select><button type="button">제품 추가</button></div>
      <footer><input aria-label="키트명" name="name" maxlength="100" placeholder="키트명 (선택)"><button type="submit">키트 저장</button></footer>
    </form></section>`
  const form=document.querySelector('#kitForm')
  const input=n=>form.elements.namedItem(n)
  input('name').value=k?.name||''
  const select=form.querySelector('select')
  const add=form.querySelector('button[type=button]')
  const area=form.querySelector('#composition')
  const counts=()=>({cols:Number(input('cols').value),rows:Number(input('rows').value)})
  // 저장하는 중이거나 만든 뒤다. 그동안 값을 고쳐도 단추를 다시 켜지 않는다.
  let locked=false
  function remaining(){
    const {cols,rows}=counts()
    const left=cols*rows-extra.reduce((s,i)=>s+i.quantity,0)
    area.querySelector('b').textContent=cols*rows<1?'최소 1개가 필요합니다.':left>0?first.code+' × '+left+'개':'가로·세로 개수를 늘리거나 추가 제품 수량을 줄여 주세요.'
    form.querySelector('[type=submit]').disabled=locked||left<1||cols*rows<1
    return left
  }
  function paint(){
    const choices=products.all().filter(p=>p.customer_id===first.customer_id&&p.id!==first.id&&!extra.some(i=>i.product===p.id))
    select.innerHTML='<option value="">다른 제품 선택 (혼합 키트)</option>'+choices.map(p=>`<option value="${p.id}">${productLabel(p)}</option>`).join('')
    add.disabled=!choices.length
    add.parentElement.hidden=!choices.length
    area.innerHTML='<b></b>'+extra.map((i,n)=>`<div class="fields">${productLabel(getProduct(i.product))}
      <input aria-label="추가 제품 ${n+1} 수량" type="number" min="1" required value="${i.quantity}" data-index="${n}">
      <button type="button" data-index="${n}">제외</button></div>`).join('')
    remaining()
  }
  add.onclick=()=>{
    if(!select.value)return select.focus()
    extra.push({product:Number(select.value),quantity:1})
    paint()
  }
  area.onclick=e=>{if(e.target.tagName==='BUTTON'){extra.splice(Number(e.target.dataset.index),1);paint()}}
  form.oninput=e=>{
    if(e.target.dataset.index!==undefined)extra[Number(e.target.dataset.index)].quantity=Number(e.target.value)
    remaining()
  }
  // 화면이 읽은 값을 함께 보내 그사이 다른 사람이 바꾼 키트를 덮어쓰지 않는다.
  const read=k&&{seen:k}
  form.onsubmit=async e=>{
    e.preventDefault()
    if(locked)return
    // 저장하면 이 값이 다음에 견줄 기준이 된다. 그사이 수량을 더 고쳐도 바뀌지 않게 복사한다.
    const items=[{product:first.id,quantity:remaining()},...extra.map(i=>({...i}))]
    locked=true
    const sending=saveDimensions(form,'./kits',{id:k?.id,name:input('name').value,...counts(),items},read)
    remaining()
    locked=await sending
    remaining()
  }
  paint()
}

function comboCells(items){
  const combined=items.some(i=>i.combo_id)
  // 조합한 줄은 서버가 붙여서 보내므로 첫 줄에서 조합 줄 수만큼 칸을 합친다.
  const comboCell=(i,content)=>{
    const rows=items.filter(other=>other.combo_id===i.combo_id)
    return rows[0]===i?`<td class="comboCell" rowspan="${rows.length}">${content(rows)}</td>`:''
  }
  const pickCell=i=>i.combo_id?comboCell(i,rows=>`<em>${rows.length}종조합</em>
      <button type="button" class="release" data-release="${i.combo_id}">조합 해제</button>`):
    `<td class="pick"><input type="checkbox" data-pick value="${i.id}" data-draft="pick/${i.id}/" aria-label="${safe(i.name)} 조합 선택"></td>`
  const kitCell=i=>{
    if(!combined)return ''
    if(!i.combo_id)return `<td>${kitSizeText(i)}</td>`
    const combo=combos.find(c=>c.id===i.combo_id)
    // 숫자 칸은 적는 중인 소수점과 커서 자리를 읽을 수 없다. 표를 다시 그려도 이어 적을 수 있게 글자 칸에 숫자만 받는다.
    const field=(name,label)=>`<input name="${name}" type="text" inputmode="decimal" autocomplete="off" maxlength="20"
      pattern="\\s*([0-9]+[.]?[0-9]*|[.][0-9]+)?\\s*" title="숫자만 적어 주세요. 예: 120.5" placeholder="${label}" aria-label="조합 KIT ${label} (mm)"
      data-draft="combo/${combo.id}/${name}" value="${combo[name]??''}">`
    return comboCell(i,()=>`<form data-combo="${combo.id}">${field('kit_width','가로')}×${field('kit_height','세로')}<button>저장</button></form>`)
  }
  return {combined,pickCell,kitCell}
}
function bindCombos(panel,request,saveCombo){
  const picked=()=>[...panel.querySelectorAll('[data-pick]:checked')].map(box=>Number(box.value))
  const combine=panel.querySelector('.combine')
  panel.onchange=()=>{combine.disabled=!can('quotes')||!['접수','분석 중'].includes(request.status)||picked().length<2}
  combine.onclick=()=>saveCombo({action:'create',items:picked()},'제품을 조합했습니다. KIT 사이즈를 확인해 주세요.')
  // 표 안의 폼은 조합의 KIT 사이즈뿐이다.
  panel.onsubmit=e=>{
    e.preventDefault()
    const data=Object.fromEntries(new FormData(e.target))
    for(const key of ['kit_width','kit_height'])data[key]=data[key].trim()?Number(data[key]):null
    saveCombo({action:'size',combo:Number(e.target.dataset.combo),...data},'조합의 KIT 사이즈를 저장했습니다.')
  }
}
return {comboCells,bindCombos,replace:(items,combinations)=>{data=items;combos=combinations},combos:()=>combos,all:()=>data,get:id=>data.find(k=>k.id===Number(id)),
  table:kitTable,no:kitNo,title:kitTitle,name:kitName,summary:kitSummary,diagram:kitDiagram,render:renderKits,
  arrayText,sizeText:kitSizeText}
}
