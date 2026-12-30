// 업무 기록의 이름과 상세 화면의 삭제 단추. 지울 수 있는지는 서버가 정한다.
import {route,setShown} from './common/navigation.js'
import {searched} from './common/search.js'

// 삭제의 답을 기다리는 한도(밀리초). 답이 없으면 창을 닫고 결과를 확인하라고 알린다.
const deleteLimit=30000
export const recordNames={mail:'메일',sent:'보낸 메일',customers:'고객사',products:'제품',kits:'키트',quotes:'견적요청',estimates:'견적서',orders:'수주',specs:'사양서'}
// 목록의 이름. 제품 분석 목록에는 견적요청과 발주가 함께 있다.
export const listNames={...recordNames,quotes:'제품 분석'}

// sources는 지금 자료와 업무 화면을 돌려준다.
export function createRecords({host,dialog:modal,safe,can,reason,redrawHere,sources}){
function title(kind,id){
  const {messages,rows,customers,products,kits,estimates,orders,specs}=sources()
  const find=list=>list.find(r=>r.id===id)
  switch(kind){
    case 'sent': return find(messages)?.title||'메일 '+id
    case 'mail': return find(rows)?.title||'메일 '+id
    case 'customers': return customers.get(Number(id))?.name||'고객사 '+id
    case 'products': {
      const p=products.get(id)
      return p?p.code+' · '+p.name:'제품 '+id
    }
    case 'kits': return kits.no({id})
    case 'quotes': return rows.find(r=>r.qid===id)?.number||'견적요청 '+id
    case 'estimates': return find(estimates.all())?.number||'견적서 '+id
    case 'specs': return specs.get(id)?.number||'사양서 '+id
    case 'orders': {
      const o=find(orders.all())
      return o?orders.number(o)+' · '+o.customer:'수주 '+id
    }
  }
}
// 그린 화면이 상세이면 삭제 단추를 붙인다.
function addDeletion(){
  let [kind,key,mode]=route()
  if(!kind)kind='mail'
  const id=Number(key),box=kind
  // 받은 메일과 보낸 메일을 함께 보는 목록에서 연 메일.
  if(kind==='all')kind=sources().rows.some(m=>m.id===id)?'mail':'sent'
  const section=host.querySelector('section.detail')
  if(!section||!id||mode||!recordNames[kind])return
  if(['sent','quotes','estimates','quote'].includes(kind))return
  if(kind==='mail'&&!section.querySelector('.detailTop'))return
  const bar=document.createElement('div')
  bar.className='detailActions'
  const first=section.firstElementChild
  // 메일은 태그와 [답장]이 있는 맨 위의 줄에 함께 둔다.
  if(kind==='mail')first.querySelector('.mailTags').after(bar)
  else section.prepend(bar)
  if(kind!=='mail'&&first?.matches('a'))bar.append(first)
  const button=document.createElement('button')
  button.type='button'
  button.className='deleteRecord'
  const allowed=can({kits:'products',specs:'specifications'}[kind]||kind)
  button.textContent=recordNames[kind]+(allowed?' 삭제':' 삭제 영향 조회')
  bar.append(button)
  button.onclick=async()=>{
    const url='./records/'+kind+'/'+id
    const name=title(kind,id)
    button.disabled=true
    try{
      const check=await fetch(url)
      if(!check.ok)throw Error()
      const info=await check.json()
      if(!button.isConnected)return
      const blocked=!allowed||info.links.length>0||!!info.blocked
      const revisions=info.revisions||0,items=info.count-revisions
      const message=info.links.length?'다음 기록에서 사용 중입니다. 연결을 먼저 해제해 주세요.':info.blocked||
        (info.count?`소속 ${[items?`${{kits:'구성 제품 연결',customers:'담당자'}[kind]||'아이템'} ${items}건`:'',revisions?`리비전 ${revisions}건`:''].filter(Boolean).join(', ')}도 함께 삭제됩니다. `:'')+
        ({mail:'외부·가상 메일은 직원 메일함에서만 삭제됩니다. ',quotes:'원본 메일과 제품은 유지됩니다. ',estimates:'견적요청과 제품, 키트는 유지됩니다. ',orders:'이어진 메일과 견적서는 유지됩니다. ',specs:'넣은 모델은 수주 대기로 돌아갑니다. ',kits:'제품은 유지됩니다. '}[kind]||'')+
        '삭제 후에는 되돌릴 수 없습니다.'
      modal.innerHTML=`<h2 id="deleteHeading">${recordNames[kind]} 삭제${!allowed?' 영향 조회':blocked?' 불가':' 확인'}</h2>
        <p><b>${safe(name)}</b></p><p>${message}</p>
        <div class="dependencies">${info.links.map(r=>`<a href="#${['quotes','estimates'].includes(r.kind)?'quote':r.kind}/${r.id}">${recordNames[r.kind]} · ${safe(title(r.kind,r.id))} ↗</a>`).join('')}</div>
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
            history.replaceState(null,'','#'+box+(searched[box]||''))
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
return {addDeletion}
}
