// 사양서에 든 모델을 엑셀 표에 붙여 넣을 줄로 바꾼다. 칸의 차례와 서식은 받는 표에 맞춘 것이라 바꾸지 않는다.
import {safe} from '../common/page.js'

const width=36
const bold=new Set([3,5,6,9,24,35]),red=new Set([2,3,4,24])
const day=/^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/
// 숫자와 기호를 뺀 나머지가 이것뿐이면 엑셀이 수, 날짜, 시각으로 바꾼다.
const units=/^(?:e|[ap]m?|오전|오후|년|월|일|시|분|초|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)*$/i
const changes=text=>/^[=+\-@]/.test(text)||/^(true|false)$/i.test(text)||/\d/.test(text)&&units.test(text.replace(/[\d\s.,:\/%()$₩€¥£#+\-]/g,''))
const plain=value=>String(value??'').replace(/\s*[\r\n]+\s*/g,', ').replace(/\t/g,' ').trim()
// 1,200처럼 적은 수는 숫자로 넣고, 숫자로 읽을 수 없으면 적은 글자를 둔다.
function amount(value){
  const text=plain(value)
  return /^(\d+|\d{1,3}(,\d{3})+)(\.\d+)?$/.test(text)?Number(text.replaceAll(',','')):text
}
const size=(width,height)=>width&&height?`${width}*${height}`:''
// 모델의 크기와 ARRAY. ARRAY가 없는 단품은 제품 하나가 KIT이므로 PCS 크기를 비우고 KIT 크기만 적는다. 사양서의 줄도 같은 값으로 시작한다.
export function sizesOf(spec){
  const kit=size(spec.kit_width,spec.kit_height),pcs=size(spec.width,spec.height)
  return spec.array_none?{pcs_size:'',array:'무',kit_size:kit||pcs}:{pcs_size:pcs,array:size(spec.array_cols,spec.array_rows),kit_size:kit}
}
// 한쪽만 있으면 다른 쪽은 없다는 표시를 넣는다.
const sides=(top,bottom)=>[plain(top),plain(bottom)].map((text,i,both)=>text||(both[1-i]?'X':''))

/* line은 {m,cells}: 수주 모델과 양식에서 고친 줄의 값, head는 양식의 머리 칸, mixed는 모델마다 달라 머리 칸을 쓰지 않을 칸이다. */
function rowOf({m,cells},{number,head,mixed,contact}){
  const {spec}=m,shared=(key,own)=>mixed.has(key)?own:head[key]
  const layers=amount(shared('layers',spec.layers))
  const sizes=sizesOf(spec),row=Array(width).fill('')
  row[0]=m.created_day
  row[1]=plain(cells.due)
  row[6]=plain(shared('company',m.order.customer))
  row[7]=plain(contact(m))
  row[9]=plain(number)
  row[10]=plain(cells.name)
  row[11]=m.type
  row[12]=plain(spec.material)
  row[13]=layers
  row[14]=amount(shared('thickness',spec.thickness))
  row[15]=layers&&layers<=2?'':plain(shared('cu_inner',spec.cu_inner&&spec.cu_inner+'oz'))
  row[16]=plain(cells.cu_outer)
  ;[row[17],row[18]]=sides(cells.psr_top,cells.psr_bottom)
  ;[row[19],row[20]]=sides(cells.silk_top,cells.silk_bottom)
  row[21]=plain(cells.finish)
  row[22]=1
  row[25]=sizes.array
  row[26]=sizes.pcs_size
  row[27]=sizes.kit_size
  row[28]=amount(cells.quantity)
  row[29]=amount(cells.kit)
  row[35]=plain(spec.note)
  return row
}
// 비었으면 알릴 칸. 2층 이하의 내층 동박과 ARRAY가 없는 모델의 PCS 크기는 비는 것이 맞고, 특이사항은 없는 모델이 많아 알리지 않는다.
const wanted=[[9,'작지번호'],[6,'고객사'],[7,'담당자'],[1,'납기'],[10,'제품명'],[12,'재질'],[13,'층수'],[14,'두께'],[15,'내층 동박',row=>!(row[13]<=2)||row[13]===''],[16,'외층 동박'],[17,'PSR'],[19,'SILK'],
  [21,'표면처리'],[25,'ARRAY'],[26,'PCS 크기',row=>row[25]!=='무'],[27,'KIT 크기'],[28,'수량'],[29,'KIT']]

function cellHtml(value,i){
  const format=day.test(value)&&i<2?`yy\\/m\\/d`:typeof value==='string'&&changes(value)?'\\@':''
  return `<td style="border:.5pt solid windowtext;text-align:center;vertical-align:middle;font-family:'맑은 고딕';font-size:${i===4?11:9}pt;font-weight:${
    bold.has(i)?700:400};color:${red.has(i)?'red':'black'}${format&&`;mso-number-format:'${format}'`}">${safe(value)}</td>`
}

/* 줄마다 36칸인 표의 HTML(서식까지)과 탭으로 나눈 글(값만), 비어 있는 칸의 이름을 돌려준다. */
export function ledgerRows(lines,sheet){
  const rows=lines.map(line=>rowOf(line,sheet))
  return {
    html:`<meta charset="utf-8"><table style="border-collapse:collapse">${rows.map(row=>`<tr height="26" style="height:19.5pt">${row.map(cellHtml).join('')}</tr>`).join('')}</table>`,
    text:rows.map(row=>row.join('\t')).join('\r\n'),
    missing:wanted.filter(([i,,asked])=>rows.some(row=>row[i]===''&&(!asked||asked(row)))).map(([,name])=>name)
  }
}

// https가 아닌 주소에는 navigator.clipboard가 없어 복사 이벤트에 직접 넣는다. 넣었는지를 돌려준다.
export function copyRows({html,text}){
  let done=false
  const put=event=>{
    event.preventDefault()
    event.stopImmediatePropagation()
    event.clipboardData.setData('text/html',html)
    event.clipboardData.setData('text/plain',text)
    done=true
  }
  document.addEventListener('copy',put,{capture:true,once:true})
  try{return document.execCommand('copy')&&done}
  finally{document.removeEventListener('copy',put,true)}
}
