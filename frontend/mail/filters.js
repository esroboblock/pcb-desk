// 직원 메일함의 저장 필터. 위쪽의 [저장 필터], 조건 줄의 [조건 저장]과 그 아래의 한 줄, 창을 맡는다.
// 어느 필터를 열었는지는 주소의 filter(번호-연 때의 버전)로만 알고, 조회는 주소의 조건으로 한다. 저장도 주소의 버전으로 보내 먼저 저장한 것을 지킨다.
import {reason,requestJSON} from '../common/api.js'
import {hashQuery,shownHash} from '../common/navigation.js'
import {safe} from '../common/page.js'

const refusedHtml=(message,rest)=>`<div class="refused"><p role="alert">${message}</p>${rest}<button type="button" class="all quiet">모두 보기</button></div>`
const unread='저장 필터를 불러오지 못했습니다.'

// point는 조건은 두고 주소의 filter만 바꾸는 함수, redraw는 목록을 다시 보이는 함수다.
export function createSavedFilters({dialog,point,redraw}){
  // line, name, save는 지금 그린 화면의 자리다. now는 지금 주소의 조회다: asking(조건이 있음), waiting(답을 기다림), failed(거절되거나 못 물음), conditions(서버가 답한 조건).
  // checked는 목록을 새로 읽어 확인한(하는) 주소의 filter, checking은 그 답을 기다리는 중이라는 뜻이다.
  let line,name,save,now={},filters,problem=false,reading=false,reads=0,latest,checked,checking=false,busy=false,said={},painted={},jumped=''
  // 이 탭에서 저장해 바뀐 버전. 뒤로 가서 저장하기 전의 주소를 열어도 남이 바꾼 것으로 보지 않는다.
  const moved=new Map()
  function follow(value){
    while(moved.has(value))value=moved.get(value)
    return value
  }
  const linkTo=f=>`#${f.problem?'mail?':f.address+'&'}filter=${f.id}-${f.version}`

  // 주소가 가리키는 필터. 모양이 틀렸거나 내 목록에 없으면 filter가 없고, 그때는 필터에 관한 것을 아무것도 보이지 않는다.
  function opened(){
    const [,id,version]=/^([1-9]\d{0,8})-([1-9]\d{0,8})$/.exec(hashQuery().get('filter'))||[]
    if(!id)return {}
    const seen=Number(version),filter=filters?.find(f=>f.id===Number(id))
    if(checking||reading&&filter?.version!==seen)return {seen,filter,waiting:true,stale:filter?.version>seen}
    if(problem&&!(filter?.version>=seen))return {seen,failed:true}
    return {seen,filter,stale:!!filter&&filter.version!==seen}
  }

  const read=()=>latest=load()
  // 나중에 시작한 읽기가 있으면 먼저 것은 버리고 그것을 기다린다.
  async function load(){
    const turn=++reads
    reading=true
    const next=await requestJSON('./saved-filters/mail').catch(()=>undefined)
    if(turn!==reads)return latest
    reading=checking=false
    problem=!next
    if(next)filters=next
    refresh()
  }
  function refresh(){
    if(line?.isConnected&&location.hash===shownHash)redraw()
  }

  // place의 name은 창을 여는 [저장 필터], keep은 [조건 저장], line은 연 필터의 이름과 알릴 것을 보이는 줄이다.
  function draw(place,state){
    now=state
    if(place.line!==line){
      ({line,name,keep:save}=place)
      checked=undefined
      painted={}
      line.innerHTML=`<b></b><small role="status"></small><a class="latest">최신 필터 열기</a><b role="alert"></b><button type="button" class="readFilters">다시 시도</button>`
      name.onclick=()=>openDialog()
      // 연 필터의 조건을 바꿨으면 그 필터에, 아니면 새 이름을 적어 저장한다.
      save.onclick=()=>painted.changed?keep():openDialog(true)
    }
    // 필터가 든 주소로 옮겨 왔으면 다른 탭에서 삭제하거나 고쳤는지 한 번 확인한다. 조건을 바꾸거나 메일을 고를 때는 filter가 그대로라 읽지 않는다.
    const value=hashQuery().get('filter')
    if(value!==checked){
      checked=value
      if(opened().seen){
        checking=true
        read()
      }
    }
    paint()
    if(dialog.open)fill()
    // 창에서 필터를 골라 새로 그렸으면 초점을 이름에 둔다. 적던 글이 있어 옮기지 않았으면 그대로 둔다.
    if(jumped&&jumped===location.hash&&document.activeElement===document.body)name.focus({preventScroll:true})
    jumped=''
  }
  function paint(){
    const {filter,waiting,failed,stale}=opened(),held=waiting||now.waiting
    const changed=!!filter&&!stale&&(held?painted.id===filter.id&&painted.changed:
      !now.failed&&(filter.problem?now.asking:!now.asking||JSON.stringify(now.conditions)!==JSON.stringify(filter.conditions)))
    painted={id:filter?.id,changed}
    const [title,status,newest,alarm,again]=line.children,focused=document.activeElement
    name.textContent=filter?filter.name:'저장 필터'
    name.classList.toggle('on',!!filter)
    if(filter)name.setAttribute('aria-label','저장 필터 '+filter.name)
    else name.removeAttribute('aria-label')
    title.textContent=filter?.name||''
    status.textContent=!filter?'':stale?'다른 곳에서 먼저 바뀜':filter.problem&&!now.asking?'조건을 읽을 수 없음':!changed?'':now.asking?'바뀜':'바뀜 · 조건이 없어 저장할 수 없습니다.'
    save.classList.toggle('on',changed)
    save.title=changed?`‘${filter.name}’ 필터에 저장`:'새 필터로 저장'
    save.disabled=busy||held||!now.conditions
    newest.hidden=!stale
    if(stale)newest.href=linkTo(filter)
    // 조건이 없으면 목록 자리에서 알린다(gate).
    again.hidden=!failed||!now.asking
    alarm.textContent=!again.hidden?unread:said.at===location.hash?said.text:''
    // 연 필터의 이름은 단추에 있으므로 알릴 것이 있을 때만 줄을 보인다.
    line.hidden=!status.textContent&&!alarm.textContent
    if(line.contains(focused)&&focused.closest('[hidden]'))name.focus({preventScroll:true})
  }
  // 조건이 없는 주소에 필터만 있을 때 전체 메일 대신 보일 것. 읽을 수 없는 필터나 아직 모르는 필터가 전체 조회로 보이지 않게 한다.
  function gate(){
    const {filter,waiting,failed}=opened()
    if(filter?.problem)return refusedHtml(`‘${safe(filter.name)}’ 필터를 열 수 없습니다.<br>${safe(filter.problem)}`,
      '<small>조건을 다시 골라 저장하거나 필터를 삭제할 수 있습니다. 그 전에는 저장된 필터가 바뀌지 않습니다.</small><button type="button" class="choose">조건 고르기</button>')
    if(waiting&&!filter)return '<p class="empty">저장 필터를 확인하는 중입니다.</p>'
    return failed?refusedHtml(unread,'<button type="button" class="readFilters">다시 시도</button>'):''
  }

  // 저장을 보내고 목록을 새로 읽는다. 저장하지 못했으면 까닭을, 저장했으면 빈 글을 돌려준다.
  async function send(data){
    const at=location.hash,value=data.filter?`${data.filter}-${data.version}`:null
    let saved,error=''
    busy=true
    refresh()
    try{
      const response=await fetch('./saved-filters',{method:'POST',body:JSON.stringify(data)})
      if(response.ok)saved=response.headers.get('Saved-Filter')
      else error=await reason(response,'저장하지 못했습니다. 잠시 뒤 다시 해 주세요.')
    }catch{error='저장 결과를 확인하지 못했습니다. 저장 필터를 다시 열어 확인해 주세요.'}
    busy=false
    const done=read()
    if(!error){
      if(value&&saved&&saved!==value)moved.set(value,saved)
      // 그사이 다른 필터를 열었거나 닫았으면 주소를 건드리지 않는다.
      if(value?hashQuery().get('filter')===value:location.hash===at){
        // 방금 저장한 것은 위에서 읽고 있으므로 옮겨 온 주소로 보지 않는다.
        checked=saved
        point(saved)
      }
    }
    await done
    return error
  }
  const change=(action,data)=>{
    const {filter,seen}=opened()
    return send({action,filter:filter.id,version:seen,...data})
  }
  async function keep(){
    const place=line
    said={}
    const error=await change('update',{conditions:now.conditions})
    if(error){
      if(!place.isConnected||location.hash!==shownHash)return alert(error)
      said={at:location.hash,text:error}
      paint()
    }
    if(place.isConnected&&document.activeElement===document.body)(save.disabled?name:save).focus({preventScroll:true})
  }

  function openDialog(toAdd=false){
    dialog.innerHTML=`<h2 id="savedHeading">저장 필터</h2>
      <div class="found" tabindex="-1" role="group" aria-label="저장한 필터"></div>
      <form class="openedFilter"><label>연 필터의 이름<input name="name" maxlength="31" required autocomplete="off"></label><button type="submit">이름 고치기</button>
        <button type="button" class="quiet closeFilter">필터 닫기</button><button type="button" class="quiet deleteFilter">삭제</button>
        <small hidden>다른 곳에서 먼저 바뀐 필터입니다. <a class="latest">최신 필터 열기</a></small></form>
      <form class="addFilter"><label>지금 조건을 새 필터로 저장<input name="name" maxlength="31" required autocomplete="off" placeholder="이름 (30자)"></label><button type="submit">새 필터로 저장</button><small role="status"></small></form>
      <b role="alert"></b><div class="productActions"><button type="button">닫기</button></div>`
    const own=dialog.querySelector('.openedFilter'),adding=dialog.querySelector('.addFilter'),alarm=dialog.querySelector('[role=alert]')
    // 저장하지 못하면 창과 적던 이름을 그대로 두고 까닭을 보인다. 그사이 창을 닫았으면 알림창으로 알린다.
    async function run(sending,input){
      if(busy)return
      alarm.textContent=''
      const error=await sending()
      if(!alarm.isConnected||!dialog.open)return error&&alert(error)
      if(!error)return dialog.close()
      alarm.textContent=error
      if(document.activeElement===document.body||document.activeElement===dialog)input.focus()
    }
    own.onsubmit=event=>{
      event.preventDefault()
      run(()=>change('rename',{name:own.elements.name.value}),own.elements.name)
    }
    adding.onsubmit=event=>{
      event.preventDefault()
      if(now.conditions)run(()=>send({action:'add',target:'mail',name:adding.elements.name.value,conditions:now.conditions}),adding.elements.name)
    }
    dialog.querySelector('.deleteFilter').onclick=()=>{
      if(confirm(`‘${opened().filter.name}’ 필터를 삭제할까요? 메일과 태그, 지금 고른 조건은 그대로 남습니다.`))run(()=>change('delete'),own.elements.name)
    }
    dialog.querySelector('.closeFilter').onclick=()=>{
      dialog.close()
      point('')
    }
    dialog.querySelector('.productActions button').onclick=()=>dialog.close()
    dialog.onclick=event=>{
      if(event.target.closest('.readFilters')){
        dialog.querySelector('.found').focus()
        read()
      }
      const link=event.target.closest('a')
      if(!link)return
      jumped=link.hash
      dialog.close()
    }
    read()
    fill()
    dialog.showModal()
    ;(toAdd?adding.elements.name:dialog.querySelector('.found')).focus()
  }
  // 적던 이름과 초점은 두고 목록과 쓸 수 있는 단추만 새로 맞춘다.
  function fill(){
    const found=dialog.querySelector('.found'),own=dialog.querySelector('.openedFilter'),adding=dialog.querySelector('.addFilter'),{filter,waiting,stale}=opened()
    const html=(problem?`<small>${unread} <button type="button" class="readFilters">다시 시도</button></small>`:'')+
      (filters?.length?filters.map(f=>`<div class="hit"><div><a href="${safe(linkTo(f))}" data-id="${f.id}">${safe(f.name)}</a>
        <small>${f.problem?'조건을 읽을 수 없음':{sent:'보낸 메일',both:'받은 메일과 보낸 메일'}[f.conditions.direction]||'받은 메일'}</small></div>${f.id===filter?.id?'<em>열어 둠</em>':''}</div>`).join(''):
      problem?'':`<small>${filters?'저장한 필터가 없습니다.':'불러오는 중입니다.'}</small>`)
    if(found.drawn!==html){
      const kept=found.contains(document.activeElement)&&document.activeElement.dataset.id
      found.innerHTML=found.drawn=html
      if(kept)(found.querySelector(`[data-id="${kept}"]`)||found).focus({preventScroll:true})
    }
    own.hidden=!filter
    if(filter){
      const {name}=own.elements
      // 고치던 이름은 새로 읽은 이름으로 바꾸지 않는다.
      if(name.value===(name.dataset.from||''))name.value=filter.name
      name.dataset.from=filter.name
      own.querySelector('small').hidden=!stale
      if(stale)own.querySelector('.latest').href=linkTo(filter)
    }
    for(const button of own.querySelectorAll('[type=submit],.deleteFilter'))button.disabled=busy||waiting||stale
    adding.querySelector('button').disabled=busy||!now.conditions
    adding.querySelector('small').textContent=now.conditions?'':!now.asking?'조건을 하나 이상 고르면 저장할 수 있습니다.':now.waiting?'조건에 맞는 메일을 찾는 중입니다.':'지금 조건으로 메일을 찾지 못해 저장할 수 없습니다.'
  }
  return {draw,gate,follow,read,isOpen:()=>!!opened().filter}
}
