// 직원 메일함의 조건 단추와 그 아래에 뜨는 작은 창. 단추의 글은 주소의 조건에서 읽고, 고른 것은 change로 주소에 남긴다.
import {hashQuery} from '../common/navigation.js'
import {safe} from '../common/page.js'
import {hasWords} from '../common/search.js'

// 받은 메일에만 쓰는 것은 보낸 메일로 옮길 때 뺀다.
export const receivedOnly=['receipt','replied']
const names={period:'기간',tags:'태그',receipt:'수신 구분',state:'등록 여부',replied:'회신 여부'}
const options={
  period:[['','전체'],['today','오늘'],['report','보고 업무일'],['day','보고일 지정'],['range','직접 지정']],
  receipt:[['','전체'],['direct','직접 수신'],['cc','참조로만 수신']],
  state:[['','전체'],['미등록','미등록'],['등록 완료','등록 완료']],
  replied:[['','전체'],['yes','회신 확인'],['no','회신 미확인']],
}
const parts={period:['period','day','from','to'],tags:['tags','match','without','untagged']}
const split=(next,name)=>next.get(name)?.split(',')||[]

const thisYear=()=>new Date().toLocaleDateString('sv-SE',{timeZone:'Asia/Seoul'}).slice(0,4)
// 날짜로 읽을 수 없는 주소의 값은 적힌 대로 보인다. 까닭은 목록 자리에서 서버의 답으로 알린다.
function dayText(text,week=true){
  const [,year,month,day]=/^(\d{4})-(\d\d)-(\d\d)/.exec(text)||[]
  if(!year)return text||''
  return `${Number(month)}/${Number(day)}${week?`(${'일월화수목금토'[new Date(Date.UTC(year,month-1,day)).getUTCDay()]})`:''}`
}
// 고른 날짜는 나중에 다시 열어도 그날이므로 올해가 아니면 해도 적는다.
const dated=(day,week)=>(/^\d{4}-/.test(day)&&day.slice(0,4)!==thisYear()?day.slice(0,4)+'/':'')+dayText(day,week)
export const reportDay=day=>dated(day,true)
const momentText=text=>`${dayText(text)} ${text.slice(11,16)}`
// 서버가 셈한 실제 구간. 직접 고른 날짜는 단추의 글과 같으므로 적지 않는다.
export const rangeText=({kind},{from,to})=>kind==='today'?dayText(from):kind?`${momentText(from)} ~ ${momentText(to)}`:''

export function createConditions({panel,getTags,change}){
  let opener,pressed
  // 단추에 보일 짧은 글과 빠짐없이 적은 글. 고른 것이 없으면 빈 글이다.
  function chosen(name,next){
    if(name==='period'){
      const [day,from,to]=['day','from','to'].map(part=>next.get(part))
      const text=day?'보고일 '+reportDay(day):from||to?[...new Set([from,to])].map(part=>dated(part||'',false)).join(' ~ '):option(name,next.get('period'))
      return [text,text]
    }
    if(name!=='tags')return Array(2).fill(option(name,next.get(name)))
    if(next.has('untagged'))return ['태그 없음','태그 없음']
    const title=id=>'#'+(getTags().find(t=>t.id===Number(id))?.name||id)
    const included=split(next,'tags').map(title),excluded=split(next,'without').map(title)
    const all=[...included,...excluded.map(tag=>tag+' 제외')]
    return [all.length>1?`${all[0]} 외 ${all.length-1}`:all[0]||'',
      [included.length&&(next.get('match')==='any'?'하나 이상 ':'')+included.join(', '),excluded.length&&'제외 '+excluded.join(', ')].filter(Boolean).join(' · ')]
  }
  const option=(name,value)=>value?options[name].find(([given])=>given===value)?.[1]||value:''

  const html=kind=>Object.entries(names).filter(([name])=>kind!=='sent'||!receivedOnly.includes(name))
    .map(([name,text])=>`<button type="button" class="condition" value="${name}" aria-haspopup="dialog" aria-expanded="false">${text}</button>`).join('')
  // 바깥을 눌러 닫히는 창이라, 연 단추를 다시 누르면 먼저 닫힌 뒤에 click이 온다. 누르기 시작할 때 열려 있었는지 적어 두고 다시 열지 않는다.
  function listen(form){
    for(const button of form.querySelectorAll('.condition[value]')){
      button.onpointerdown=()=>{pressed=button===opener&&isOpen()}
      button.onclick=()=>{
        const again=pressed||button===opener&&isOpen()
        pressed=false
        if(again)panel.hidePopover()
        else open(button)
      }
    }
  }
  // 메일에서 눌러 고른 주소. 창이 없고, 누르면 빠진다.
  function drawAddress(form,address){
    let pick=form.querySelector('.addressPick')
    if(address===null)return pick?.remove()
    if(!pick){
      form.querySelector('.picks').insertAdjacentHTML('afterbegin','<button type="button" class="condition on addressPick"></button>')
      pick=form.querySelector('.addressPick')
    }
    pick.textContent='주소 '+address
    pick.title=address
    pick.setAttribute('aria-label',`주소 ${address} 빼기`)
  }
  function draw(form,{disabled,kind}){
    const next=hashQuery()
    drawAddress(form,next.get('addr'))
    for(const button of form.querySelectorAll('.condition[value]')){
      const name=button.value,[short,full]=chosen(name,next)
      button.textContent=short||names[name]
      button.classList.toggle('on',!!short)
      const barred=kind==='all'&&receivedOnly.includes(name)
      button.disabled=disabled||barred
      button.title=barred?'받은 메일에만 쓰는 조건이라 보낸 메일과 함께 볼 때는 고를 수 없습니다.':full
      if(full)button.setAttribute('aria-label',`${names[name]}: ${full}`)
      else button.removeAttribute('aria-label')
    }
  }

  const isOpen=()=>panel.matches(':popover-open')
  function open(button){
    if(isOpen())panel.hidePopover()
    opener=button
    const name=button.value,next=hashQuery()
    panel.setAttribute('aria-label',names[name])
    if(name==='tags')drawTags(next)
    else drawOptions(name,next)
    button.setAttribute('aria-expanded','true')
    // 닫으면 브라우저가 연 때의 초점으로 돌려준다.
    button.focus({preventScroll:true})
    panel.showPopover()
    place()
    panel.scrollTop=0
    ;(panel.querySelector('.options [aria-pressed=true]')||panel.querySelector('[type=search]')||panel.querySelector('button,input')).focus()
  }
  // 단추 바로 아래에 두고, 오른쪽 끝에서는 안쪽으로 당긴다. 페이지가 움직이면 함께 움직인다.
  function place(){
    const box=opener.getBoundingClientRect()
    panel.style.maxHeight=Math.max(220,innerHeight-box.bottom-16)+'px'
    panel.style.left=scrollX+Math.max(8,Math.min(box.left,document.documentElement.clientWidth-panel.offsetWidth-8))+'px'
    panel.style.top=scrollY+box.bottom+4+'px'
  }
  addEventListener('resize',()=>{if(isOpen())place()})
  panel.addEventListener('beforetoggle',event=>{if(event.newState==='closed')opener.setAttribute('aria-expanded','false')})
  // 바깥의 빈 곳을 눌러 닫았으면 초점을 연 단추로 돌려준다. 다른 칸을 눌렀으면 그대로 둔다.
  panel.addEventListener('toggle',event=>{if(event.newState==='closed'&&document.activeElement===document.body)opener.focus({preventScroll:true})})
  panel.onkeydown=event=>{
    const list=[...panel.querySelectorAll('.options button')],at=list.indexOf(document.activeElement),step={ArrowDown:1,ArrowUp:-1}[event.key]
    if(at<0||!step)return
    event.preventDefault()
    list[(at+step+list.length)%list.length].focus()
  }
  // 고른 값을 주소에 남기고 닫는다. 이 조건의 이름만 새로 적고 나머지 조건은 그대로 둔다.
  function apply(name,values){
    panel.hidePopover()
    opener.focus({preventScroll:true})
    change(next=>{
      for(const part of parts[name]||[name])next.delete(part)
      for(const [part,value] of Object.entries(values))if(value)next.set(part,value)
    })
  }

  // 고르면 바로 적용한다. 날짜를 적는 것만 [적용]을 누른다.
  function drawOptions(name,next){
    const [day,from,to]=['day','from','to'].map(part=>next.get(part)||'')
    const now=name!=='period'?next.get(name)||'':day?'day':from||to?'range':next.get('period')||''
    const date=(part,text,value,min='')=>`<label>${text}<input type="date" name="${part}" min="${safe(min||'1900-01-01')}" max="2999-12-31" value="${safe(value)}" required></label>`
    panel.innerHTML=`<div class="options" role="group" aria-label="${names[name]}">${options[name].map(([value,text])=>`<button type="button" value="${value}">${text}</button>`).join('')}</div>
      ${name!=='period'?'':`<form data-period="day">${date('day','보고일',day)}<button>적용</button></form>
      <form data-period="range">${date('from','시작일',from)}${date('to','종료일',to,from)}<button>적용</button></form>
      <small>보고 업무일과 보고일 지정은 직전 근무일 17시부터 보고일 17시 전까지입니다.</small>`}`
    const forms=[...panel.querySelectorAll('form')]
    function mark(value){
      for(const button of panel.querySelectorAll('.options button'))button.setAttribute('aria-pressed',button.value===value)
      for(const form of forms)form.hidden=form.dataset.period!==value
      return forms.find(form=>!form.hidden)
    }
    mark(now)
    panel.querySelector('.options').onclick=event=>{
      const button=event.target.closest('button')
      if(!button)return
      const form=mark(button.value)
      if(!form)return apply(name,{[name]:button.value})
      place()
      form.querySelector('input').focus()
    }
    for(const form of forms){
      const {from,to}=form.elements
      if(from)from.onchange=()=>{to.min=from.value||'1900-01-01'}
      form.onsubmit=event=>{
        event.preventDefault()
        apply(name,{...form.dataset.period==='day'&&{period:'report'},...Object.fromEntries(new FormData(form))})
      }
    }
  }

  // 태그의 포함과 제외. [적용]을 눌러야 바뀐다.
  function drawTags(now){
    const choice=new Map([...split(now,'tags').map(id=>[Number(id),'in']),...split(now,'without').map(id=>[Number(id),'out'])])
    const tags=getTags().filter(t=>t.active||t.count||choice.has(t.id)),any=now.get('match')==='any'
    panel.innerHTML=`<form class="tagChoices"><label><input type="checkbox" name="untagged" ${now.has('untagged')?'checked':''}>태그 없음</label>
      <div class="match">${[['','모두 포함'],['any','하나 이상 포함']].map(([value,text])=>`<label><input type="radio" name="match" value="${value}" ${any===!!value?'checked':''}>${text}</label>`).join('')}</div>
      ${tags.length?`<input type="search" autocomplete="off" aria-label="태그 찾기" placeholder="태그 이름, 설명"><div class="choices">${tags.map(t=>`<div class="hit" data-tag="${t.id}">
        <div><b>#${safe(t.name)}${t.active?'':' · 사용 안 함'}</b>${t.description&&`<small>${safe(t.description)}</small>`}</div>
        <button type="button" value="in" aria-label="${safe(t.name)} 포함">포함</button><button type="button" value="out" aria-label="${safe(t.name)} 제외">제외</button></div>`).join('')}<small class="noTag" hidden>찾는 태그가 없습니다.</small></div>`:'<small>등록한 태그가 없습니다.</small>'}
      <div class="apply"><button>적용</button></div></form>`
    const form=panel.querySelector('form'),{untagged}=form.elements,find=form.querySelector('[type=search]'),rows=[...form.querySelectorAll('.hit')]
    const way=want=>[...choice].filter(([,given])=>given===want).map(([id])=>id).sort((a,b)=>a-b)
    function mark(){
      for(const row of rows)for(const button of row.querySelectorAll('button'))button.setAttribute('aria-pressed',choice.get(Number(row.dataset.tag))===button.value)
      form.querySelector('.match').hidden=way('in').length<2
    }
    untagged.onchange=()=>{
      if(untagged.checked)choice.clear()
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
    form.onsubmit=event=>{
      event.preventDefault()
      const included=way('in')
      apply('tags',{tags:included.join(),match:included.length>1&&form.elements.match.value,without:way('out').join(),untagged:untagged.checked&&'1'})
    }
    mark()
  }
  return {html,listen,draw,open}
}
