// 메일 상세의 대화. 연 메일 한 통을 먼저 보이고, 답장으로 이어진 메일은 뒤에 읽어 접힌 채로 앞뒤에 넣는다.
import {route} from '../common/navigation.js'
import {focusText,safe,shortTime} from '../common/page.js'
import {searched} from '../common/search.js'

// 지금 그린 대화. 같은 메일을 다시 그리면 펼친 것(open), 읽은 원문(letters), 이어진 메일(found)을 이어 쓴다.
let now
// 고른 차례는 다른 메일을 열어도 남는다.
let newest=false

// 받은 메일과 보낸 메일을 함께 보는 중이면 그 목록에 남는다. 같은 메일함의 메일은 지금 조건을 두고, 다른 메일함의 메일은 그 메일함으로 옮길 때처럼 받은 메일에만 쓰는 조건을 뺀 주소로 연다.
export function address({id,sent}){
  const here=route()[0]||'mail',box=here==='all'?here:sent?'sent':'mail'
  const other=document.querySelector(`.mailbar a[href^="#${box}"]`)?.getAttribute('href').split('?').slice(1).join('?')
  return `#${box}/${id}${box===here?searched[box]||'':other?'?'+other:''}`
}

// item은 연 메일, letter는 그 원문이다. 읽지 못했으면 letter 없이 까닭(error)과, 다시 읽은 원문을 받을 함수(whole)를 준다.
// key는 메일함과 메일의 번호, stamp는 메일 목록이 바뀐 것을 아는 값, html은 원문을 그리는 함수다.
// load와 find는 메일 한 통과 대화를 읽고, read는 읽음이 된 메일을 목록에 알린다.
// whole은 원문 없이 그렸을 때 한 번만 부른다. 원문으로 그린 화면은 부른 쪽이 나머지를 이미 채웠다.
export function showThread(host,{key,item,letter,error,whole,stamp,html,load,find,read}){
  const same=now?.key===key
  now={key,host,item,whole:letter?undefined:whole,stamp,html,load,find,read,lines:new Map(),
    open:same?now.open:new Set([item.id]),letters:same?now.letters:new Map(),problems:same?now.problems:new Map(),found:same?now.found:undefined,stamped:same?now.stamped:undefined}
  now.letters.delete(item.id)
  now.problems.delete(item.id)
  if(letter)now.letters.set(item.id,letter)
  else now.problems.set(item.id,problemOf(error))
  host.innerHTML=`<div class="threadHead" hidden><h3></h3><button type="button" class="quiet order"></button></div>
    <small class="more" hidden>메일이 많아 200통만 보입니다.</small><div class="threadProblem" role="alert" hidden></div><div class="turns"></div>`
  host.querySelector('.turns').append(line(item))
  host.querySelector('.order').onclick=()=>{
    newest=!newest
    arrange()
  }
  host.onclick=event=>{
    const link=event.target.closest('.turnTitle')
    // 주소의 조건은 상세를 다시 그리지 않고 바뀐다. 누를 때의 조건으로 맞춘다.
    if(link)link.href=address(now.found.messages.find(m=>m.id===Number(link.closest('.turn').dataset.mail)))
  }
  arrange()
  checkThread()
}
// 메일 목록에 새 메일이 생겼으면 대화를 새로 읽는다.
export function checkThread(){
  if(now?.host.isConnected&&now.stamped!==now.stamp())connect()
}
const problemOf=error=>error.status?error.message:'메일을 불러오지 못했습니다. 서버 연결을 확인해 주세요.'
async function connect(){
  const {key,find}=now,stamped=now.stamped=now.stamp()
  let found
  try{found=await find()}catch{}
  // 다른 메일로 옮겼거나 그사이 메일이 더 와 새로 읽고 있으면 버린다.
  if(now.key!==key||now.stamped!==stamped)return
  const problem=now.host.querySelector('.threadProblem'),retried=problem.contains(document.activeElement)
  problem.hidden=!!found
  problem.innerHTML=found?'':'대화를 불러오지 못했습니다. <button type="button" class="quiet">다시 시도</button>'
  if(!found){
    now.stamped=undefined
    problem.querySelector('button').onclick=connect
    if(retried)problem.querySelector('button').focus({preventScroll:true})
    return
  }
  now.found=found
  arrange()
  if(retried)now.host.querySelector('.order').focus({preventScroll:true})
}
// 연 메일의 줄은 옮기지 않고 다른 메일을 그 앞뒤에 넣는다. 읽던 자리와 골라 둔 글자가 남는다.
function arrange(){
  const {host,item,found,lines}=now,list=found?.messages||[item],many=list.length>1,main=line(item),panel=host.closest('.detail')
  // 대화가 되면 연 메일에도 머리 줄이 생기므로 본문의 자리를 잰다.
  const mark=main.querySelector('.turnBody').firstElementChild||main,focused=document.activeElement,top=mark.getBoundingClientRect().top
  host.classList.toggle('alone',!many)
  host.querySelector('.threadHead').hidden=!many
  host.querySelector('h3').textContent=`메일 스레드 ${list.length}`
  host.querySelector('.more').hidden=!found?.more
  const order=host.querySelector('.order')
  order.textContent='시간순 '+(newest?'↓':'↑')
  order.title=newest?'최근 메일이 위에 있습니다.':'오래된 메일이 위에 있습니다.'
  const shown=newest?[...list].reverse():list,at=shown.findIndex(m=>m.id===item.id)
  for(const [id,el] of lines)if(!shown.some(m=>m.id===id)){
    el.remove()
    lines.delete(id)
  }
  main.before(...shown.slice(0,at).map(line))
  main.after(...shown.slice(at+1).map(line))
  // 맨 위를 보고 있었으면 제목이 보이는 그대로 두고, 내려 읽던 중이면 연 메일의 자리를 지킨다.
  if(panel?.scrollTop)panel.scrollTop+=mark.getBoundingClientRect().top-top
  if(focused!==document.activeElement&&host.contains(focused))focused.focus({preventScroll:true})
}
function line(m){
  if(now.lines.has(m.id))return now.lines.get(m.id)
  const el=document.createElement('div'),name=m.sent?'보낸 메일':'받은 메일'
  el.className='turn'
  el.dataset.mail=m.id
  el.innerHTML=`<div class="turnHead"><button type="button" class="quiet toggle" aria-label="${safe(`${name} · ${m.title}`)}">${name}</button>
    ${m.id===now.item.id?'':`${m.sent||m.is_read?'':'<small class="dot" title="안 읽음">안 읽음</small>'}<a class="turnTitle" href="${safe(address(m))}">${safe(m.title)}</a>`}
    ${m.attached?'<i role="img" aria-label="첨부" title="첨부">📎</i>':''}<time title="${safe(m.time||'')}">${safe(shortTime(m.time))}</time></div><div class="turnBody"></div>`
  now.lines.set(m.id,el)
  el.querySelector('.toggle').onclick=()=>{
    if(now.open.delete(m.id))return drawLetter(m)
    now.open.add(m.id)
    openLetter(m)
  }
  drawLetter(m)
  if(now.open.has(m.id)&&!now.letters.has(m.id)&&!now.problems.has(m.id))openLetter(m)
  return el
}
function drawLetter(m){
  const {open,letters,problems,html}=now,el=now.lines.get(m.id),host=el.querySelector('.turnBody'),shown=open.has(m.id)
  el.querySelector('.toggle').setAttribute('aria-expanded',shown)
  // 다시 읽는 동안 칸이 줄어 맨 아래를 보던 자리가 밀리지 않게 높이를 둔다.
  host.style.minHeight=shown&&!letters.has(m.id)&&!problems.has(m.id)?host.offsetHeight+'px':''
  if(!shown)return host.replaceChildren()
  if(letters.has(m.id))return host.innerHTML=html(letters.get(m.id))
  if(!problems.has(m.id))return host.innerHTML='<p role="status">불러오는 중입니다.</p>'
  host.innerHTML=`<p role="alert">${safe(problems.get(m.id))}</p><button type="button" class="quiet">다시 시도</button>`
  // 누른 단추는 사라진다. 한 통뿐이면 접는 단추가 보이지 않으므로 원문의 자리로 초점을 옮긴다.
  host.querySelector('button').onclick=()=>{
    openLetter(m)
    if(now.host.matches('.alone'))focusText(host)
    else el.querySelector('.toggle').focus({preventScroll:true})
  }
}
// 한 번 읽은 원문은 바뀌지 않으므로 접었다 펼칠 때 다시 읽지 않는다.
async function openLetter(m){
  const {letters,problems,read}=now,still=()=>now.letters===letters&&now.lines.has(m.id)
  problems.delete(m.id)
  drawLetter(m)
  if(letters.has(m.id))return
  let letter,problem
  try{letter=await now.load(m.id)}catch(error){problem=problemOf(error)}
  // 기다리는 사이 다시 그린 화면이나 다른 재시도가 원문을 먼저 받았으면 늦은 답은 버린다.
  if(letters.has(m.id))return
  if(letter)letters.set(m.id,letter)
  else problems.set(m.id,problem)
  if(!still())return
  drawLetter(m)
  if(m.id===now.item.id&&letters.has(m.id)){
    now.whole?.(letters.get(m.id))
    now.whole=undefined
  }
  if(!letters.has(m.id)||m.sent||m.is_read)return
  // 펼친 받은 메일은 서버가 읽은 것으로 표시했다.
  m.is_read=true
  now.lines.get(m.id).querySelector('.dot')?.remove()
  read(m.id)
}
