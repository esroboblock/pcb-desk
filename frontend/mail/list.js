// 직원 메일함의 목록. 어느 메일이 맞는지는 서버가 정하고, 여기서는 조건을 주소에 남기고 맞는 메일을 나누어 보인다.
import {requestJSON} from '../common/api.js'
import {hashQuery,route,setShown,shownHash} from '../common/navigation.js'
import {dated,remember,remembered,safe,shortTime} from '../common/page.js'
import {having,josa,searched} from '../common/search.js'
import {createConditions,rangeText,receivedOnly,reportDay} from './conditions.js'
import {createSavedFilters} from './filters.js'

const pageSize=50,typingDelay=150,states=['미등록','등록 완료']

// 이어진 업무가 하나라도 있으면 등록 완료다. 취소한 업무도 센다. 서버의 조회와 같은 규칙이다.
export const registered=m=>m.works.length>0
// 새것부터. 시각이 같거나 없으면 번호로 가르고, 시각이 없는 옛 메일은 가장 오래된 것으로 본다.
const newestFirst=list=>list.map(m=>[dated(m.time)?m.time:'',m]).sort(([a,m],[b,n])=>a<b?1:a>b?-1:n.id-m.id).map(([,m])=>m)

// 목록과 상세 사이의 막대. 목록의 너비(%)를 끌거나 화살표로 바꾸고, 두 번 누르면 처음으로 돌아간다. 고른 값은 이 브라우저에 남는다.
const [narrowest,half,widest]=[28,50,65]
function listenDivider(bar){
  const box=bar.parentElement
  let width,held
  const valid=value=>value>=narrowest&&value<=widest
  function draw(value){
    width=Math.round(Math.min(widest,Math.max(narrowest,value))*10)/10
    box.style.setProperty('--list',width)
    bar.setAttribute('aria-valuenow',Math.round(width))
  }
  const choose=value=>{draw(value);remember('mail.width',width)}
  const kept=Number(remembered('mail.width'))
  bar.setAttribute('aria-valuemin',narrowest)
  bar.setAttribute('aria-valuemax',widest)
  draw(valid(kept)?kept:half)
  bar.onkeydown=event=>{
    const next={ArrowLeft:width-2,ArrowRight:width+2,Home:narrowest,End:widest}[event.key]
    // Alt와 화살표는 브라우저의 뒤로 가기다.
    if(next===undefined||event.altKey||event.ctrlKey||event.metaKey)return
    event.preventDefault()
    choose(next)
  }
  bar.ondblclick=()=>choose(half)
  bar.onpointerdown=event=>{
    if(event.button)return
    held={x:event.clientX,width,moved:false}
    bar.setPointerCapture(event.pointerId)
  }
  bar.onpointermove=event=>{
    if(!held)return
    held.moved=true
    draw(held.width+(event.clientX-held.x)/(box.clientWidth-bar.offsetWidth)*100)
  }
  bar.onlostpointercapture=()=>{
    if(held?.moved)remember('mail.width',width)
    held=undefined
  }
}

export function createMailList({nav,panel,savedDialog,getTags,getMessages,getWorks,readMessages,tagsOf,orderNo}){
  // form은 목록 위의 조건 줄, host는 지금 그린 목록의 자리, view는 마지막으로 보인 답이다. 새 답을 기다리는 동안에는 view를 그대로 보인다.
  let form,host,kind,view,failure,drawn,first=0,opened,follow
  // last는 마지막으로 본 메일의 주소, left는 메일 화면을 떠날 때 그 주소와 보던 자리, back은 돌아와서 아직 되돌리지 않은 자리다.
  let last,left,back
  // pending은 지금 주소의 답을 기다리는 중이라는 뜻이다. unsettled는 새로 읽어도 끝내 어긋나 받지 않은 답의 조건이다.
  let unsettled,turn=0,timer,pending=false,rereads=0,waiting=[]
  const saved=createSavedFilters({dialog:savedDialog,point,redraw:()=>show()}),conditions=createConditions({panel,getTags,change})
  const at=selector=>host.querySelector(selector)
  // 지금 메일함의 메일을 고른 차례로. 메일을 새로 읽거나 메일함, 차례를 바꿨을 때만 다시 줄을 세운다.
  let oldest=remembered('mail.order')==='oldest',ordered={}
  function own(){
    const from=getMessages()
    if(ordered.from!==from||ordered.kind!==kind||ordered.oldest!==oldest){
      const list=newestFirst(from.filter(m=>kind==='all'||m.sent===(kind==='sent')))
      ordered={from,kind,oldest,list:oldest?list.reverse():list}
    }
    return ordered.list
  }
  // 주소의 조건. 연 필터(filter)와 온 메일함(origin)은 조건이 아니므로 서버에 보내지 않는다.
  const asked=()=>{
    const next=hashQuery()
    next.delete('filter')
    next.delete('origin')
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
  function draw(place,box,id){
    if(place.list!==host){
      ({form,list:host}=place)
      view=failure=unsettled=drawn=opened=undefined
      first=0
      back=left?.address===address()?left:undefined
      build(box,place.savedName)
      listenDivider(host.parentElement.querySelector('.divider'))
    }
    kind=box
    if(id!==opened){
      opened=id
      follow=!!id&&!back
    }
    const now=hashQuery(),value=now.get('filter'),newest=saved.follow(value)
    if(newest!==value){
      now.set('filter',newest)
      rewrite(now)
    }
    const words=now.get('q')||'',input=form.querySelector('input')
    if(input.value!==words)input.value=words
    return update()
  }
  const address=()=>location.hash||'#mail'
  // 화면을 옮기거나 다시 그리기 전에 부른다. 답장을 쓰다 돌아오면 원문을 읽던 자리로 간다.
  function leave(){
    if(!host?.isConnected||!last)return
    const detail=host.parentElement.querySelector('.detail'),read=(shownHash||'#mail')===last&&detail.querySelector('.mailTitle')
    left={address:last,first:back?back.first:first,top:back?back.top:host.scrollTop,detail:read?detail.scrollTop:left?.address===last?left.detail:0}
  }
  // 상세를 다 그린 뒤 읽던 자리로 돌려놓는다. 바로 앞에 보던 메일일 때만이다.
  function returnTo(){
    if(host?.isConnected&&left?.address===address())host.parentElement.querySelector('.detail').scrollTop=left.detail
  }
  // landing은 온 메일함으로 돌아가는 주소다. 누른 단추가 사라지므로 그 화면을 만들며 초점을 찾기 칸에 둔다.
  let places,landing
  function build(box,name){
    form.innerHTML=`<input type="search" autocomplete="off" aria-label="${box==='sent'?'보낸 메일':'메일'} 찾기" placeholder="${{sent:'받는 사람',all:'보낸 사람, 받는 사람'}[box]||'보낸 사람'}, 고객사, 제목, 본문, 태그"><button>검색</button>
      <div class="picks">${conditions.html(box)}</div><div class="ends"><button type="button" class="all">초기화</button><button type="button" class="keep">조건 저장</button></div>
      <div class="saved"></div>`
    host.innerHTML=`<div class="listHead"><div class="tabs" role="group" aria-label="등록 여부">${['',...states].map(s=>`<button type="button" class="filter" value="${s}">${s||'전체'} <b></b></button>`).join('')}</div>
      <select aria-label="정렬"><option value="">최신순</option><option value="oldest">오래된순</option></select>
      <div class="total"><small role="status"></small></div></div>
      <div class="results"></div>
      <div class="pages" hidden><button type="button" value="-1">이전</button><small></small><button type="button" value="1">다음</button></div>`
    places={name,keep:form.querySelector('.keep'),line:form.querySelector('.saved')}
    const input=form.querySelector('input')
    // 치는 동안 찾던 것을 기다리지 않고 지금 조건으로 바로 묻는다.
    form.onsubmit=event=>{
      event.preventDefault()
      if(location.hash===shownHash)update()
    }
    // 치는 동안 칸은 다시 그리지 않아 한글 조합과 초점이 끊기지 않는다.
    input.oninput=()=>change(next=>input.value.trim()?next.set('q',input.value):next.delete('q'),typingDelay)
    conditions.listen(form)
    for(const button of host.querySelectorAll('.filter'))button.onclick=()=>change(next=>button.value?next.set('state',button.value):next.delete('state'))
    const order=at('select')
    order.value=oldest?'oldest':''
    order.onchange=()=>{
      oldest=!!order.value
      remember('mail.order',order.value)
      first=0
      show()
      host.scrollTo(0,0)
    }
    if(landing===location.hash)input.focus({preventScroll:true})
    landing=undefined
    // 받은 메일과 보낸 메일을 함께 보는 것은 주소로 찾을 때뿐이다. 주소를 빼거나 모두 풀면 온 메일함으로 돌아가고, 모르면 받은 메일이다.
    const leaveBoth=next=>{location.hash=landing=(hashQuery().get('origin')==='sent'?'#sent':'#mail')+(next.size?'?'+next:'')}
    form.onclick=host.onclick=event=>{
      if(event.target.closest('.addressPick')){
        const next=asked()
        next.delete('addr')
        if(kind==='all')return leaveBoth(next)
        change(next=>next.delete('addr'))
        input.focus()
      }
      if(event.target.closest('.all')&&kind==='all')return leaveBoth(new URLSearchParams())
      if(event.target.closest('.all')){
        input.value=''
        change(next=>{for(const name of [...next.keys()])next.delete(name)})
        input.focus()
      }
      if(event.target.closest('.choose'))conditions.open(form.querySelector('.condition'))
      // 답이 오면 [다시 시도], [다시 불러오기], [… 보고 보기]가 사라지므로 초점을 찾기 칸으로 옮긴다.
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
  // 조건을 바꿔 주소에 남기고 첫 쪽부터 보인다. 다른 화면으로 옮기는 중이면 그 주소를 건드리지 않는다.
  function change(edit,delay=0){
    if(location.hash!==shownHash)return
    const next=hashQuery(),had=asked().size
    edit(next)
    first=0
    follow=false
    back=undefined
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
      failure=unsettled=undefined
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
        // 가진 자료가 옛것이면 새로 읽는다. 읽으면 다시 그리며 새로 묻는다. 그사이 또 바뀌어도 세 번까지만 읽고, 그래도 어긋나면 알린다.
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
      // 끝내 어긋난 답은 때가 다른 자료와 섞이므로 받지 않는다. 앞의 목록도 새로 읽은 메일과 섞이므로 수와 함께 비운다.
      unsettled=!problem&&outdated(answer)?answer.conditions:undefined
      if(!problem)view=unsettled?undefined:{...answer,asked:true}
      const box=host.getBoundingClientRect(),seen=box.bottom>0&&box.top<innerHeight
      show()
      // 목록을 내려 읽던 중이면 안내가 화면 위로 벗어난다. 목록이 보이지 않게 상세를 읽던 중이면 페이지를 끌어올리지 않는다.
      if(unsettled&&seen)at('.retry')?.parentElement.scrollIntoView({block:'nearest'})
      settle(true)
    },delay)
    return new Promise(resolve=>waiting.push(resolve))
  }

  // 지금 주소의 답이 아직이면 앞의 목록에서 고른 메일과 태그, 링크만 새로 맞춘다.
  function show(){
    const all=own(),next=asked(),state=next.get('state')||'',asking=next.size>0,answered=!pending
    if(!asking)view={ids:all.map(m=>m.id),conditions:{},counts:{'미등록':all.filter(m=>!registered(m)).length,'등록 완료':all.filter(registered).length}}
    saved.draw(places,{asking,waiting:pending,failed:!!failure,conditions:asking&&answered&&!failure?unsettled||view.conditions:undefined})
    const gate=asking?'':saved.gate()
    const refused=failure?.status===400,period=refused&&failure.answer?.period,shown=failure||gate?undefined:view,wanted=new Set(shown?.ids),found=all.filter(m=>wanted.has(m.id))
    if(answered&&back&&shown)first=back.first
    if(answered&&follow&&shown){
      const spot=found.findIndex(m=>m.id===opened)
      if(spot>=0)first=spot-spot%pageSize
      follow=false
    }
    if(shown)first=Math.max(0,Math.min(first,Math.floor((found.length-1)/pageSize)*pageSize))
    // 메일이 없는 메일함에서도 다른 메일함의 필터는 열 수 있다.
    const bare=!all.length&&!asking&&!saved.isOpen()&&!gate
    form.hidden=at('.listHead').hidden=bare
    for(const button of host.querySelectorAll('.filter')){
      button.querySelector('b').textContent=!shown?'':button.value?shown.counts[button.value]:states.reduce((sum,s)=>sum+shown.counts[s],0)
      button.setAttribute('aria-pressed',button.value===state)
    }
    // 기간을 셈하지 못한 것뿐이면 나머지 조건은 그대로 두고 기간만 고칠 수 있다.
    conditions.draw(form,{disabled:refused&&!period,kind})
    form.querySelector('.all').disabled=kind!=='all'&&!asking&&!saved.isOpen()&&!gate
    at('.total [role=status]').textContent=!shown?.asked?'':[`${all.length}통 가운데 ${found.length}통`,
      shown.period&&rangeText(shown.conditions.period,shown.period),shown.undated&&`날짜가 없는 메일 ${shown.undated}통은 빠졌습니다.`].filter(Boolean).join(' · ')
    const pages=at('.pages')
    pages.hidden=found.length<=pageSize
    pages.querySelector('small').textContent=`${first+1}–${Math.min(first+pageSize,found.length)} / ${found.length}통`
    pages.querySelector('[value="-1"]').disabled=!first
    pages.querySelector('[value="1"]').disabled=first+pageSize>=found.length
    carry()

    const results=at('.results'),html=failure?failed(refused,period?.next):gate||(!shown?unsettled?again:'<p class="empty">메일을 찾는 중입니다.</p>':
      found.slice(first,first+pageSize).map(row).join('')||(all.length?`<p class="empty">${noneText(shown.conditions)}</p>`:'<p>메일이 없습니다.</p>'))
    if(answered)results.removeAttribute('aria-busy')
    if(html===drawn)return
    const target=el=>el.getAttribute('href').split('?')[0],focused=results.contains(document.activeElement)&&document.activeElement.closest('.item'),kept=focused&&target(focused)
    results.innerHTML=drawn=html
    if(kept)([...results.querySelectorAll('.item')].find(el=>target(el)===kept)||results.querySelector('.retry'))?.focus({preventScroll:true})
    if(answered&&back&&shown){
      host.scrollTop=back.top
      back=undefined
    }
  }
  // 한 줄에 두 단. 윗단은 누구의 무슨 메일이 언제 왔는지, 아랫단은 태그와 이어진 업무의 번호다. 줄이 이미 링크라 번호는 글자로만 보인다.
  function row(m){
    const customers=[...new Set([m.company,...m.works.map(w=>w.customer.name)].filter(Boolean))].join(', ')
    const [who,whole]=m.sent?[m.recipients[0]+(m.recipients.length>1?` 외 ${m.recipients.length-1}`:''),m.recipients.join(', ')]:
      [customers||m.sender||m.sender_address||'',[customers,m.sender,m.sender_address].filter(Boolean).join(' · ')]
    const unread=!m.sent&&!m.is_read&&m.id!==opened,works=m.works.map(w=>w.kind==='order'?orderNo(w):w.number||("초안 #"+w.id)).join(', ')
    return `<a class="item mail ${unread?'unread':''} ${m.id===opened?'active':''}" href="#${kind}/${m.id}${searched[kind]}">
      ${unread?'<small class="dot" title="안 읽음">안 읽음</small>':''}<b class="who" title="${safe(whole)}">${safe(who)}</b>
      <div class="headline"><b title="${safe(m.title)}">${safe(m.title)}</b>${m.attached?'<i role="img" aria-label="첨부" title="첨부">📎</i>':''}</div>
      <time title="${safe(m.time||'')}">${safe(shortTime(m.time))}</time>
      <div class="marks"><div>${tagsOf(m.id)}</div><small class="works">${safe(works||'—')}</small>${kind==='all'?`<small>${m.sent?'보낸 메일':'받은 메일'}</small>`:''}</div></a>`
  }
  const again='<div class="refused"><p role="alert">목록이 계속 바뀌어 최신 상태로 맞추지 못했습니다.</p><button type="button" class="retry">다시 불러오기</button></div>'
  const failed=(refused,next)=>`<div class="refused"><p role="alert">${safe(failure.status?failure.message:'연결하지 못해 조건에 맞는 메일을 찾지 못했습니다.')}</p>
    ${next?`<button type="button" class="nextDay" value="${safe(next)}">${reportDay(next)} 보고 보기</button>`:''}
    ${refused?`<button type="button" class="all${next?' quiet':''}">모두 보기</button>`:'<button type="button" class="retry">다시 시도</button>'}</div>`
  function noneText({words,registered,direction,...rest}){
    const name=kind==='sent'?'보낸 메일':'메일',state=registered?'등록 완료':'미등록'
    if(Object.keys(rest).length)return `고른 조건에 맞는 ${josa(name,'이','가')} 없습니다.`
    return `${words?safe(having(words.trim())):''}${registered===undefined?josa(name,'이','가'):words?`${name} 가운데 '${josa(state,"'은","'는")}`:`'${state}'인 ${josa(name,'이','가')}`} 없습니다.`
  }
  // 받은 메일과 보낸 메일을 오가도 조건을 가져간다. 받은 메일에만 쓰는 조건은 빼고, 돌아와도 되살리지 않는다.
  // 메일함도 필터의 조건이므로 다른 메일함으로 옮기면 연 필터를 닫는다.
  // 위쪽 메뉴의 [받은 메일]은 마지막으로 본 메일의 주소로 온다. 쓰던 답장과 새 메일은 넣지 않는다.
  function carry(){
    if(['','mail','sent','all'].includes(route()[0]))nav.setAttribute('href',last=address())
    for(const box of ['mail','sent']){
      const next=box===kind?hashQuery():asked()
      if(box==='sent')for(const name of receivedOnly)next.delete(name)
      document.querySelector(`.mailbar a[href^="#${box}"]`)?.setAttribute('href','#'+box+(next.size?'?'+next:''))
    }
  }
  // 읽음만 바뀌었을 때 줄을 다시 그린다. 다시 묻지 않는다.
  const drawRows=()=>{if(host?.isConnected)show()}
  return {draw,drawRows,leave,returnTo}
}
