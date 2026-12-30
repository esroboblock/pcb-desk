// 견적서 표의 값, 병합, 조합 규칙과 입력 표다. 계산 규칙은 서버의 sheet.py와 같아야 한다.
// 줄마다 적은 값(cells), 위 칸과 이어진 칸(merged), 자동 계산 대신 직접 적은 칸(manual)을 둔다.
import {safe} from '../common/page.js'

const sheetColumns={model:'모델명',type:'구분',material:'재질',layers:'층수',thickness:'두께',cu_inner:'내층',cu_outer:'외층',
  psr:'PSR',silk:'SILK',finish:'표면',array:'ARRAY',pcs_size:'PCS SIZE',kit_size:'KIT SIZE',pcs:'PCS',kit:'KIT',
  price:'단가',amount:'공급가액',note:'특이사항'}
const sheetKeys=Object.keys(sheetColumns)
const comboKeys=['array','kit_size','kit']
const specKeys=['material','layers','thickness','cu_inner','cu_outer','psr','silk','finish','array','pcs_size','kit_size']
const numberKeys=['pcs','kit','price','amount']
const feeKeys=['model','amount']
const sheetLimit={rows:300,text:300}
const leastRows=10
const comboNote='조합한 줄은 KIT 사이즈와 수량을 함께 씁니다. 따로 적으려면 조합을 풀어 주세요.'
const feeNote='별도 비용 행에는 비용명과 공급가액만 적습니다.'

// 숫자로 적은 칸의 값이다. 빈칸이나 숫자가 아닌 글은 null이다.
function toNumber(text='',key){
  if(key==='pcs'||key==='kit'){
    const found=text.trim().match(/^([0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)\s*(?:개|EA|PCS)?$/i)
    const n=found&&BigInt(found[1].replaceAll(',',''))
    return n>0n&&n<=Number.MAX_SAFE_INTEGER?n:null
  }
  text=text.replace(/[\s,₩원]/g,'')
  return /^[0-9]{1,30}$/.test(text)?BigInt(text):null
}
function pcsPerKit(array=''){
  if(array.trim()==='무')return 1n
  const size=array.trim().match(/^([0-9]+)(?:\.0+)?\s*[*×xX]\s*([0-9]+)(?:\.0+)?$/)
  const n=size&&BigInt(size[1])*BigInt(size[2])
  return n>0n&&n<=Number.MAX_SAFE_INTEGER?n:null
}
const cellOf=(row,key)=>row.cells[key]||''
const isMerged=(row,key)=>!!row?.merged?.includes(key)
const isManual=(row,key)=>!!row.manual?.includes(key)
const isAuto=(row,key)=>key==='kit'||key==='amount'||key==='array'&&!!row.combo
const typed=(row,key)=>isAuto(row,key)&&!isManual(row,key)?'':cellOf(row,key)
const arrayOf=row=>row.combo?row.own:cellOf(row,'array')
const isBlank=(row,below)=>!sheetKeys.some(key=>typed(row,key))&&!row.merged?.length&&!below?.merged?.length&&!row.memo&&!row.combo

// 위아래로 병합한 칸마다 [첫 줄, 끝 다음 줄]이다. 병합하지 않은 칸은 한 줄짜리다.
function blocksOf(rows,key){
  const found=[]
  rows.forEach((row,r)=>{
    if(r&&isMerged(row,key))found.at(-1)[1]=r+1
    else found.push([r,r+1])
  })
  return found
}
// 병합으로 덮인 줄에도 맨 위 칸의 글을 채운다.
const textsOf=(rows,key)=>blocksOf(rows,key).flatMap(([start,end])=>Array(end-start).fill(cellOf(rows[start],key)))
function combosOf(rows){
  const found=[]
  rows.forEach((row,r)=>{
    if(!row.combo)return
    if(rows[r-1]?.combo===row.combo)found.at(-1)[1]=r+1
    else found.push([r,r+1])
  })
  return found
}
function kitsNeeded(row){
  const pcs=toNumber(cellOf(row,'pcs'),'pcs'),per=pcsPerKit(arrayOf(row))
  return pcs===null||!per?null:(pcs+per-1n)/per
}
// 병합으로 덮인 줄에도 맨 위 칸의 숫자를 채워 줄마다 돌려준다.
const spreadOf=(rows,key)=>blocksOf(rows,key).flatMap(([start,end])=>Array(end-start).fill(toNumber(cellOf(rows[start],key),key)))
// 개별 단가는 이 줄에 직접 적은 PCS가 없으면 KIT를 쓴다. 공통 단가는 같은 KIT 수에 한 번만 곱한다.
function priceQuantity(rows,start,end,kits){
  if(end-start>1)return new Set(kits.slice(start,end)).size===1?kits[start]:null
  const pcs=cellOf(rows[start],'pcs')
  return pcs?toNumber(pcs,'pcs'):kits[start]
}
function fill(row,key,value){
  if(value===null)delete row.cells[key]
  else row.cells[key]=String(value)
}
// 직접 적지 않은 ARRAY(조합), KIT, 공급가액을 채운다.
function calculateSheet(rows){
  for(const [start,end] of combosOf(rows))if(!isManual(rows[start],'array'))fill(rows[start],'array',`${end-start}종조합`)
  for(const [start,end] of blocksOf(rows,'kit')){
    if(isManual(rows[start],'kit'))continue
    const needs=rows.slice(start,end).map(kitsNeeded)
    fill(rows[start],'kit',needs.includes(null)?null:needs.reduce((a,b)=>a>b?a:b))
  }
  const kits=spreadOf(rows,'kit'),sums=new Map()
  for(const [start,end] of blocksOf(rows,'price')){
    const price=toNumber(cellOf(rows[start],'price')),quantity=priceQuantity(rows,start,end,kits)
    sums.set(start,price===null||quantity===null?null:price*quantity)
  }
  for(const [start,end] of blocksOf(rows,'amount')){
    if(isManual(rows[start],'amount'))continue
    const parts=[...sums].filter(([r])=>r>=start&&r<end).map(([,sum])=>sum)
    fill(rows[start],'amount',parts.includes(null)?null:parts.reduce((a,b)=>a+b,0n))
  }
}
// 합계와 공급가액이 없는 줄 수, 빈 줄을 뺀 줄 수다.
function sheetSums(rows){
  const amounts=spreadOf(rows,'amount'),used=rows.map((row,r)=>!isBlank(row,rows[r+1]))
  return {
    total:blocksOf(rows,'amount').reduce((sum,[start])=>sum+(amounts[start]??0n),0n),
    missing:rows.filter((row,r)=>used[r]&&amounts[r]===null).length,
    count:used.filter(Boolean).length,
  }
}
// 수주할 수 없는 이유를 '2번 줄 단가'처럼 돌려준다.
function missingOf(rows){
  const kits=spreadOf(rows,'kit'),prices=spreadOf(rows,'price'),amounts=spreadOf(rows,'amount')
  const quantities=blocksOf(rows,'price').flatMap(([start,end])=>Array(end-start).fill(priceQuantity(rows,start,end,kits)))
  return rows.flatMap((row,r)=>{
    if(isBlank(row,rows[r+1]))return []
    const name=!row.fee&&!quantities[r]?'수량':!row.fee&&prices[r]===null?'단가':amounts[r]===null?'공급가액':''
    return name?[`${r+1}번 줄 ${name}`]:[]
  })
}
function setMerged(row,key,on){
  row.merged=sheetKeys.filter(k=>k===key?on:isMerged(row,k))
}
function setCell(row,key,value){
  value=value.replace(/\r\n?/g,'\n').trim()
  if(numberKeys.includes(key))value=String(toNumber(value,key)??value)
  // 모델명을 바꾸면 그 제품과 수주 모델이 아닐 수 있으므로 연결을 끊는다.
  if(key==='model'&&value!==cellOf(row,'model')){
    delete row.product
    delete row.quote_item
    delete row.spec
    delete row.order_model
  }
  if(key==='type')delete row.revised
  if(key==='array'&&row.combo&&/^\d+종조합$/.test(value))value=''
  if(value)row.cells[key]=value
  else delete row.cells[key]
  row.manual=(row.manual||[]).filter(k=>k!==key)
  if(value&&isAuto(row,key))row.manual.push(key)
}
/* 제품과 연결된 반복 줄의 모델명이나 사양이 달라졌으면 구분을 수정으로 바꾼다. 빈칸을 채워도 달라진 것이다.
   여러 줄이 함께 쓰는 구분 칸은 다른 제품까지 바뀌므로 그대로 두고, 조합이 함께 쓰는 ARRAY와 KIT SIZE는 보지 않는다. */
function reviseTypes(rows,old){
  // 2와 2.0, 100*80과 100 x 80처럼 적은 모양만 다르면 같은 값이다.
  // 긴 소수도 반올림하지 않고 비교한다. 숫자가 아닌 칸은 원문 그대로 비교한다.
  const number=text=>{
    if(!/^\d+(\.\d+)?$/.test(text))return text
    const [whole,fraction='']=text.split('.')
    const decimals=fraction.replace(/0+$/,'')
    return whole.replace(/^0+(?=\d)/,'')+(decimals?'.'+decimals:'')
  }
  const plain=(key,text)=>{
    if(!['array','pcs_size','kit_size'].includes(key))return number(text)
    const size=text.match(/^\s*(\d+(?:\.\d+)?)\s*[*×xX]\s*(\d+(?:\.\d+)?)\s*$/)
    return size?number(size[1])+'*'+number(size[2]):text
  }
  for(const key of ['model',...specKeys]){
    const before=textsOf(old,key),now=textsOf(rows,key)
    before.forEach((text,r)=>{
      const row=rows[r]
      // 모델명을 바꾸면 연결이 끊기므로 바꾸기 전의 연결을 본다.
      if((key==='model'?text===now[r]:plain(key,text)===plain(key,now[r]))||!old[r].product||cellOf(row,'type')!=='반복'||isMerged(rows[r+1],'type'))return
      if(comboKeys.includes(key)&&(row.combo||old[r].combo))return
      setCell(row,'type','수정')
      row.revised=true
    })
  }
}
// 한 칸의 줄들을 병합 하나로 만들고 버린 값의 수를 돌려준다. 맨 위에 적힌 값 하나만 남긴다.
function mergeColumn(rows,key,start,end){
  const values=rows.slice(start,end).map(row=>typed(row,key)).filter(Boolean)
  for(let r=start;r<end;r++){
    delete rows[r].cells[key]
    rows[r].manual=(rows[r].manual||[]).filter(k=>k!==key)
    if(r>start)setMerged(rows[r],key,true)
  }
  if(values.length)setCell(rows[start],key,values[0])
  return values.filter(value=>value!==values[0]).length
}
// r번 줄부터 새 칸이 되도록 위의 병합과 끊는다. keep이 참인 칸은 병합의 값을 받는다.
function cutAbove(rows,r,keys,keep=()=>true){
  if(!rows[r])return
  for(const key of keys.filter(key=>isMerged(rows[r],key))){
    let top=r
    while(isMerged(rows[top],key))top--
    setMerged(rows[r],key,false)
    if(keep(key,top))setCell(rows[r],key,typed(rows[top],key))
  }
}
function releaseCombo(rows,start,end){
  for(let r=start;r<end;r++){
    const row=rows[r],own=row.own||''
    if(r>start)row.merged=[]
    delete row.combo
    delete row.combo_id
    delete row.own
    setCell(row,'array',own)
  }
  if(end-start>1&&rows[end])rows[end].merged=[]
}
function combineRows(rows,start,end){
  const tag=Math.max(0,...rows.map(row=>row.combo||0))+1
  const group=rows.slice(start,end)
  const arrays=textsOf(rows,'array')
  const own=group.map((row,i)=>row.combo?row.own||'':arrays[start+i])
  // 다른 조합에 걸치면 고른 줄만 옮겨 온다. 아래에 남은 줄은 새 조합이 된다.
  const rest=rows[end-1].combo
  for(let r=end;rest&&rows[r]?.combo===rest;r++)rows[r].combo=tag+1
  cutAbove(rows,end,comboKeys)
  cutAbove(rows,start,comboKeys)
  let lost=0
  group.forEach((row,i)=>{
    // KIT로 세던 단품도 조합 안에서는 PCS로 센다.
    if(!row.combo&&own[i]==='무'&&!cellOf(row,'pcs')&&typed(row,'kit')){
      setCell(row,'pcs',cellOf(row,'kit'))
      setCell(row,'kit','')
      if(!cellOf(row,'pcs_size')){
        setCell(row,'pcs_size',cellOf(row,'kit_size'))
        setCell(row,'kit_size','')
      }
    }
    delete row.combo_id
    row.combo=tag
    row.own=own[i]
    setCell(row,'array','')
  })
  for(const key of comboKeys)lost+=mergeColumn(rows,key,start,end)
  return lost
}
// 줄을 지우거나 붙여넣은 뒤 조합과 단가 병합을 맞추고 다시 계산한다.
function settleSheet(rows){
  if(rows[0])rows[0].merged=[]
  for(const [start,end] of combosOf(rows))if(end-start===1)releaseCombo(rows,start,end)
  let lost=0
  for(const [start,end] of blocksOf(rows,'price')){
    if(rows.slice(start+1,end).every(row=>isMerged(row,'amount')))continue
    let from=start
    while(isMerged(rows[from],'amount'))from--
    lost+=mergeColumn(rows,'amount',from,end)
  }
  calculateSheet(rows)
  return lost
}

function cellText(row,key){
  if(row.fee&&key==='type')return '비용'
  const value=cellOf(row,key)
  return (numberKeys.includes(key)?toNumber(value,key)?.toLocaleString('ko-KR'):null)??value
}
// 두 값을 붙여 적는 칸. 인쇄할 때 좁으면 낱말 가운데가 아니라 / 와 + 뒤에서 줄을 바꾼다.
const pairKeys=['psr','silk','finish']
function cellHtml(row,key,printed=false){
  const per=key==='model'&&row.combo&&pcsPerKit(row.own)
  const text=safe(cellText(row,key))
  // 크기가 길면 숫자 중간이 아니라 * 뒤에서 줄을 바꾼다.
  return (key==='pcs_size'||key==='kit_size'?text.replaceAll('*','*<wbr>'):printed&&pairKeys.includes(key)?text.replace(/[/+]/g,'$&<wbr>'):text)+(per?`<small>(KIT당 ${per.toLocaleString('ko-KR')} PCS)</small>`:'')
}
const cellClass=key=>key==='model'||key==='note'?'words':numberKeys.includes(key)?'count':''
// 조합은 한 번만 센다.
function sheetNumbers(rows){
  let no=0
  return rows.map((row,r)=>isBlank(row,rows[r+1])||row.combo&&row.combo===rows[r-1]?.combo?'':++no)
}
function sheetHeader(corner=''){
  const groups={cu_inner:'동박',pcs:'수량'},inner=['cu_inner','cu_outer','pcs','kit']
  const leaf=(key,attrs='')=>`<th data-from="${sheetKeys.indexOf(key)}" ${attrs}>${sheetColumns[key]}</th>`
  return `<thead><tr>${corner}<th rowspan="2">No</th>${sheetKeys.map((key,c)=>
    groups[key]?`<th colspan="2" data-from="${c}" data-to="${c+1}">${groups[key]}</th>`:inner.includes(key)?'':leaf(key,'rowspan="2"')).join('')}</tr>
    <tr>${inner.map(key=>leaf(key)).join('')}</tr></thead>`
}
// 견적서와 수주에 찍는 표다. 견적 메모와 꾸밈은 넣지 않는다.
// from부터 to 앞까지만 그린다. 앞쪽에서 이어진 병합 칸은 값을 다시 적지 않고 비워 둔다.
function sheetTable(rows,{least=0,from=0,to=rows.length,columns=''}={}){
  const spans=Object.fromEntries(sheetKeys.map(key=>[key,blocksOf(rows,key)]))
  const numbers=sheetNumbers(rows)
  return `<table class="sheetItems">${columns}${sheetHeader()}<tbody>${rows.slice(from,to).map((row,i)=>{
    const r=from+i
    return `<tr data-line="${r}"><td>${numbers[r]}</td>${sheetKeys.map(key=>{
      const [start,end]=spans[key].find(([start,end])=>start<=r&&r<end)
      if(r!==Math.max(start,from))return ''
      const height=Math.min(end,to)-r
      return `<td data-key="${key}" class="${cellClass(key)}" ${height>1?`rowspan="${height}"`:''}>${start===r?cellHtml(row,key,!!columns):''}</td>`
    }).join('')}</tr>`
  }).join('')}
    ${`<tr>${'<td></td>'.repeat(sheetKeys.length+1)}</tr>`.repeat(Math.max(0,least-(to-from)))}</tbody></table>`
}

// 공개 저장소이므로 공급자는 가상 값만 쓴다. 한 줄에 두 쌍까지 놓는다.
const supplier=[[['사업자번호','합성 자료']],[['상호','가상 PCB 공급소'],['대표','합성 자료']],[['주소','합성 자료']],
  [['업태','합성 자료'],['종목','합성 자료']],[['담당자','합성 자료'],['연락처','합성 자료']]]
function koreanAmount(value){
  const digits=['','일','이','삼','사','오','육','칠','팔','구'],places=['','십','백','천']
  const units=['','만','억','조','경','해','자','양','구']
  let text=''
  for(let unit=0;value;unit++,value/=10000n){
    let part=''
    String(value%10000n).split('').reverse().forEach((d,i)=>{if(d!=='0')part=digits[d]+places[i]+part})
    if(part)text=part+units[unit]+text
  }
  return text||'영'
}
// 견적서 모양이다. items에 품목 표를 넣고 값은 showHead와 showTotal로 채운다.
function sheetFrame(items,editable=false){
  const party=(title,rows)=>`<table>${rows.map((pairs,index)=>`<tr>${index?'':`<th class="party" rowspan="${rows.length}">${title}</th>`}
    ${pairs.map(([name,value])=>`<th>${name}</th><td ${pairs.length===1?'colspan="3"':''}>${value}</td>`).join('')}</tr>`).join('')}</table>`
  const field=(key,name)=>[[name,editable?`<input name="${key}" aria-label="${name}" maxlength="200">`:`<output data-head="${key}"></output>`]]
  return `<div class="sheet"><h3>見積書<small>(QUOTATION)</small></h3>
    <div class="sheetHead">
      <div><p>작성일자　<output data-head="date"></output></p>${party('수신',[field('company','업체명'),field('person','담당자'),field('contact','연락처')])}</div>
      <output class="sheetNotice" data-head="notice"></output>
      <div>${party('공급자',supplier)}</div>
    </div>
    <p>아래와 같이 견적합니다.</p>
    <table class="sheetTotal"><tr><th>공급가의 합계(부가세별도)</th><td></td><th>원정</th><td></td></tr></table>
    ${items}
    <table class="sheetTerms"><tr><th>결재조건</th><td>익월말 현금결재</td><th>유효기간</th><td><output data-head="valid"></output></td><td>귀사 지정장소</td></tr></table>
  </div>`
}
// 숫자만 적은 연락처는 끊어 적는다.
function phoneText(value){
  const parts=/^(02|0\d\d)(\d{3,4})(\d{4})$/.exec(value)||/^(1\d{3})(\d{4})$/.exec(value)
  return parts?parts.slice(1).join('-'):value
}
function showHead(frame,head){
  const values={...head,contact:phoneText(head.contact),valid:head.valid_off||!head.valid_days?'':`작성일로부터 ${head.valid_days}일`}
  frame.querySelectorAll('[data-head]').forEach(el=>el.textContent=values[el.dataset.head])
}
function showTotal(frame,{total,missing,count}){
  const [korean,sum]=frame.querySelectorAll('.sheetTotal td')
  const empty=missing===count
  korean.textContent=empty?'':koreanAmount(total)
  sum.textContent='₩'+(empty?'':total.toLocaleString('ko-KR'))
}

// 칸의 너비(%)는 맑은 고딕에서 화면에서 고를 수 있는 값과 1억 원대의 금액이 낱말 가운데에서 나뉘지 않게 정했다.
const printWidths=[2.8,10.6,3.3,5.3,3.2,3.7,3.2,3.9,5.9,4.4,5.2,5.6,6.4,6.4,4.9,4.9,5.8,7.1,7.4]
// 모델명과 특이사항이 넓던 전의 너비. 다른 너비로는 쪽이 더 많을 때만 쓴다.
const formerWidths=[3,12,3.5,4.5,3.5,3.5,3.5,3.5,4,4.5,5.5,5.5,7,7,4.5,4.5,5.5,7,7.5]
// 한 장에 들어가지 않는 견적서에서 값보다 넓은 칸의 남는 자리를 줄이 바뀐 칸에 나누어 준 너비들. 짧은 값의 칸부터 준 것과 모델명, 특이사항부터 준 것이다.
// 짧은 값의 칸에는 적게 모자란 칸부터 한 줄이 될 만큼 줄 수 있을 때만 주고, 모델명과 특이사항에는 남은 만큼 준다. 받지 못한 칸은 지금 나뉜 가장 긴 줄보다 좁히지 않아 줄 나눔이 그대로다.
function sharedWidths(table){
  const total=table.getBoundingClientRect().width,range=document.createRange(),wide=['model','note'].map(key=>sheetKeys.indexOf(key)+1)
  const {paddingLeft,paddingRight,borderLeftWidth,borderRightWidth}=getComputedStyle(table.rows[0].cells[0])
  const edge=[paddingLeft,paddingRight,borderLeftWidth,borderRightWidth].reduce((sum,side)=>sum+parseFloat(side),0)
  // 두 칸을 묶은 머리글은 뺀다.
  const cells=[...table.querySelectorAll('th:not([data-to]),td')]
  // 칸마다 가장 긴 줄의 너비(%). 번호 칸은 0이고, 브라우저가 칸의 너비를 화소에 맞추므로 1화소를 더 둔다.
  function longest(){
    const widths=printWidths.map(()=>0)
    for(const cell of cells){
      const {from,key}=cell.dataset,column=from?Number(from)+1:sheetKeys.indexOf(key)+1
      // 마지막 글자까지만 골라, 칸의 너비를 다 쓰는 안쪽 요소의 상자는 재지 않는다.
      let last=cell
      while(last.lastChild)last=last.lastChild
      range.setStart(cell,0)
      range.setEnd(last,last.length||0)
      widths[column]=Math.max(widths[column],(Math.ceil(range.getBoundingClientRect().width+edge)+1)*100/total)
    }
    return widths
  }
  const least=longest().map((width,c)=>Math.min(width,printWidths[c]))
  // 이 표는 재기만 하고 버린다. wbr은 pre에서도 줄을 바꾸므로 뺀다.
  cells.forEach(cell=>{cell.style.whiteSpace='pre'})
  table.querySelectorAll('wbr').forEach(mark=>mark.remove())
  const full=longest(),lack=c=>full[c]-least[c],broken=full.map((_,c)=>c).filter(c=>full[c]>printWidths[c])
  const short=broken.filter(c=>!wide.includes(c)).sort((a,b)=>lack(a)-lack(b)),long=wide.filter(c=>broken.includes(c))
  function share(order){
    const widths=[...least]
    let left=100-least.reduce((sum,width)=>sum+width,0)
    for(const c of order){
      if(lack(c)>left&&!wide.includes(c))continue
      const more=Math.min(left,lack(c))
      widths[c]+=more
      left-=more
    }
    // 쓰고 남은 자리는 좁힌 칸에 좁힌 만큼의 비율로 돌려준다.
    const taken=printWidths.map((width,c)=>Math.max(0,width-widths[c])),all=taken.reduce((sum,width)=>sum+width,0)
    return widths.map((width,c)=>width+(all&&taken[c]*left/all))
  }
  if(!broken.length)return []
  return short.length&&long.length?[share([...short,...long]),share([...long,...short])]:[share(broken)]
}
// 견적서를 A4 가로 쪽으로 나누어 host에 그리고 쪽 수를 돌려준다. 한 장에 들어가지 않으면 쪽이 가장 적은 너비를 쓴다.
function sheetPages(host,sheet){
  const {count,shared=[]}=drawPages(host,sheet,printWidths)
  let last=printWidths,best={widths:printWidths,count}
  // 줄이 낮아져 나뉘던 조합이 한 쪽에 들어가면 통째로 다음 쪽으로 넘어가 쪽이 늘 수도 있다. 쪽 수가 같으면 나누어 준 너비를 쓴다.
  for(const widths of [...shared,formerWidths]){
    if(best.count===1)break
    const {count}=drawPages(host,sheet,last=widths)
    if(count<best.count||count===best.count&&widths===shared[0])best={widths,count}
  }
  if(best.widths!==last)drawPages(host,sheet,best.widths)
  return best.count
}
// 모든 줄을 한 장에 놓고 높이를 잰 뒤 쪽마다 다시 그린다. shared는 한 장에 들어가지 않을 때 다시 나눌 수 있는 너비다.
function drawPages(host,{head,rows},widths){
  const columns=`<colgroup>${widths.map(width=>`<col style="width:${width}%">`).join('')}</colgroup>`
  const height=el=>el.getBoundingClientRect().height
  host.innerHTML='<div class="sheet paper"></div>'
  const {paddingTop,paddingBottom}=getComputedStyle(host.firstElementChild),padding=parseFloat(paddingTop)
  const room=height(host.firstElementChild)-padding-parseFloat(paddingBottom)
  host.innerHTML=sheetFrame(sheetTable(rows,{least:leastRows,columns}))
  const sheet=host.firstElementChild,table=sheet.querySelector('.sheetItems'),terms=sheet.querySelector('.sheetTerms')
  sheet.classList.add('paper')
  showHead(sheet,head)
  showTotal(sheet,sheetSums(rows))
  const top=sheet.getBoundingClientRect().top+padding
  const before=table.getBoundingClientRect().top-top,title=height(table.tHead)
  const after=terms.getBoundingClientRect().bottom-table.getBoundingClientRect().bottom
  const lines=[...table.tBodies[0].rows],heights=lines.map(height)
  const sum=(start,end)=>heights.slice(start,end).reduce((total,n)=>total+n,0)
  // 넘치면 빈 줄부터 덜어 내고, 한 장에 들어가면 남은 높이를 줄에 나누어 꽉 채운다.
  let count=lines.length
  while(count>rows.length&&before+title+sum(0,count)+after>room)lines[--count].remove()
  const spare=room-before-title-sum(0,count)-after
  if(spare>=0){
    if(count)lines.slice(0,count).forEach((line,r)=>line.style.height=heights[r]+Math.floor(spare/count*10)/10+'px')
    return {count:1}
  }
  const shared=widths===printWidths?sharedWidths(table):[]
  // 조합과 병합한 줄은 한 쪽에 둔다. 한 쪽보다 크면 줄마다 나눈다.
  let units=[]
  rows.forEach((row,r)=>{
    if(r&&(row.merged?.length||row.combo&&row.combo===rows[r-1].combo))units.at(-1)[1]=r+1
    else units.push([r,r+1])
  })
  units=units.flatMap(([start,end])=>sum(start,end)<=room-title?[[start,end]]:Array.from({length:end-start},(_,i)=>[start+i,start+i+1]))
  const pages=[[]]
  let used=before+title
  for(const unit of units){
    if(used+sum(...unit)>room&&(pages.at(-1).length||pages.length===1)){
      pages.push([])
      used=title
    }
    pages.at(-1).push(unit)
    used+=sum(...unit)
  }
  // 마지막 쪽에 조건 표가 들어가지 않으면 마지막 줄과 함께 다음 쪽으로 넘긴다.
  if(used+after>room){
    const last=pages.at(-1)
    pages.push(last.length>1&&title+sum(...last.at(-1))+after<=room?[last.pop()]:[])
  }
  table.remove()
  terms.remove()
  pages.forEach((page,n)=>{
    const paper=n?document.createElement('div'):sheet
    paper.className='sheet paper'
    if(n)host.append(paper)
    if(page.length)paper.insertAdjacentHTML('beforeend',sheetTable(rows,{from:page[0][0],to:page.at(-1)[1],columns}))
    if(n===pages.length-1)paper.append(terms)
    paper.insertAdjacentHTML('beforeend',`<p class="pageNo">${n+1} / ${pages.length}</p>`)
  })
  return {count:pages.length,shared}
}

// 엑셀은 탭으로 나눈 글과 HTML 표를 함께 복사한다. 병합은 HTML 표에만 있다.
function parseTable(html){
  const table=new DOMParser().parseFromString(html,'text/html').querySelector('table')
  if(!table)return null
  const cells=[],merges=[]
  Array.from(table.rows,(tr,r)=>{
    cells[r]??=[]
    let c=0
    for(const td of tr.cells){
      while(cells[r][c]!==undefined)c++
      const height=Math.min(td.rowSpan||1,table.rows.length-r)
      td.querySelectorAll('br').forEach(br=>br.replaceWith('\u0001'))
      const value=td.textContent.replace(/\s+/g,' ').split('\u0001').map(line=>line.trim()).join('\n').trim()
      for(let y=0;y<height;y++)for(let x=0;x<td.colSpan;x++)(cells[r+y]??=[])[c+x]=y||x?'':value
      if(height>1)merges.push({r,c,height})
      c+=td.colSpan
    }
  })
  const width=Math.max(...cells.map(line=>line.length))
  return {cells:cells.map(line=>Array.from({length:width},(_,c)=>line[c]??'')),merges}
}
// 줄바꿈이나 따옴표가 든 칸은 "…"로 싸여 있고 안의 따옴표는 두 번 적혀 있다.
function parseTabs(text){
  const cells=[[]]
  for(const [,quoted,plain,mark] of text.replace(/\r\n?/g,'\n').replace(/\n$/,'').matchAll(/(?:"((?:[^"]|"")*)"|([^\t\n]*))(\t|\n|$)/g)){
    cells.at(-1).push((quoted?.replaceAll('""','"')??plain).trim())
    if(mark==='\n')cells.push([])
    if(!mark)break
  }
  const width=Math.max(...cells.map(line=>line.length))
  return {cells:cells.map(line=>Array.from({length:width},(_,c)=>line[c]??'')),merges:[]}
}

const cellColors={red:['빨강','#c22a35'],orange:['주황','#c25a00'],green:['초록','#067556'],blue:['파랑','#1b4fc0'],gray:['회색','#697990']}
const cellSizes=['9','10','11','12','14','16','18']

const priceNote='단가는 같은 조합 전체에만 병합할 수 있습니다.'
const itemOf=row=>row.quote_item?'id'+row.quote_item:row.item_key?'key'+row.item_key:null
const fullCombo=(rows,start,end)=>!!rows[start].combo&&rows[start-1]?.combo!==rows[start].combo&&
  rows[end]?.combo!==rows[start].combo&&rows.slice(start,end).every(row=>row.combo===rows[start].combo)

// 같은 품목의 가격별로 달라진 사양은 한 번만 입력한다. 서로 다른 값을 동시에 붙여 넣으면 거절한다.
function shareSpecs(rows,before,newKey){
  const targets=new Map(),combos=new Map()
  for(const [start,end] of combosOf(rows)){
    const members=rows.slice(start,end).map(itemOf)
    if(members.every(Boolean))combos.set(rows[start].combo,members.join('/'))
  }
  for(const [r,row] of rows.entries()){
    const item=itemOf(before[r])||itemOf(row)
    if(!item||row.legacy_price)continue
    const key=combos.get(row.combo)
    for(const field of ['model','type',...specKeys]){
      if(isMerged(row,field))continue
      const group=key&&comboKeys.includes(field)?'combo'+key:item
      const id=group+':'+field
      if(!targets.has(id))targets.set(id,{field,members:[],values:new Set()})
      const {members,values}=targets.get(id)
      members.push(row)
      if(cellOf(row,field)!==cellOf(before[r],field))values.add(cellOf(row,field))
    }
  }
  for(const {field,members,values} of targets.values()){
    if(values.size>1)return false
    if(!values.size)continue
    const [value]=values
    const local=field==='model'&&members.length>1?newKey():null
    for(const row of members){
      if(cellOf(row,field)!==value)setCell(row,field,value)
      if(local)row.item_key=local
    }
  }
  return true
}

// 단가 병합을 바꾸면 한 ID를 두 가격에 보내거나 다른 가격 대상으로 옮기지 않는다.
function keepPriceIds(rows){
  const seen=new Set()
  for(const [start,end] of blocksOf(rows,'price')){
    const group=rows.slice(start,end),id=rows[start].price_id
    if(seen.has(id)||group.some(row=>row.price_id!==id)){
      for(const row of group)delete row.price_id
    }else if(id)seen.add(id)
  }
}

// 엑셀처럼 쓰는 입력 표다. 바뀔 때마다 onchange를 부른다.
function sheetGrid(host,tools,source,onchange,memoDialog){
  const last=sheetKeys.length-1
  const blank=()=>({cells:{},merged:[],manual:[]})
  const pad=()=>{while(rows.length<leastRows)rows.push(blank())}
  let rows=source.map(row=>({...structuredClone(row),merged:row.merged||[],manual:row.manual||[]}))
  let at={r:0,c:0},to={r:0,c:0},editing=null,dragging=null,copied=null
  let past=[],future=[],nextItem=1
  let prices=new Set(source.map(row=>row.price_id).filter(Boolean))
  pad()
  calculateSheet(rows)

  tools.innerHTML=`<div role="group"><button type="button" data-act="undo" title="Ctrl+Z">되돌리기</button><button type="button" data-act="redo" title="Ctrl+Y">다시 하기</button></div>
    <div role="group"><button type="button" data-act="addPrice">수량별 가격 추가</button><button type="button" data-act="more">줄 5개 더하기</button><button type="button" data-act="remove">고른 줄 지우기</button><button type="button" data-act="fee">별도 비용 행 추가</button></div>
    <div role="group"><button type="button" data-act="down" title="Ctrl+D">아래로 채우기</button><button type="button" data-act="memo">견적 메모</button></div>
    <div role="group"><select data-format="size" aria-label="글자 크기"><option value="">크기</option>${cellSizes.map(size=>`<option>${size}</option>`).join('')}</select>
      <select data-format="color" aria-label="글자 색"><option value="">글자 색</option>${Object.entries(cellColors).map(([key,[name]])=>`<option value="${key}">${name}</option>`).join('')}</select>
      <button type="button" data-align="left">왼쪽</button><button type="button" data-align="center">가운데</button><button type="button" data-align="right">오른쪽</button></div>
    <div role="group"><button type="button" data-act="merge">셀 병합</button><button type="button" data-act="unmerge">병합 해제</button></div>
    <div role="group"><button type="button" data-act="combine">조합</button><button type="button" data-act="release">조합 풀기</button></div>
    <small class="gridStatus" role="status"></small>`
  host.innerHTML=`<div class="gridArea"><table class="sheetItems grid">${sheetHeader('<th rowspan="2" class="gutter" data-all title="표 전체 고르기"></th>')}<tbody></tbody></table>
    <div class="gridRange"></div><textarea maxlength="${sheetLimit.text}" rows="1" spellcheck="false" autocomplete="off"></textarea></div>`
  const area=host.querySelector('.gridArea'),body=host.querySelector('tbody'),box=host.querySelector('.gridRange'),input=host.querySelector('textarea')
  const status=tools.querySelector('.gridStatus')
  const act=name=>tools.querySelector(`[data-act="${name}"]`)

  function say(text,bad=false){
    status.textContent=text
    status.classList.toggle('bad',bad)
    return false
  }
  const top=(r,c)=>{while(r>0&&isMerged(rows[r],sheetKeys[c]))r--;return r}
  const bottom=(r,c)=>{while(isMerged(rows[r+1],sheetKeys[c]))r++;return r}
  const cellAt=(r,c)=>body.querySelector(`[data-r="${top(r,c)}"][data-c="${c}"]`)
  const picked=()=>({r1:Math.min(at.r,to.r),r2:Math.max(at.r,to.r),c1:Math.min(at.c,to.c),c2:Math.max(at.c,to.c)})
  const writable=(row,key)=>!row?.fee||feeKeys.includes(key)
  // 고른 칸 가운데 병합으로 덮이지 않은 칸마다 부른다.
  function eachCell(visit){
    const {r1,r2,c1,c2}=picked()
    for(let r=r1;r<=r2;r++)for(let c=c1;c<=c2;c++)if(top(r,c)===r)visit(rows[r],sheetKeys[c],r,c)
  }

  function draw(){
    const numbers=sheetNumbers(rows),spans=sheetKeys.map(key=>new Map(blocksOf(rows,key)))
    body.innerHTML=rows.map((row,r)=>`<tr data-line="${r}"><th class="gutter ${row.memo?'memo':''}" data-row="${r}">${r+1}</th><td class="no" data-row="${r}">${numbers[r]}</td>
      ${sheetKeys.map((key,c)=>{
        const end=spans[c].get(r)
        if(!end)return ''
        const {size,color,align}=row.format?.[key]||{},value=cellOf(row,key)
        const wrong=numberKeys.includes(key)&&value&&toNumber(value,key)===null
        const style=(size?`font-size:${size}px;`:'')+(color?`color:${cellColors[color][1]};`:'')+(align?`text-align:${align}`:'')
        return `<td data-key="${key}" data-r="${r}" data-c="${c}" class="${cellClass(key)} ${wrong?'wrong':''} ${isManual(row,key)?'manual':''} ${writable(row,key)?'':'locked'}"
          ${end-r>1?`rowspan="${end-r}"`:''} ${style?`style="${style}"`:''}>${cellHtml(row,key)}</td>`
      }).join('')}</tr>`).join('')
    body.querySelectorAll('.gutter.memo').forEach(el=>el.title='견적 메모: '+rows[el.dataset.row].memo)
    body.querySelectorAll('.manual').forEach(el=>el.title='직접 적은 값입니다. 지우면 자동 계산으로 돌아갑니다.')
    at={r:Math.min(at.r,rows.length-1),c:at.c}
    to={r:Math.min(to.r,rows.length-1),c:to.c}
    act('undo').disabled=!past.length
    act('redo').disabled=!future.length
    paint()
  }
  function paint(){
    const {r1,r2,c1,c2}=picked(),base=area.getBoundingClientRect()
    const line=r=>body.rows[r].cells[0].getBoundingClientRect()
    const column=c=>host.querySelector(`thead [data-from="${c}"]:not([data-to])`).getBoundingClientRect()
    const place=(el,left,upper,right,lower)=>Object.assign(el.style,{left:left-base.left+'px',top:upper-base.top+'px',width:right-left+'px',height:lower-upper+'px'})
    place(box,column(c1).left,line(r1).top,column(c2).right,line(r2).bottom)
    host.querySelectorAll('.lit').forEach(el=>el.classList.remove('lit'))
    for(let r=r1;r<=r2;r++)body.rows[r].cells[0].classList.add('lit')
    host.querySelectorAll('thead [data-from]').forEach(el=>el.classList.toggle('lit',Number(el.dataset.from)<=c2&&Number(el.dataset.to??el.dataset.from)>=c1))
    const cell=cellAt(at.r,at.c),spot=cell.getBoundingClientRect(),key=sheetKeys[at.c],format=rows[at.r].format?.[key]||{}
    place(input,spot.left,spot.top,spot.right,spot.bottom)
    input.style.fontSize=getComputedStyle(cell).fontSize
    input.style.textAlign=getComputedStyle(cell).textAlign
    input.classList.toggle('on',!!editing)
    input.setAttribute('aria-label',`${at.r+1}번 줄 ${sheetColumns[key]}`)
    if(editing)input.style.height=Math.max(input.scrollHeight+2,spot.height)+'px'
    tools.querySelectorAll('[data-format]').forEach(el=>el.value=format[el.dataset.format]||'')
    tools.querySelectorAll('[data-align]').forEach(el=>el.setAttribute('aria-pressed',String(format.align===el.dataset.align)))
  }
  const focus=()=>input.focus({preventScroll:true})
  // 병합한 칸은 통째로 고른다.
  function go(r,c,extend=false){
    r=Math.max(0,Math.min(r,rows.length-1))
    c=Math.max(0,Math.min(c,last))
    if(extend)to={r,c}
    else{at={r:top(r,c),c};to={r:bottom(r,c),c}}
    paint()
    cellAt(r,c).scrollIntoView({block:'nearest',inline:'nearest'})
    const {r1,r2,c1,c2}=picked()
    const row=rows[at.r],item=itemOf(row)
    if(extend&&(r1!==r2||c1!==c2))say(`${r2-r1+1}줄 × ${c2-c1+1}칸 고름`)
    else if(row.legacy_price)say('이전 견적의 단가 병합입니다. 기존 값과 위치를 유지합니다.')
    else if(item&&['model','type',...specKeys].includes(sheetKeys[at.c])){
      const shared=rows.flatMap((line,r)=>itemOf(line)===item?r+1:[])
      say(shared.length>1?`사양을 고치면 ${shared.join(', ')}번 줄에 함께 적용됩니다.`:'')
    }else say('')
  }
  // 줄을 바꾸는 일은 모두 여기를 거쳐 한 번에 되돌릴 수 있다. false를 돌려주면 없던 일로 한다.
  // 칸에 값을 넣는 일이면 넣은 칸 이름을 written으로 준다. 구분을 함께 넣었으면 그 값을 둔다.
  function change(action,written=['type'],insert=false){
    const before=JSON.stringify(rows)
    if(action()===false){
      rows=JSON.parse(before)
      return false
    }
    const original=JSON.parse(before)
    if(original.some((row,r)=>row.legacy_price&&JSON.stringify(rows[r])!==JSON.stringify(row))){
      rows=original
      return say('이전 견적의 병합 가격은 원래 줄과 값을 유지해야 합니다.',true)
    }
    const invalid=blocksOf(rows,'price').some(([a,b])=>b-a>1&&!fullCombo(rows,a,b)&&!rows[a].legacy_price)
    if(invalid){
      rows=original
      return say(priceNote,true)
    }
    if(rows.length===original.length&&!insert){
      if(!written.includes('type'))reviseTypes(rows,original)
      if(!shareSpecs(rows,original,()=>nextItem++)){
        rows=original
        return say('같은 품목의 사양을 서로 다르게 입력할 수 없습니다.',true)
      }
    }
    keepPriceIds(rows)
    settleSheet(rows)
    pad()
    if(JSON.stringify(rows)!==before){
      past.push(before)
      if(past.length>100)past.shift()
      future=[]
    }
    draw()
    onchange()
  }
  function travel(from,into){
    if(!from.length)return
    into.push(JSON.stringify(rows))
    rows=JSON.parse(from.pop())
    // 저장으로 없어진 가격을 다시 넣을 때는 서버에서 ID를 새로 받는다.
    for(const row of rows)if(!prices.has(row.price_id))delete row.price_id
    draw()
    onchange()
    say('')
  }

  // 바로 치면 덮어쓰고(kind=type) 더블클릭과 F2는 있던 글에서 고친다(kind=edit).
  function begin(kind,over){
    const key=sheetKeys[at.c]
    at={r:top(at.r,at.c),c:at.c}
    if(!writable(rows[at.r],key))return say(feeNote,true)
    to={r:bottom(at.r,at.c),c:at.c}
    editing={kind}
    if(!over){
      input.value=cellOf(rows[at.r],key)
      input.setSelectionRange(input.value.length,input.value.length)
    }
    paint()
    return true
  }
  function commit(){
    if(!editing)return
    const {r,c}=at,key=sheetKeys[c],value=input.value
    editing=null
    input.value=''
    if(value.replace(/\r\n?/g,'\n').trim()===cellOf(rows[r],key))return paint()
    if(change(()=>setCell(rows[r],key,value),[key])===false)paint()
  }
  function cancel(){
    editing=null
    input.value=''
    paint()
  }
  function step(down,right){
    let r=down>0?bottom(at.r,at.c)+1:at.r+down,c=at.c+right
    if(c>last&&r<rows.length-1){c=0;r++}
    if(c<0&&r>0){c=last;r--}
    if(r>=rows.length&&rows.length<sheetLimit.rows)change(()=>{rows.push(blank())})
    go(r,c)
  }
  // Ctrl+화살표는 값이 이어진 끝이나 다음 값으로 간다.
  function jump(down,right,extend){
    const has=(r,c)=>!!cellOf(rows[top(r,c)],sheetKeys[c]),inside=(r,c)=>r>=0&&r<rows.length&&c>=0&&c<=last
    let {r,c}=extend?to:at
    if(!extend&&down>0)r=bottom(r,c)
    const joined=has(r,c)&&inside(r+down,c+right)&&has(r+down,c+right)
    while(inside(r+down,c+right)){
      if(joined&&!has(r+down,c+right))break
      r+=down
      c+=right
      if(!joined&&has(r,c))break
    }
    go(r,c,extend)
  }

  function clear(){
    let count=0
    eachCell((row,key)=>{if(typed(row,key))count++})
    if(count&&change(()=>eachCell((row,key)=>setCell(row,key,'')),pickedKeys())===false)return
    say(count?`${count}칸을 비웠습니다.`:'')
  }
  function fillDown(){
    const {r1,r2,c1,c2}=picked(),from=r1===r2?r1-1:r1
    if(from<0)return say('맨 윗줄은 위에서 가져올 값이 없습니다.',true)
    let covered=0
    const done=change(()=>{
      for(let c=c1;c<=c2;c++){
        const key=sheetKeys[c],value=typed(rows[top(from,c)],key)
        for(let r=from+1;r<=r2;r++){
          if(top(r,c)!==r)covered++
          else if(value&&!writable(rows[r],key))return say(feeNote,true)
          else setCell(rows[r],key,value)
        }
      }
    },pickedKeys())
    if(done!==false)say(covered?`병합한 칸 ${covered}개는 건너뛰었습니다.`:'')
  }

  function copy(event,cut){
    if(editing)return
    event.preventDefault()
    const {r1,r2,c1,c2}=picked(),lines=[],meta=[]
    let html=''
    for(let r=r1;r<=r2;r++){
      const cells=[],info=[]
      html+='<tr>'
      for(let c=c1;c<=c2;c++){
        const key=sheetKeys[c],covered=top(r,c)!==r,height=Math.min(bottom(r,c),r2)-r+1
        const auto=!covered&&isAuto(rows[r],key)&&!isManual(rows[r],key)
        let value=covered?'':cellOf(rows[r],key)
        // 조합의 일부만 복사하면 복사한 줄 수로, 한 줄만 복사하면 그 제품의 ARRAY로 적는다.
        if(key==='array'&&rows[r].combo&&!isManual(rows[top(r,c)],key)&&(!covered||r===r1))value=height>1?`${height}종조합`:rows[r].own||''
        cells.push(value)
        info.push({auto:auto&&key!=='array',format:rows[r].format?.[key]})
        if(!covered||r===r1)html+=`<td${height>1?` rowspan="${height}"`:''}>${safe(value).replaceAll('\n','<br>')}</td>`
      }
      html+='</tr>'
      lines.push(cells)
      meta.push({cells:info,own:rows[r].own})
    }
    const text=lines.map(cells=>cells.map(v=>/[\t\n"]/.test(v)?`"${v.replaceAll('"','""')}"`:v).join('\t')).join('\n')
    event.clipboardData.setData('text/plain',text)
    event.clipboardData.setData('text/html',`<table>${html}</table>`)
    copied={text,meta}
    input.value=''
    const size=`${r2-r1+1}줄 × ${c2-c1+1}칸을 `
    if(cut)clear()
    say(size+(cut?'잘라냈습니다.':'복사했습니다.'))
  }
  function paste(event){
    const text=event.clipboardData.getData('text/plain').replace(/\r\n?/g,'\n'),html=event.clipboardData.getData('text/html')
    const data=/<table/i.test(html)&&parseTable(html)||parseTabs(text)
    const single=data.cells.length===1&&data.cells[0].length===1
    // 칸 안에서 고치던 중이면 한 칸짜리 글은 커서 자리에 넣는다.
    if(editing&&single)return
    event.preventDefault()
    if(editing)cancel()
    if(!text.trim()&&!data.cells.flat().some(Boolean))return
    if(data.cells.flat().some(value=>value.length>sheetLimit.text))return say(`한 칸에는 ${sheetLimit.text}자까지 적을 수 있습니다.`,true)
    // 이 표에서 복사했으면 자동으로 계산한 칸은 자동인 채로, 꾸밈도 함께 붙인다.
    const meta=copied&&copied.text===text?copied.meta:null
    const value=(y,x)=>meta?.[y]?.cells[x]?.auto?'':data.cells[y][x]
    const copyFormat=(row,key,y,x)=>{if(meta)setFormat(row,key,meta[y].cells[x].format||{})}
    if(single){
      const done=change(()=>{
        let locked=false
        eachCell((row,key)=>{
          if(!writable(row,key)&&value(0,0))locked=true
          else{setCell(row,key,value(0,0));copyFormat(row,key,0,0)}
        })
        if(locked)return say(feeNote,true)
      },pickedKeys())
      return done!==false&&say('붙여넣었습니다.')
    }
    const {r1,c1}=picked(),end=r1+data.cells.length
    const width=Math.min(data.cells[0].length,last-c1+1),keys=sheetKeys.slice(c1,c1+width)
    if(end>sheetLimit.rows)return say(`견적서는 ${sheetLimit.rows}줄까지 쓸 수 있습니다.`,true)
    const merges=data.merges.filter(m=>m.c<width).map(m=>({key:keys[m.c],start:r1+m.r,end:r1+m.r+m.height}))
    const inCombo=(r,key)=>comboKeys.includes(key)&&!!rows[r]?.combo
    let split=0,lost=0
    const done=change(()=>{
      while(rows.length<end)rows.push(blank())
      // 붙인 자리 아래로 이어지던 병합은 끊는다. 단가와 공급가액은 두 번 더해지지 않도록 값을 남기지 않는다.
      cutAbove(rows,end,keys.filter(key=>!inCombo(end,key)),key=>key!=='price'&&key!=='amount')
      for(let y=0;y<data.cells.length;y++)for(let x=0;x<width;x++){
        const row=rows[r1+y],key=keys[x]
        if(!writable(row,key)&&value(y,x))return say(feeNote,true)
        if(inCombo(r1+y,key)){
          if(!isMerged(row,key))setCell(row,key,value(y,x))
          else if(value(y,x))return say(comboNote,true)
          continue
        }
        setMerged(row,key,false)
        setCell(row,key,value(y,x))
        copyFormat(row,key,y,x)
      }
      for(const {key,start,end} of merges){
        const group=rows.slice(start,end)
        if(group.some(row=>row.fee))return say('별도 비용 행은 병합할 수 없습니다.',true)
        if(comboKeys.includes(key)&&group.some(row=>row.combo)){
          // 이미 조합한 줄 안의 병합은 조합의 병합과 같다.
          if(group.some(row=>row.combo!==group[0].combo))return say(comboNote,true)
        }else if(key==='model')split++
        else lost+=mergeColumn(rows,key,start,end)
      }
      // 조합한 줄을 그대로 붙였으면 조합으로 받는다.
      for(const {start,end} of merges.filter(m=>m.key==='array')){
        const same=key=>merges.some(m=>m.key===key&&m.start===start&&m.end===end)
        if(cellOf(rows[start],'array')!==`${end-start}종조합`||!same('kit_size')||!same('kit')||rows[start].combo)continue
        const tag=Math.max(0,...rows.map(row=>row.combo||0))+1
        for(let r=start;r<end;r++)Object.assign(rows[r],{combo:tag,own:meta?.[r-r1]?.own||''})
      }
    },keys)
    if(done===false)return
    at={r:r1,c:c1}
    to={r:end-1,c:c1+width-1}
    paint()
    say([`${data.cells.length}줄을 붙여넣었습니다.`,split?'모델명 칸의 병합은 풀었습니다.':'',lost?`병합하며 값 ${lost}개를 버렸습니다.`:'',
      width<data.cells[0].length?`오른쪽 ${data.cells[0].length-width}칸은 표 밖이라 넣지 않았습니다.`:''].filter(Boolean).join(' '),!!lost)
  }

  function remove(){
    const {r1,r2}=picked()
    const done=change(()=>{
      // 지우는 줄에서 시작한 병합은 바로 아래 줄이 값을 받는다.
      if(rows[r2+1])cutAbove(rows,r2+1,sheetKeys.filter((key,c)=>top(r2+1,c)>=r1))
      rows.splice(r1,r2-r1+1)
    })
    if(done===false)return
    go(r1,at.c)
    say(`${r2-r1+1}줄을 지웠습니다.`)
  }
  function addPrice(){
    const first=at.r
    const start=rows[first].combo?top(first,sheetKeys.indexOf('kit')):first
    const end=rows[start].combo?bottom(start,sheetKeys.indexOf('kit'))+1:start+1
    const group=rows.slice(start,end)
    if(group.some(row=>row.fee||row.legacy_price||!cellOf(row,'model')))return say('모델명을 적은 일반 품목이나 조합을 골라 주세요.',true)
    if(rows.findLastIndex((row,r)=>!isBlank(row,rows[r+1]))+1+group.length>sheetLimit.rows)return say('가격을 추가할 줄이 부족합니다.',true)
    const tag=Math.max(0,...rows.map(row=>row.combo||0))+1
    const done=change(()=>{
      const added=group.map((row,i)=>{
        if(!row.quote_item&&!row.item_key)row.item_key=nextItem++
        const copy=structuredClone(row)
        delete copy.price_id
        if(copy.combo)copy.combo=tag
        for(const key of numberKeys)setCell(copy,key,'')
        for(const key of sheetKeys){
          if(!i||!['price','amount',...comboKeys].includes(key))setMerged(copy,key,false)
          if(isMerged(row,key)&&!isMerged(copy,key)&&!numberKeys.includes(key))setCell(copy,key,cellOf(rows[top(start+i,sheetKeys.indexOf(key))],key))
        }
        return copy
      })
      rows.splice(end,0,...added)
      if(rows.length>sheetLimit.rows)rows.length=sheetLimit.rows
    },[],true)
    if(done===false)return
    go(end,sheetKeys.indexOf(group.length>1&&isMerged(group[1],'price')?'kit':'pcs'))
    say('수량과 단가를 입력하세요. 사양은 같은 품목의 모든 가격에 적용됩니다.')
  }
  function addFee(){
    let r=rows.findLastIndex((row,r)=>!isBlank(row,rows[r+1]))+1
    if(r>=sheetLimit.rows)return say(`견적서는 ${sheetLimit.rows}줄까지 쓸 수 있습니다.`,true)
    change(()=>{rows[r]={...blank(),fee:true}})
    go(r,0)
    say('비용명과 공급가액을 적어 주세요.')
  }
  // 고른 칸마다 걸친 병합까지 넓힌 줄이다.
  const reach=c=>{const {r1,r2}=picked();return [top(r1,c),bottom(r2,c)+1]}
  const pickedKeys=()=>{const {c1,c2}=picked();return sheetKeys.slice(c1,c2+1)}
  function merge(){
    const keys=pickedKeys()
    if(keys.includes('model'))return say('모델명은 병합하지 않습니다.',true)
    const ranges=new Map(keys.map(key=>[key,reach(sheetKeys.indexOf(key))]))
    // 단가를 병합하면 공급가액도 같은 줄로 병합한다.
    if(ranges.has('price')){
      const [a,b]=ranges.get('price'),[x,y]=reach(sheetKeys.indexOf('amount'))
      if(b-a>1&&!fullCombo(rows,a,b))return say(priceNote,true)
      ranges.set('amount',[Math.min(a,x),Math.max(b,y)])
    }
    if([...ranges.values()].every(([start,end])=>end-start<2))return say('위아래로 두 줄 이상 골라 주세요. 옆 칸끼리는 병합하지 않습니다.',true)
    for(const [key,[start,end]] of ranges){
      const group=rows.slice(start,end)
      if(group.some(row=>row.fee))return say('별도 비용 행은 병합할 수 없습니다.',true)
      if(comboKeys.includes(key)&&group.some(row=>row.combo)&&group.some(row=>row.combo!==group[0].combo))return say(comboNote,true)
    }
    let lost=0
    change(()=>{
      for(const [key,[start,end]] of ranges)if(!comboKeys.includes(key)||!rows[start].combo)lost+=mergeColumn(rows,key,start,end)
    })
    say(lost?`병합하고 맨 위의 값만 남겼습니다. 버린 값 ${lost}개.`:'병합했습니다.',!!lost)
  }
  function unmerge(){
    let count=0,blocked=false
    change(()=>{
      for(const key of pickedKeys()){
        const [start,end]=reach(sheetKeys.indexOf(key))
        for(let r=start+1;r<end;r++){
          if(!isMerged(rows[r],key))continue
          if(comboKeys.includes(key)&&rows[r].combo){blocked=true;continue}
          count++
          // 단가와 공급가액은 함께 병합하고 함께 푼다.
          for(const k of key==='price'||key==='amount'?['price','amount']:[key])setMerged(rows[r],k,false)
        }
      }
    })
    if(blocked)say(comboNote,true)
    else say(count?'병합을 풀었습니다. 값은 맨 위 칸에 있습니다.':'고른 칸에 병합이 없습니다.',!count)
  }
  function combine(){
    const {r1,r2}=picked(),group=rows.slice(r1,r2+1)
    if(group.length<2)return say('조합할 줄을 둘 이상 골라 주세요.',true)
    if(group.some(row=>row.fee))return say('별도 비용 행은 조합할 수 없습니다.',true)
    if(combosOf(rows).some(([start,end])=>start===r1&&end===r2+1))return say('이미 조합한 줄입니다.',true)
    let lost=0
    if(group.some((row,i)=>itemOf(row)&&group.slice(0,i).some(other=>itemOf(other)===itemOf(row))))return say('같은 품목의 수량별 가격은 서로 조합할 수 없습니다.',true)
    if(change(()=>{lost=combineRows(rows,r1,r2+1)})===false)return
    go(r1,sheetKeys.indexOf('kit'))
    say(`${group.length}종조합으로 묶었습니다.`+(lost?` KIT SIZE와 KIT는 맨 위의 값만 남겼습니다. 버린 값 ${lost}개.`:''),!!lost)
  }
  function release(){
    const {r1,r2}=picked(),found=combosOf(rows).filter(([start,end])=>start<=r2&&end>r1)
    if(!found.length)return say('고른 줄에 조합이 없습니다.',true)
    if(found.some(([a,b])=>rows.slice(a+1,b).some(row=>isMerged(row,'price'))))return say('먼저 공통 단가 병합을 풀어 주세요.',true)
    if(change(()=>found.forEach(([start,end])=>releaseCombo(rows,start,end)))===false)return
    say('조합을 풀었습니다. 그 줄의 병합도 풀었습니다.')
  }
  function setFormat(row,key,format){
    row.format={...row.format,[key]:Object.fromEntries(Object.entries(format).filter(([,value])=>value))}
    if(!Object.keys(row.format[key]).length)delete row.format[key]
    if(!Object.keys(row.format).length)delete row.format
  }
  function decorate(name,value){
    change(()=>eachCell((row,key)=>setFormat(row,key,{...row.format?.[key],[name]:value})))
    focus()
  }
  function memo(){
    const r=at.r
    memoDialog.innerHTML=`<form method="dialog"><h2 id="memoHeading">${r+1}번 줄 견적 메모</h2>
      <label>견적서에는 찍히지 않는 내부 메모입니다.<textarea rows="4" maxlength="${sheetLimit.text}"></textarea></label>
      <div class="productActions"><button type="button">취소</button><button value="save">적용</button></div></form>`
    const text=memoDialog.querySelector('textarea')
    text.value=rows[r].memo||''
    memoDialog.querySelector('[type=button]').onclick=()=>memoDialog.close()
    memoDialog.querySelector('form').onsubmit=()=>change(()=>{
      if(text.value.trim())rows[r].memo=text.value.trim()
      else delete rows[r].memo
    })
    memoDialog.showModal()
  }

  const acts={addPrice,undo:()=>travel(past,future),redo:()=>travel(future,past),remove,fee:addFee,down:fillDown,memo,merge,unmerge,combine,release,
    more(){
      const count=Math.min(5,sheetLimit.rows-rows.length)
      change(()=>{for(let i=0;i<count;i++)rows.push(blank())})
      say(count?`${count}줄을 더했습니다.`:`견적서는 ${sheetLimit.rows}줄까지 쓸 수 있습니다.`,!count)
    }}
  tools.onclick=event=>{
    const button=event.target.closest('button')
    if(!button)return
    commit()
    if(button.dataset.align)return decorate('align',button.getAttribute('aria-pressed')==='true'?'':button.dataset.align)
    acts[button.dataset.act]()
    if(button.dataset.act!=='memo')focus()
  }
  tools.onchange=event=>decorate(event.target.dataset.format,event.target.value)

  const arrows={ArrowUp:[-1,0],ArrowDown:[1,0],ArrowLeft:[0,-1],ArrowRight:[0,1]}
  function typeKey(event,ctrl){
    const arrow=arrows[event.key]
    if(event.key==='Enter'&&event.altKey){
      input.setRangeText('\n',input.selectionStart,input.selectionEnd,'end')
      paint()
    }else if(event.key==='Enter'){commit();step(event.shiftKey?-1:1,0)}
    else if(event.key==='Tab'){commit();step(0,event.shiftKey?-1:1)}
    else if(event.key==='Escape')cancel()
    else if(event.key==='F2')editing.kind=editing.kind==='type'?'edit':'type'
    // 바로 쳐서 고치던 중이면 화살표로 넣고 옮긴다. 있던 글을 고치던 중이면 글 안에서 움직인다.
    else if(arrow&&editing.kind==='type'&&!event.shiftKey&&!ctrl){
      commit()
      go(arrow[0]>0?bottom(at.r,at.c)+1:at.r+arrow[0],at.c+arrow[1])
    }else return false
  }
  function moveKey(event,ctrl){
    const arrow=arrows[event.key],extend=event.shiftKey,from=extend?to:at,letter=event.key.toLowerCase()
    if(arrow){
      if(ctrl)jump(...arrow,extend)
      else go((arrow[0]>0&&!extend?bottom(at.r,at.c):from.r)+arrow[0],from.c+arrow[1],extend)
    }else if(ctrl&&(letter==='c'||letter==='x')){
      // 고른 글이 있어야 브라우저가 복사 이벤트를 보낸다.
      input.value=' '
      input.select()
      setTimeout(()=>{if(!editing)input.value=''})
      return false
    }else if(ctrl&&letter==='a'){at={r:0,c:0};go(rows.length-1,last,true)}
    else if(ctrl&&letter==='z')travel(...(extend?[future,past]:[past,future]))
    else if(ctrl&&letter==='y')travel(future,past)
    else if(ctrl&&letter==='d')fillDown()
    else if(event.key==='Home')go(ctrl?0:from.r,0,extend)
    else if(event.key==='End')go(ctrl?Math.max(0,rows.findLastIndex((row,r)=>!isBlank(row,rows[r+1]))):from.r,last,extend)
    else if(event.key==='Tab')step(0,extend?-1:1)
    else if(event.key==='Enter')step(extend?-1:1,0)
    else if(event.key==='F2')begin('edit')
    else if(event.key==='Delete')clear()
    else if(event.key==='Backspace')begin('type',true)
    else if(event.key==='Escape')go(at.r,at.c)
    else return false
  }
  input.onkeydown=event=>{
    // 한글을 조합하는 동안의 키는 입력기에 맡긴다.
    if(event.isComposing||event.keyCode===229)return
    const ctrl=event.ctrlKey||event.metaKey
    if((editing?typeKey:moveKey)(event,ctrl)!==false)event.preventDefault()
  }
  // 고르기만 하던 중에 글자를 치면 그 칸을 덮어쓴다. 한글은 조합이 시작될 때 바로 고치기로 바꾼다.
  input.oninput=()=>{
    if(!editing&&!begin('type',true))input.value=''
    paint()
  }
  input.addEventListener('compositionstart',()=>{
    if(editing||begin('type',true))return
    input.blur()
    setTimeout(focus)
  })
  input.onblur=commit
  input.addEventListener('copy',event=>copy(event,false))
  input.addEventListener('cut',event=>copy(event,true))
  input.addEventListener('paste',paste)

  const spotOf=el=>{
    const cell=el.closest('[data-c]'),line=el.closest('[data-row]'),head=el.closest('thead [data-from]')
    if(cell)return {kind:'cell',r:Number(cell.dataset.r),c:Number(cell.dataset.c)}
    if(line)return {kind:'row',r:Number(line.dataset.row)}
    if(head)return {kind:'column',c:Number(head.dataset.from),end:Number(head.dataset.to??head.dataset.from)}
    if(el.closest('[data-all]'))return {kind:'all'}
  }
  function pick(spot,extend){
    if(spot.kind==='cell')go(spot.r,spot.c,extend)
    if(spot.kind==='row'){at={r:extend?at.r:spot.r,c:0};to={r:spot.r,c:last};paint()}
    if(spot.kind==='column'){at={r:0,c:extend?at.c:spot.c};to={r:rows.length-1,c:spot.end};paint()}
    if(spot.kind==='all'){at={r:0,c:0};to={r:rows.length-1,c:last};paint()}
  }
  area.onmousedown=event=>{
    if(event.button||event.target===input)return
    const spot=spotOf(event.target)
    if(!spot)return
    event.preventDefault()
    commit()
    pick(spot,event.shiftKey)
    dragging=spot.kind
    focus()
  }
  area.onmouseover=event=>{
    if(!dragging||!(event.buttons&1))return
    const spot=spotOf(event.target)
    if(dragging==='cell'&&spot?.kind==='cell')go(spot.r,spot.c,true)
    else if(dragging==='row'&&spot&&'r' in spot)pick({kind:'row',r:spot.r},true)
    else if(dragging==='column'&&spot?.kind==='column')pick(spot,true)
  }
  area.ondblclick=event=>{
    const spot=spotOf(event.target)
    if(spot?.kind!=='cell')return
    go(spot.r,spot.c)
    if(begin('edit'))focus()
  }
  new ResizeObserver(()=>{if(area.isConnected)paint()}).observe(area)
  draw()

  return {
    commit,
    // 빈 줄을 뺀 지금 값이다. 저장할 때는 화면의 빈 줄도 함께 정리해 줄 번호를 맞춘다.
    rows:()=>rows.filter((row,r)=>!isBlank(row,rows[r+1])),
    // 저장 중 찾기 창에서 추가한 품목은 보낸 줄에 포함되지 않는다.
    savedRows(submitted,stored){
      prices=new Set(stored.map(row=>row.price_id).filter(Boolean))
      submitted.forEach((row,r)=>{
        const saved=stored[r]
        delete row.item_key
        for(const key of ['quote_item','price_id','combo_id','spec']){
          if(key in saved)row[key]=saved[key]
          else delete row[key]
        }
      })
    },
    tidy(){
      rows=this.rows()
      pad()
      draw()
    },
    all:()=>rows,
    select(r,key=sheetKeys[0]){go(r,sheetKeys.indexOf(key));focus()},
    // 고른 줄이 비었으면 그 줄, 아니면 첫 빈 줄에 넣고 줄 위치를 돌려준다. 자리가 없으면 false다.
    insert(row){
      commit()
      const free=r=>rows[r]&&!rows[r].fee&&isBlank(rows[r],rows[r+1])
      let r=free(at.r)?at.r:rows.findIndex((_,r)=>free(r))
      if(r<0){
        if(rows.length>=sheetLimit.rows)return false
        r=rows.length
      }
      change(()=>{rows[r]={merged:[],manual:[],...row}})
      return r
    },
  }
}

export {sheetColumns,numberKeys,sheetLimit,leastRows,toNumber,cellOf,isManual,isBlank,blocksOf,spreadOf,calculateSheet,sheetSums,missingOf,
  sheetTable,sheetFrame,showHead,showTotal,sheetPages,sheetGrid}
