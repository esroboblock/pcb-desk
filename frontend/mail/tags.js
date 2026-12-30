// 메일의 태그. 메일 목록과 상세의 태그, 고르는 창, 태그 관리 화면. 직원 화면에만 있다.
import {reason} from '../common/api.js'
import {route} from '../common/navigation.js'
import {can,safe} from '../common/page.js'
import {hasWords,having} from '../common/search.js'
import {announceTags,mailbar,origin,redrawList} from './view.js'

export function createMailTags({host,dialog,readMessages,tell}){
  let tags=[],attached={}
  const get=id=>tags.find(t=>t.id===id)
  const tagsOn=mid=>attached[mid]?tags.filter(t=>attached[mid].includes(t.id)):[]
  const tagHtml=t=>`<span class="tag ${t.active?'':'inactive'}" data-tag="${t.id}">#${safe(t.name)}${t.active?'':' · 사용 안 함'}</span>`
  // 메일 목록의 한 줄에 넣을 태그. 태그가 없으면 아무것도 넣지 않는다.
  function tagsOf(mid){
    const own=tagsOn(mid)
    return own.length?`<div class="itemTags">${own.map(t=>tagHtml(t)).join('')}</div>`:''
  }
  // draw는 상세의 태그 줄이나 관리 표만 다시 그린다. 화면을 통째로 그리면 고른 고객사와 스크롤이 사라진다.
  let draw=()=>{}
  // 고치는 창의 메일 수 안내를 지금 값으로 맞춘다. 창이 닫혔으면 아무것도 하지 않는다.
  let recount=()=>{}
  function update(){
    draw()
    redrawList()
  }
  // 누가 새로 읽었든 읽을 때마다 부르므로, 저장한 쪽의 읽기가 다른 읽기에 밀려도 옛 태그가 남지 않는다.
  function replace(next){
    tags=next.tags
    attached=next.mail_tags
    update()
    recount()
  }
  // 저장한 뒤에는 성공하든 못 하든 새로 읽어 저장된 상태로 맞춘다. 저장했는지와 그 읽기(read)를 돌려준다.
  async function save(url,data,show,applied=()=>{}){
    let error=''
    try{
      const result=await fetch(url,{method:'POST',body:JSON.stringify(data)})
      if(!result.ok)error=await reason(result,'태그를 저장하지 못했습니다. 새로고침해 확인해 주세요.')
    }catch{error='저장 결과를 확인하지 못했습니다. 새로고침해 확인해 주세요.'}
    if(error)show(error)
    else{
      applied()
      announceTags()
    }
    return {saved:!error,read:readMessages().catch(()=>{if(!error)show('저장했지만 새로 읽지 못했습니다. 새로고침해 확인해 주세요.')})}
  }
  // 저장되면 다시 읽기를 기다리지 않고 바로 보인다.
  async function change(mid,tag,action,show){
    const {saved,read}=await save('./mail-tags',{action,mail:mid,tag},show,()=>{
      const rest=(attached[mid]||[]).filter(id=>id!==tag)
      attached={...attached,[mid]:action==='add'?[...rest,tag]:rest}
      update()
    })
    if(!saved)await read
    return saved
  }

  // 태그마다 마지막에 고른 상태. 저장하는 중에 다시 바꾸면 끝난 뒤 다를 때만 한 번 더 보낸다. 실패하면 저장된 상태로 돌아간다.
  const choosing=new Map(),keyOf=(mid,tag)=>mid+'/'+tag
  const chosen=(mid,tag)=>choosing.get(keyOf(mid,tag))?.on??!!attached[mid]?.includes(tag)
  function choose(mid,tag,on,show){
    const key=keyOf(mid,tag),now=choosing.get(key)
    if(now){
      now.on=on
      return now.done
    }
    const job={on}
    choosing.set(key,job)
    draw()
    return job.done=(async()=>{
      let sent
      do sent=job.on
      while(await change(mid,tag,sent?'add':'remove',show)&&job.on!==sent)
      choosing.delete(key)
      draw()
    })()
  }

  // 지금 상세에 보이는 태그 줄. suggested는 그 메일을 여는 때 정한 후보라 같은 메일을 다시 그려도 그대로 두고, 상세를 떠나면(leave) 비운다.
  let shown,suggested=[]
  // 주소가 그 메일의 상세인지. 다른 화면에도 같은 번호가 있으므로 화면까지 본다. 뒤에 붙은 조건은 보지 않는다.
  const details=['mail','sent','all'],viewing=mid=>details.includes(route()[0])&&route()[1]===String(mid)
  function leave(){
    panel.hidePopover()
    shown=undefined
  }
  const often=()=>tags.filter(t=>t.active&&t.count).sort((a,b)=>b.count-a.count||a.name.localeCompare(b.name,'ko')).slice(0,5).map(t=>t.id)
  const say=(mid,message)=>{
    if(panelOpen()&&shown?.mid===mid)tell(panel.querySelector('[role=alert]'),message)
    else if(shown?.mid===mid)tell(shown.problem,message)
    else alert(message)
  }
  // 상세 맨 위의 태그 자리(line)를 채운다. 받은 메일과 보낸 메일이 함께 쓴다.
  function showLine(line,mid){
    if(shown?.mid!==mid){
      panel.hidePopover()
      suggested=often()
    }
    line.innerHTML=`<div class="tagList"></div>${can('mail')?'<button type="button" class="quiet addTag" aria-haspopup="dialog" aria-expanded="false">＋ 태그</button>':''}<b role="alert"></b>`
    const list=line.querySelector('.tagList'),adding=line.querySelector('.addTag'),box=route()[0],kept=box==='all'?origin():''
    // 저장하지 않은 것이 있어 떠나지 않기로 하면 비운 뒤에도 이 줄이 남는다. 그래서 누를 때 다시 넣는다.
    const here=shown={mid,adding,problem:line.querySelector('[role=alert]')}
    const spots=kind=>[...list.querySelectorAll(kind)]
    // 누른 것이 사라지면 같은 종류의 그 자리로, 없으면 [＋ 태그]로 옮긴다.
    const focusAt=({kind,tag,at})=>(list.querySelector(`${kind}[data-tag="${tag}"]`)||spots(kind)[at]||adding)?.focus({preventScroll:true})
    const spotOf=el=>{
      const kind=['.tagName','.tagOff','.tagOn'].find(name=>el.matches(name))
      return {kind,tag:el.dataset.tag,at:spots(kind).indexOf(el)}
    }
    let last
    draw=()=>{
      if(!line.isConnected)return
      const own=tagsOn(mid),busy=t=>choosing.has(keyOf(mid,t.id))?'disabled':'',name=t=>safe(t.name)
      const more=adding?suggested.map(get).filter(t=>t?.active&&!own.includes(t)):[]
      const html=own.map(t=>`<span class="tag ${t.active?'':'inactive'}"><a class="tagName" data-tag="${t.id}" href="#${box}?tags=${t.id}${kept}">#${name(t)}${t.active?'':' · 사용 안 함'}</a>${
        adding?`<button type="button" class="tagOff" data-tag="${t.id}" aria-label="${name(t)} 태그 떼기" ${busy(t)}>×</button>`:''}</span>`).join('')
        +(own.length&&more.length?'<span class="tagBar"></span>':'')
        +more.map(t=>`<button type="button" class="tagOn" data-tag="${t.id}" aria-label="${name(t)} 태그 붙이기" title="${safe(t.description)}" ${busy(t)}>＋ ${name(t)}</button>`).join('')
      if(html!==last){
        const spot=list.contains(document.activeElement)&&spotOf(document.activeElement)
        list.innerHTML=last=html
        if(spot)focusAt(spot)
      }
      line.hidden=!adding&&!own.length
      drawPanel()
    }
    draw()
    if(!adding)return
    list.onclick=async event=>{
      const button=event.target.closest('button')
      if(!button)return
      const spot=spotOf(button)
      shown=here
      here.problem.textContent=''
      await choose(mid,Number(spot.tag),spot.kind==='.tagOn',message=>say(mid,message))
      // 막힌 단추는 초점을 잃는다. 그사이 다른 곳을 누르지 않았으면 그 자리로 돌려준다.
      if(line.isConnected&&document.activeElement===document.body)focusAt(spot)
    }
    adding.setAttribute('aria-expanded',panelOpen())
    // 바깥을 눌러 닫히는 창이라, 다시 누르면 먼저 닫힌 뒤에 click이 온다. 누르기 시작할 때 열려 있었는지 적어 둔다.
    let pressed
    adding.onpointerdown=()=>{pressed=panelOpen()}
    adding.onclick=()=>{
      const again=pressed||panelOpen()
      pressed=false
      shown=here
      if(again)panel.hidePopover()
      else openPanel()
    }
  }

  // [＋ 태그] 아래에 뜨는 작은 창. 체크할 때마다 저장하고 창은 열어 둔다. #app 밖에 하나만 두어 상세를 다시 그려도 남는다.
  const panel=document.createElement('div')
  panel.id='tagPanel'
  panel.popover='auto'
  panel.setAttribute('role','dialog')
  panel.setAttribute('aria-label','메일 태그')
  document.body.append(panel)
  const panelOpen=()=>panel.matches(':popover-open')
  let rows
  function openPanel(){
    shown.problem.textContent=''
    panel.innerHTML=`<header><b>메일 태그</b><button type="button" class="quiet" aria-label="닫기">×</button></header>
      <input type="search" autocomplete="off" aria-label="태그 찾기" placeholder="태그 이름, 설명"><b role="alert"></b><div class="choices"></div><small class="noTag"></small>
      <footer><small>선택한 메일 한 통에만 적용됩니다.</small><a href="#tags">태그 관리</a></footer>`
    rows=undefined
    panel.querySelector('header button').onclick=()=>panel.hidePopover()
    panel.querySelector('input').oninput=find
    panel.querySelector('.choices').onchange=({target})=>{
      const mid=shown?.mid
      if(!viewing(mid))return leave()
      panel.querySelector('[role=alert]').textContent=''
      choose(mid,Number(target.value),target.checked,message=>say(mid,message))
    }
    // 닫으면 브라우저가 연 때의 초점으로 돌려준다.
    shown.adding.focus({preventScroll:true})
    panel.showPopover()
    drawPanel()
    place()
    panel.querySelector('input').focus()
  }
  // 목록이 그대로면 체크만 바꿔 초점과 찾던 말이 남게 한다.
  function drawPanel(){
    if(!panelOpen()||!shown)return
    const list=panel.querySelector('.choices'),html=tags.filter(t=>t.active)
      .map(t=>`<label><input type="checkbox" value="${t.id}"><b>#${safe(t.name)}</b><small>${safe(t.description)}</small></label>`).join('')
    if(html!==rows){
      const at=list.contains(document.activeElement)&&document.activeElement.value
      list.innerHTML=rows=html
      if(at)(list.querySelector(`[value="${at}"]`)||panel.querySelector('input')).focus({preventScroll:true})
    }
    for(const box of list.querySelectorAll('input'))box.checked=chosen(shown.mid,Number(box.value))
    find()
  }
  function find(){
    const words=panel.querySelector('[type=search]').value.trim(),labels=[...panel.querySelectorAll('.choices label')],none=panel.querySelector('.noTag')
    for(const label of labels)label.hidden=!hasWords(words,[...label.children].map(el=>el.textContent))
    none.hidden=labels.some(label=>!label.hidden)
    none.textContent=none.hidden?'':labels.length?`${having(words)}태그가 없습니다.`:'사용하는 태그가 없습니다. 태그 관리에서 추가해 주세요.'
    panel.querySelector('.choices').hidden=!none.hidden
  }
  // 단추 바로 아래에 두고, 오른쪽 끝에서는 안쪽으로 당긴다. 상세나 페이지가 움직이면 따라간다.
  function place(){
    if(!panelOpen()||!shown?.adding.isConnected)return
    const box=shown.adding.getBoundingClientRect(),top=Math.max(8,box.bottom+4)
    panel.style.maxHeight=Math.max(220,innerHeight-top-12)+'px'
    panel.style.left=Math.max(8,Math.min(box.left,document.documentElement.clientWidth-panel.offsetWidth-8))+'px'
    panel.style.top=top+'px'
  }
  addEventListener('resize',place)
  addEventListener('scroll',event=>{if(!panel.contains(event.target))place()},true)
  // 다른 화면이나 다른 메일로 옮기면 닫는다. 다시 열면 후보를 새로 정한다.
  addEventListener('hashchange',()=>{if(shown&&!viewing(shown.mid))leave()})
  panel.addEventListener('toggle',({newState})=>{
    if(!shown?.adding)return
    shown.adding.setAttribute('aria-expanded',newState==='open')
    // 바깥의 빈 곳을 눌러 닫았으면 초점을 단추로 돌려준다. 메일 본문처럼 Tab으로 갈 수 없는 칸도 빈 곳이다. 다른 칸을 눌렀으면 그대로 둔다.
    // 연 뒤에 상세를 다시 그렸으면 브라우저가 돌려줄 단추가 없어 초점이 닫힌 창 안에 남아 있다가 사라진다.
    const at=document.activeElement
    if(newState==='closed'&&(at.tabIndex<0||panel.contains(at)))shown.adding.focus({preventScroll:true})
  })

  // 태그 관리 화면(#tags). 지우지 않고 사용하지 않게 바꾼다.
  function render(){
    const barred=can('mail')?'':'disabled',busy=new Set()
    host.innerHTML=`${mailbar('tags')}<div class="productTitle"><h1>메일 태그 <span></span></h1><button type="button" id="newTag" ${barred}>＋ 태그 추가</button></div>
      <b class="tagProblem" role="alert"></b><section class="tagTable"></section>`
    const table=host.querySelector('.tagTable'),problem=host.querySelector('.tagProblem'),total=host.querySelector('h1 span')
    const spot=button=>[button.closest('tr').dataset.tag,'edit' in button.dataset?'[data-edit]':'[data-act]']
    const focusOn=([tag,kind])=>table.querySelector(`[data-tag="${tag}"] ${kind}`)?.focus({preventScroll:true})
    draw=()=>{
      if(!table.isConnected)return
      const at=table.contains(document.activeElement)&&spot(document.activeElement)
      total.textContent=tags.length
      table.innerHTML=tags.length?`<table><thead><tr><th>이름</th><th>설명</th><th>메일 수</th><th>상태</th><th>관리</th></tr></thead><tbody>${tags.map(t=>`<tr data-tag="${t.id}">
        <td>#${safe(t.name)}</td><td>${safe(t.description)}</td><td>${t.count}통</td><td>${t.active?'<em>사용 중</em>':'<em class="inactive">사용 안 함</em>'}</td>
        <td><button type="button" class="quiet" data-edit aria-label="${safe(t.name)} 고치기" ${barred}>고치기</button>
          <button type="button" class="quiet" data-act="${t.active?'deactivate':'activate'}" aria-label="${safe(t.name)} ${t.active?'사용 안 함':'다시 사용'}" ${busy.has(t.id)?'disabled':barred}>${t.active?'사용 안 함':'다시 사용'}</button></td></tr>`).join('')}</tbody></table>`:
        '<div class="empty">등록한 태그가 없습니다. [＋ 태그 추가]에서 견적요청, 납기문의처럼 메일을 나눌 이름을 만들어 주세요.</div>'
      if(at)focusOn(at)
    }
    draw()
    host.querySelector('#newTag').onclick=()=>openEditor(null,problem)
    table.onclick=async event=>{
      const button=event.target.closest('button'),t=button&&get(Number(button.closest('tr').dataset.tag))
      if(!t)return
      const at=spot(button)
      if('edit' in button.dataset)return openEditor(t,problem,()=>focusOn(at))
      const {act}=button.dataset
      if(act==='deactivate'&&!confirm(`‘${t.name}’ 태그를 사용하지 않을까요? 새로 붙일 수 없게 되고, ${t.count?`이미 붙은 메일 ${t.count}통에는 남습니다.`:'지금 붙은 메일은 없습니다.'}`))return
      problem.textContent=''
      busy.add(t.id)
      button.disabled=true
      await (await save('./tags',{action:act,tag:t.id,version:t.version},message=>tell(problem,message))).read
      busy.delete(t.id)
      if(!table.isConnected)return
      draw()
      if(document.activeElement===document.body)focusOn(at)
    }
  }
  // 태그를 추가하거나(t가 없음) 고치는 창. 저장하지 못하면 까닭을 알리고 적던 값을 둔다.
  function openEditor(t,problem,done=()=>{}){
    dialog.innerHTML=`<form><h2 id="tagHeading">태그 ${t?'고치기':'추가'}</h2>
      <label>이름 (필수, 30자)<input name="name" maxlength="31" required autocomplete="off"></label>
      <label>설명과 적용 기준<textarea name="description" rows="3" maxlength="300" placeholder="어떤 메일에 붙이는지 적어 두면 고를 때 함께 보입니다."></textarea></label>
      <div class="note" role="status" hidden></div><b role="alert"></b>
      <div class="productActions"><button type="button">취소</button><button type="submit">${t?'저장':'추가'}</button></div></form>`
    const form=dialog.querySelector('form'),{name,description}=form.elements,submit=form.querySelector('[type=submit]')
    const refused=form.querySelector('[role=alert]'),note=form.querySelector('.note'),open=()=>form.isConnected&&dialog.open
    name.value=t?.name||''
    description.value=t?.description||''
    // t는 창을 열 때의 태그다. 이름은 그때 것과 견주고 메일 수만 새로 읽은 것을 쓴다. 저장에도 그때의 version을 보내야 다른 탭에서 고친 것을 알게 된다.
    name.oninput=recount=()=>{
      if(!t||!open())return
      // 저장할 때 앞의 #은 뗀다.
      const same=name.value.replace(/^[\s#＃]+/,'').trim()===t.name,count=get(t.id)?.count
      const text=count&&!same?`이 태그가 붙은 메일 ${count}통에 새 이름이 보입니다.`:''
      if(note.textContent===text)return
      note.hidden=!text
      note.textContent=text
    }
    form.querySelector('.productActions [type=button]').onclick=()=>dialog.close()
    form.onsubmit=async event=>{
      event.preventDefault()
      if(submit.disabled)return
      const lock=on=>{submit.disabled=name.readOnly=description.readOnly=on}
      lock(true)
      refused.textContent=problem.textContent=''
      const {saved,read}=await save('./tags',{action:t?'edit':'add',tag:t?.id,version:t?.version,name:name.value,description:description.value},
        message=>tell(open()?refused:problem,message),()=>{if(open())dialog.close()})
      await read
      lock(false)
      if(saved&&document.activeElement===document.body)done()
    }
    dialog.showModal()
    name.select()
  }
  return {all:()=>tags,namesOf:mid=>tagsOn(mid).map(t=>'#'+t.name),replace,tagsOf,showLine,render}
}
