// 직원 메일함의 목록과 조회 조건. 어느 메일이 맞는지는 서버가 정하고, 여기서는 조건을 주소에 남기고 맞는 메일을 나누어 보인다.
import {requestJSON} from '../common/api.js'
import {hashQuery,setShown,shownHash} from '../common/navigation.js'
import {safe} from '../common/page.js'
import {hasWords,having,josa,searched} from '../common/search.js'
import {createSavedFilters} from './filters.js'

const pageSize=50,typingDelay=150
// 조건 창에서 고르는 것의 주소 이름. 받은 메일에만 쓰는 것은 보낸 메일로 옮길 때 뺀다.
const chosenNames=['period','day','from','to','receipt','replied','tags','match','without','untagged'],receivedOnly=['receipt','replied']
const ids=(next,name)=>next.get(name)?.split(',').map(Number)||[]
const dayText=text=>{
  const [year,month,day]=text.slice(0,10).split('-').map(Number)
  return `${month}/${day}(${'일월화수목금토'[new Date(Date.UTC(year,month-1,day)).getUTCDay()]})`
}
// 고른 보고일은 나중에 다시 열어도 그날이므로 올해가 아니면 해도 적는다.
const reportDay=day=>(day.slice(0,4)===new Date().toLocaleDateString('sv-SE',{timeZone:'Asia/Seoul'}).slice(0,4)?'':day.slice(0,4)+'/')+dayText(day)
const momentText=text=>`${dayText(text)} ${text.slice(11,16)}`
function periodText({kind,day,from,to},range){
  if(kind==='today')return '오늘 '+dayText(range.from)
  return kind?`${day?`보고일 ${reportDay(day)} ·`:'보고 업무일'} ${momentText(range.from)} ~ ${momentText(range.to)}`:from===to?from:`${from} ~ ${to}`
}

// 이어진 업무가 하나라도 있으면 등록 완료다. 취소한 업무도 센다. 서버의 조회와 같은 규칙이다.
export const registered=m=>m.works.length>0

export function createMailList({dialog,savedDialog,getTags,getMessages,getWorks,readMessages}){
  // host는 지금 그린 목록의 자리, view는 마지막으로 보인 답이다. 새 답을 기다리는 동안에는 view를 그대로 보인다.
  let host,kind,item,view,failure,drawn,first=0,opened,follow
  // pending은 지금 주소의 답을 기다리는 중이라는 뜻이다.
  let turn=0,timer,pending=false,rereads=0,waiting=[]
  const saved=createSavedFilters({dialog:savedDialog,point,redraw:()=>show()})
  const at=selector=>host.querySelector(selector)
  const own=()=>getMessages().filter(m=>m.sent===(kind==='sent'))
  // 주소의 조건. 연 필터(filter)는 조건이 아니므로 서버에 보내지 않는다.
  const asked=()=>{
    const next=hashQuery()
    next.delete('filter')
    return next
  }
  const settle=done=>{for(const resolve of waiting.splice(0))resolve(done)}
  const ask=next=>requestJSON(`./messages/staff/search?${new URLSearchParams([...next,['box',kind]])}`,undefined,'조건에 맞는 메일을 찾지 못했습니다.')
  // 목록을 읽은 뒤에 메일이 왔거나 다른 곳에서 업무의 연결이 바뀌었는지 서버의 답으로 안다.
  function outdated(answer){
    const known=new Set(getMessages().map(m=>m.id))
    return answer.works_version!==getWorks()||answer.ids.some(id=>!known.has(id))
  }

  // id는 열어 둔 메일이다. 그 메일이 있는 쪽을 보이고, 그 뒤에는 넘긴 쪽을 지킨다. 새 답까지 그리면 끝나는 약속을 돌려준다.
  function draw(next,box,id,html){
    if(next!==host){
      host=next
      view=failure=drawn=opened=undefined
      first=0
      build(box==='sent')
    }
    kind=box
    item=html
    if(id!==opened){
      opened=id
      follow=!!id
    }
    const now=hashQuery(),value=now.get('filter'),newest=saved.follow(value)
    if(newest!==value){
      now.set('filter',newest)
      rewrite(now)
    }
    const words=now.get('q')||'',input=at('input')
    if(input.value!==words)input.value=words
    return update()
  }
  function build(sent){
    host.innerHTML=`<form class="search" role="search"><input type="search" autocomplete="off" aria-label="${sent?'보낸 메일':'메일'} 찾기" placeholder="${sent?'받는':'보낸'} 사람, 고객사, 제목, 본문, 태그">
      ${['미등록','등록 완료'].map(s=>`<button type="button" class="filter" value="${s}">${s} <b></b></button>`).join('')}
      <button type="button" class="more" aria-haspopup="dialog">조건 <b></b></button>
      <div class="chips"></div><div class="saved"></div><button type="button" class="all">모두 보기</button>
      <div class="total"><small role="status"></small><div class="pages" hidden><button type="button" value="-1">이전</button><small></small><button type="button" value="1">다음</button></div></div></form>
      <div class="results"></div>`
    const input=at('input')
    at('form').onsubmit=event=>event.preventDefault()
    // 치는 동안 칸은 다시 그리지 않아 한글 조합과 초점이 끊기지 않는다.
    input.oninput=()=>change(next=>input.value.trim()?next.set('q',input.value):next.delete('q'),typingDelay)
    for(const button of host.querySelectorAll('.filter'))button.onclick=()=>change(next=>next.get('state')===button.value?next.delete('state'):next.set('state',button.value))
    at('.more').onclick=openConditions
    at('.chips').onclick=event=>{
      const button=event.target.closest('button')
      if(!button)return
      change(next=>drop(next,button.value,Number(button.dataset.tag)))
      at('.more').focus()
    }
    host.onclick=event=>{
      if(event.target.closest('.all')){
        input.value=''
        change(next=>{for(const name of [...next.keys()])next.delete(name)})
        input.focus()
      }
      if(event.target.closest('.choose')){
        // 이 단추는 조건을 고르면 사라지므로 창을 닫은 뒤의 초점은 [조건]에 둔다.
        at('.more').focus()
        openConditions()
      }
      // 답이 오면 [다시 시도]와 [… 보고 보기]가 사라지므로 초점을 찾기 칸으로 옮긴다.
      const again=event.target.closest('.retry')?update():event.target.closest('.readFilters')?saved.read():event.target.closest('.nextDay')?change(next=>next.set('day',event.target.value)):undefined
      again?.then(()=>{if(document.activeElement===document.body)input.focus({preventScroll:true})})
    }
    at('.pages').onclick=event=>{
      const button=event.target.closest('button')
      if(!button)return
      first+=button.value*pageSize
      show()
      host.scrollTo(0,0)
      // 끝에 닿아 막힌 단추는 초점을 잃는다.
      if(button.disabled)at('.pages button:enabled').focus()
    }
  }
  function drop(next,name,tag){
    if(name==='period')for(const part of ['period','day','from','to'])next.delete(part)
    else if(name==='tags'||name==='without'){
      const rest=ids(next,name).filter(id=>id!==tag)
      if(rest.length)next.set(name,rest.join())
      else next.delete(name)
      if(name==='tags'&&rest.length<2)next.delete('match')
    }else next.delete(name)
  }
  // 조건을 바꿔 주소에 남기고 첫 쪽부터 보인다. 다른 화면으로 옮기는 중이면 그 주소를 건드리지 않는다.
  function change(edit,delay=0){
    if(location.hash!==shownHash)return
    const next=hashQuery(),had=asked().size
    edit(next)
    first=0
    follow=false
    rewrite(next)
    const shown=update(delay)
    if(had&&!asked().size)check()
    return shown
  }
  // 조건을 풀면 가진 메일을 바로 다 보이고, 그것이 옛것인지는 뒤에서 확인한다. 확인하지 못해도 목록은 그대로 둔다.
  async function check(){
    const current=turn,place=host
    try{
      const answer=await ask([])
      if(current===turn&&place.isConnected&&outdated(answer))await readMessages()
    }catch{}
  }
  function rewrite(next){
    searched[kind]=next.size?'?'+next:''
    history.replaceState(null,'',location.hash.split('?')[0].replace(/^#?/,'#')+searched[kind])
    setShown(location.hash)
  }
  // 연 필터만 바꾸거나 닫는다. 조건은 그대로이므로 메일을 다시 찾지 않고 상세도 두며, 메일의 링크만 새 주소로 맞춘다.
  function point(value){
    if(location.hash!==shownHash||!host.isConnected)return
    const next=hashQuery()
    if(value)next.set('filter',value)
    else next.delete('filter')
    rewrite(next)
    show()
  }

  function update(delay=0){
    const next=asked(),whole=hashQuery(),current=++turn,place=host
    clearTimeout(timer)
    searched[kind]=whole.size?'?'+whole:''
    pending=next.size>0
    if(!pending){
      failure=undefined
      rereads=0
      show()
      settle(true)
      return Promise.resolve(true)
    }
    show()
    at('.results').setAttribute('aria-busy','true')
    timer=setTimeout(async()=>{
      const stale=()=>current!==turn||!place.isConnected
      let answer,problem
      try{
        answer=await ask(next)
        // 가진 자료가 옛것이면 새로 읽는다. 읽으면 다시 그리며 새로 묻는다. 그사이 연결이 또 바뀌어도 세 번까지만 읽는다.
        if(!stale()&&rereads<3&&outdated(answer)){
          rereads++
          await readMessages()
        }
      }catch(error){problem=error}
      if(stale()){
        if(current===turn)settle(false)
        return
      }
      pending=false
      rereads=0
      failure=problem
      if(!problem)view={...answer,asked:true}
      show()
      settle(true)
    },delay)
    return new Promise(resolve=>waiting.push(resolve))
  }

  // 지금 주소의 답이 아직이면 앞의 목록에서 고른 메일과 태그, 링크만 새로 맞춘다.
  function show(){
    const all=own(),known=new Map(all.map(m=>[m.id,m])),next=asked(),state=next.get('state'),asking=next.size>0,answered=!pending
    if(!asking)view={ids:[...known.keys()],conditions:{},counts:{'미등록':all.filter(m=>!registered(m)).length,'등록 완료':all.filter(registered).length}}
    saved.draw(at('.saved'),{asking,waiting:pending,failed:!!failure,conditions:asking&&answered&&!failure?view.conditions:undefined})
    const gate=asking?'':saved.gate()
    const refused=failure?.status===400,period=refused&&failure.answer?.period,shown=failure||gate?undefined:view,found=shown?.ids.map(id=>known.get(id)).filter(Boolean)||[]
    if(answered&&follow&&shown){
      const spot=found.findIndex(m=>m.id===opened)
      if(spot>=0)first=spot-spot%pageSize
      follow=false
    }
    first=Math.max(0,Math.min(first,Math.floor((found.length-1)/pageSize)*pageSize))
    // 메일이 없는 메일함에서도 다른 메일함의 필터는 열 수 있다.
    at('form').classList.toggle('bare',!all.length&&!asking&&!saved.isOpen()&&!gate)
    for(const button of host.querySelectorAll('.filter')){
      button.querySelector('b').textContent=shown?shown.counts[button.value]:''
      button.setAttribute('aria-pressed',button.value===state)
    }
    const chosen=['period','from','receipt','replied','untagged'].filter(name=>next.has(name)).length+ids(next,'tags').length+ids(next,'without').length
    // 기간을 셈하지 못한 것뿐이면 나머지 조건은 그대로 두고 기간만 고칠 수 있다.
    at('.more').disabled=refused&&!period
    at('.more b').textContent=chosen||''
    at('form .all').hidden=refused||!!gate||!asking&&!saved.isOpen()
    at('.chips').innerHTML=shown?chips(shown):''
    at('.total [role=status]').textContent=!shown?'':(shown.asked?`${all.length}통 가운데 ${found.length}통`:`${all.length}통`)+(shown.undated?` · 날짜가 없는 메일 ${shown.undated}통은 빠졌습니다.`:'')
    const pages=at('.pages')
    pages.hidden=found.length<=pageSize
    pages.querySelector('small').textContent=`${first+1}–${Math.min(first+pageSize,found.length)} / ${found.length}통`
    pages.querySelector('[value="-1"]').disabled=!first
    pages.querySelector('[value="1"]').disabled=first+pageSize>=found.length
    carry()

    const results=at('.results'),html=failure?failed(refused,period?.next):gate||(!shown?'<p class="empty">메일을 찾는 중입니다.</p>':
      found.slice(first,first+pageSize).map(item).join('')||(all.length?`<p class="empty">${noneText(shown.conditions)}</p>`:'<p>메일이 없습니다.</p>'))
    if(answered)results.removeAttribute('aria-busy')
    if(html===drawn)return
    const target=el=>el.getAttribute('href').split('?')[0],focused=results.contains(document.activeElement)&&document.activeElement.closest('.item'),kept=focused&&target(focused)
    results.innerHTML=drawn=html
    if(kept)[...results.querySelectorAll('.item')].find(el=>target(el)===kept)?.focus({preventScroll:true})
  }
  const failed=(refused,next)=>`<div class="refused"><p role="alert">${safe(failure.status?failure.message:'연결하지 못해 조건에 맞는 메일을 찾지 못했습니다.')}</p>
    ${next?`<button type="button" class="nextDay" value="${safe(next)}">${reportDay(next)} 보고 보기</button>`:''}
    ${refused?`<button type="button" class="all${next?' quiet':''}">모두 보기</button>`:'<button type="button" class="retry">다시 시도</button>'}</div>`
  function noneText({words,registered,direction,...rest}){
    const name=kind==='sent'?'보낸 메일':'메일',state=registered?'등록 완료':'미등록'
    if(Object.keys(rest).length)return `고른 조건에 맞는 ${josa(name,'이','가')} 없습니다.`
    return `${words?safe(having(words.trim())):''}${registered===undefined?josa(name,'이','가'):words?`${name} 가운데 '${josa(state,"'은","'는")}`:`'${state}'인 ${josa(name,'이','가')}`} 없습니다.`
  }
  // 고른 조건. 기간은 서버가 셈한 실제 구간을 함께 적는다.
  function chips({conditions:{period,receipt,replied,tags={}},period:range}){
    const chip=(name,text,label=text,tag='')=>`<span class="tag">${safe(text)}<button type="button" value="${name}" data-tag="${tag}" aria-label="${safe(label)} 조건 빼기">×</button></span>`
    const name=id=>'#'+(getTags().find(t=>t.id===id)?.name||id)
    return [
      period&&chip('period',periodText(period,range)),
      receipt&&chip('receipt',receipt==='cc'?'참조로만 수신':'직접 수신'),
      replied!==undefined&&chip('replied',replied?'회신 확인':'회신 미확인'),
      tags.none&&chip('untagged','태그 없음'),
      tags.any?.length>1&&'<small>하나 이상</small>',
      ...(tags.all||tags.any||[]).map(id=>chip('tags',name(id),name(id)+' 포함',id)),
      ...(tags.exclude||[]).map(id=>chip('without',name(id)+' 제외',name(id)+' 제외',id)),
    ].filter(Boolean).join('')
  }
  // 받은 메일과 보낸 메일을 오가도 조건을 가져간다. 받은 메일에만 쓰는 조건은 빼고, 돌아와도 되살리지 않는다.
  // 메일함도 필터의 조건이므로 다른 메일함으로 옮기면 연 필터를 닫는다.
  function carry(){
    for(const box of ['mail','sent']){
      const next=box===kind?hashQuery():asked()
      if(box==='sent')for(const name of receivedOnly)next.delete(name)
      document.querySelector(`.mailbar a[href^="#${box}"]`)?.setAttribute('href','#'+box+(next.size?'?'+next:''))
    }
  }

  // 조건을 한꺼번에 고르는 창. [적용]을 눌러야 바뀐다.
  function openConditions(){
    const now=hashQuery(),sent=kind==='sent',choice=new Map([...ids(now,'tags').map(id=>[id,'in']),...ids(now,'without').map(id=>[id,'out'])])
    const radios=(name,value,options)=>options.map(([option,text])=>`<label><input type="radio" name="${name}" value="${option}" ${option===value?'checked':''}>${text}</label>`).join('')
    const tags=getTags().filter(t=>t.active||t.count||choice.has(t.id))
    dialog.innerHTML=`<form><h2 id="filterHeading">${sent?'보낸 메일':'받은 메일'} 조건</h2>
      <fieldset><legend>기간</legend>${radios('period',now.has('day')?'day':now.has('from')?'range':now.get('period')||'',[['','전체'],['today','오늘'],['report','보고 업무일'],['day','보고일 지정'],['range','직접 지정']])}
        <div class="dates" data-period="day"><label>보고일<input type="date" name="day" min="1900-01-01" max="2999-12-31" value="${safe(now.get('day')||'')}" required></label></div>
        <div class="dates" data-period="range"><label>시작일<input type="date" name="from" min="1900-01-01" max="2999-12-31" value="${safe(now.get('from')||'')}" required></label>
          <label>종료일<input type="date" name="to" max="2999-12-31" value="${safe(now.get('to')||'')}" required></label></div>
        <small>보고 업무일과 보고일 지정은 직전 근무일 17시부터 보고일 17시 전까지입니다.</small></fieldset>
      ${sent?'':`<fieldset><legend>수신 구분</legend>${radios('receipt',now.get('receipt')||'',[['','전체'],['direct','직접 수신'],['cc','참조로만 수신']])}</fieldset>
      <fieldset><legend>회신 여부</legend>${radios('replied',now.get('replied')||'',[['','전체'],['yes','회신 확인'],['no','회신 미확인']])}</fieldset>`}
      <fieldset class="tagChoices"><legend>태그</legend><label><input type="checkbox" name="untagged" ${now.has('untagged')?'checked':''}>태그 없음</label>
        <div class="match">${radios('match',now.get('match')||'',[['','모두 포함'],['any','하나 이상 포함']])}</div>
        ${tags.length?`<input type="search" autocomplete="off" aria-label="태그 찾기" placeholder="태그 이름, 설명"><div class="choices">${tags.map(t=>`<div class="hit" data-tag="${t.id}">
          <div><b>#${safe(t.name)}${t.active?'':' · 사용 안 함'}</b>${t.description&&`<small>${safe(t.description)}</small>`}</div>
          <button type="button" value="in" aria-label="${safe(t.name)} 포함">포함</button><button type="button" value="out" aria-label="${safe(t.name)} 제외">제외</button></div>`).join('')}<small class="noTag" hidden>찾는 태그가 없습니다.</small></div>`:'<small>등록한 태그가 없습니다.</small>'}</fieldset>
      <div class="productActions"><button type="button">취소</button><button type="submit">적용</button></div></form>`
    const form=dialog.querySelector('form'),{day,from,to,untagged}=form.elements,find=form.querySelector('[type=search]'),rows=[...form.querySelectorAll('.hit')]
    function mark(){
      for(const box of form.querySelectorAll('.dates')){
        box.hidden=box.dataset.period!==form.elements.period.value
        for(const input of box.querySelectorAll('input'))input.disabled=box.hidden
      }
      to.min=from.value||'1900-01-01'
      for(const row of rows)for(const button of row.querySelectorAll('button'))button.setAttribute('aria-pressed',choice.get(Number(row.dataset.tag))===button.value)
      form.querySelector('.match').hidden=[...choice.values()].filter(way=>way==='in').length<2
    }
    form.onchange=event=>{
      if(event.target===untagged&&untagged.checked)choice.clear()
      mark()
    }
    form.onclick=event=>{
      const button=event.target.closest('.hit button')
      if(!button)return
      const tag=Number(button.parentElement.dataset.tag)
      if(choice.get(tag)===button.value)choice.delete(tag)
      else choice.set(tag,button.value)
      untagged.checked=false
      mark()
    }
    if(find){
      find.oninput=()=>{
        for(const row of rows)row.hidden=!hasWords(find.value.trim(),[row.querySelector('div').textContent])
        form.querySelector('.noTag').hidden=rows.some(row=>!row.hidden)
      }
      // 태그를 찾다 누른 Enter로 조건이 적용되지 않게 한다.
      find.onkeydown=event=>{if(event.key==='Enter')event.preventDefault()}
    }
    form.querySelector('.productActions [type=button]').onclick=()=>dialog.close()
    form.onsubmit=event=>{
      event.preventDefault()
      const pick=name=>form.elements[name]?.value,way=want=>[...choice].filter(([,given])=>given===want).map(([id])=>id).sort((a,b)=>a-b)
      const included=way('in'),excluded=way('out')
      dialog.close()
      change(next=>{
        for(const name of chosenNames)next.delete(name)
        const set=(name,value)=>{if(value)next.set(name,value)}
        if(pick('period')==='day'){
          set('period','report')
          set('day',day.value)
        }else if(pick('period')==='range'){
          set('from',from.value)
          set('to',to.value)
        }else set('period',pick('period'))
        set('receipt',pick('receipt'))
        set('replied',pick('replied'))
        set('tags',included.join())
        if(included.length>1)set('match',pick('match'))
        set('without',excluded.join())
        if(untagged.checked)set('untagged','1')
      })
    }
    mark()
    dialog.showModal()
  }
  return {draw}
}
