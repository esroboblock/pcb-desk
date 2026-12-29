// 메일의 태그. 메일 목록과 상세의 태그, 고르는 창, 태그 관리 화면. 직원 화면에만 있다.
import {reason} from '../common/api.js'
import {foundLimit,moreFound,openFinder} from '../common/finder.js'
import {can,safe} from '../common/page.js'
import {hasWords,having} from '../common/search.js'
import {announceTags,mailbar,redrawList} from './view.js'

export function createMailTags({host,finder,dialog,readMessages,tell}){
  let tags=[],attached={},picker
  const get=id=>tags.find(t=>t.id===id)
  const tagsOn=mid=>attached[mid]?tags.filter(t=>attached[mid].includes(t.id)):[]
  const tagHtml=(t,button='')=>`<span class="tag ${t.active?'':'inactive'}" data-tag="${t.id}">#${safe(t.name)}${t.active?'':' · 사용 안 함'}${button}</span>`
  // 메일 목록의 한 줄에 넣을 태그. 태그가 없으면 아무것도 넣지 않는다.
  function tagsOf(mid){
    const own=tagsOn(mid)
    return own.length?`<div class="itemTags">${own.map(t=>tagHtml(t)).join('')}</div>`:''
  }
  // draw는 상세의 태그 줄이나 관리 표만 다시 그린다. 화면을 통째로 그리면 고른 고객사와 스크롤이 사라진다.
  let draw=()=>{}
  function update(){
    draw()
    redrawList()
  }
  // 누가 새로 읽었든 읽을 때마다 부르므로, 저장한 쪽의 읽기가 다른 읽기에 밀려도 옛 태그가 남지 않는다.
  function replace(next){
    tags=next.tags
    attached=next.mail_tags
    update()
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

  // 메일 제목 아래의 태그 줄. 받은 메일과 보낸 메일이 함께 쓴다.
  function showLine(title,mid){
    const line=document.createElement('div'),busy=new Set()
    line.className='mailTags'
    line.innerHTML=`<div class="tagList"></div>${can('mail')?'<button type="button" class="quiet addTag">＋ 태그</button>':''}<b role="alert"></b>`
    title.after(line)
    const list=line.querySelector('.tagList'),adding=line.querySelector('.addTag'),problem=line.querySelector('[role=alert]')
    const buttons=()=>[...list.querySelectorAll('button')]
    const focusAt=at=>(buttons()[at]||adding).focus({preventScroll:true})
    draw=()=>{
      if(!line.isConnected)return
      const at=buttons().indexOf(document.activeElement)
      list.innerHTML=tagsOn(mid).map(t=>tagHtml(t,can('mail')?`<button type="button" aria-label="${safe(t.name)} 태그 떼기" ${busy.has(t.id)?'disabled':''}>×</button>`:'')).join('')
      line.hidden=!adding&&!list.children.length
      if(at>=0)focusAt(at)
      if(picker?.isConnected&&finder.open)finder.redraw()
    }
    draw()
    if(!adding)return
    list.onclick=async event=>{
      const button=event.target.closest('button')
      if(!button)return
      const at=buttons().indexOf(button),tag=Number(button.parentElement.dataset.tag)
      problem.textContent=''
      busy.add(tag)
      button.disabled=true
      await change(mid,tag,'remove',message=>tell(problem,message))
      busy.delete(tag)
      if(!line.isConnected)return
      draw()
      // 막힌 단추는 초점을 잃는다. 그사이 다른 곳을 누르지 않았으면 그 자리로 돌려준다.
      if(document.activeElement===document.body)focusAt(at)
    }
    adding.onclick=()=>{
      problem.textContent=''
      openPicker(mid,problem)
    }
  }
  // 고르면 바로 저장하고, 이어서 고를 수 있게 창은 열어 둔다.
  function openPicker(mid,problem){
    const form=picker=openFinder('태그 붙이기','태그 이름, 설명',words=>{
      const usable=tags.filter(t=>t.active),own=tagsOn(mid),hits=usable.filter(t=>hasWords(words,['#'+t.name,t.description]))
      return hits.slice(0,foundLimit).map(t=>`<div class="hit"><div><b>#${safe(t.name)}</b>${t.description&&`<small>${safe(t.description)}</small>`}</div>
        ${own.includes(t)?'<em>붙음</em>':`<button type="button" data-tag="${t.id}" aria-label="${safe(t.name)} 태그 붙이기">붙이기</button>`}</div>`).join('')+moreFound(hits.length)
        ||`<small>${usable.length?`${safe(having(words.trim()))}태그가 없습니다.`:'사용하는 태그가 없습니다. 태그 관리에서 추가해 주세요.'}</small>`
    },'<b role="alert"></b><div role="status"></div><div class="productActions"><a href="#tags">태그 관리</a><button type="button">닫기</button></div>')
    const words=form.elements.words,found=form.querySelector('.found'),refused=form.querySelector('[role=alert]'),status=form.querySelector('[role=status]')
    const open=()=>form.isConnected&&finder.open,redraw=finder.redraw
    // 저장한 뒤의 읽기가 늦게 끝나 다시 그려도 다음 단추로 옮긴 초점을 돌려준다.
    finder.redraw=()=>{
      const tag=found.contains(document.activeElement)&&document.activeElement.dataset.tag
      redraw()
      if(tag)(found.querySelector(`[data-tag="${tag}"]`)||words).focus({preventScroll:true})
    }
    // 다른 탭이 메일을 보내 화면을 다시 그려도 창은 남긴다.
    finder.stay=location.hash
    finder.onclose=()=>{if(document.activeElement===document.body)host.querySelector('.addTag')?.focus({preventScroll:true})}
    found.onclick=async event=>{
      const button=event.target.closest('button')
      if(!button||found.inert)return
      const t=get(Number(button.dataset.tag))
      refused.textContent=status.textContent=''
      found.inert=true
      const saved=await change(mid,t.id,'add',message=>tell(open()?refused:problem,message))
      found.inert=false
      if(!open())return
      if(saved)status.textContent=`#${t.name} 태그를 붙였습니다.`
      if(document.activeElement===words)return
      words.focus()
      words.select()
    }
  }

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
    name.oninput=()=>{
      // 저장할 때 앞의 #은 뗀다.
      note.hidden=!t?.count||name.value.replace(/^[\s#＃]+/,'').trim()===t.name
      note.textContent=note.hidden?'':`이 태그가 붙은 메일 ${t.count}통에 새 이름이 보입니다.`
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
