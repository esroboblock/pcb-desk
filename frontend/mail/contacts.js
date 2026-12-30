// 메일의 주소마다 어느 고객사의 누구인지 보이고, 그 자리에서 연락처를 추가하거나 고치는 작은 창(#contactPanel). 직원 화면에만 있다.
import {foundLimit,moreFound} from '../common/finder.js'
import {can,safe} from '../common/page.js'

const unsure='저장 결과를 확인하지 못했습니다. 다시 저장하면 먼저 확인합니다.'
async function post(url,data){
  let result
  try{result=await fetch(url,{method:'POST',body:JSON.stringify(data)})}
  catch{throw Object.assign(Error(unsure),{unsure:true})}
  if(result.ok)return result
  const answer=await result.json().catch(()=>({})),unknown=!answer.message&&result.status>=500
  throw Object.assign(Error(answer.message||(unknown?unsure:'저장하지 못했습니다. 적은 값을 확인해 주세요.')),{status:result.status,answer,unsure:unknown})
}

export function createMailContacts({customers,reread}){
  const titleOf=c=>[customers.get(c.customer_id)?.name,c.name].filter(Boolean).join(' · ')
  // 주소의 소속 자리에 넣을 것. edit이면 누르는 단추이고, 아니면 소속 이름만 보인다.
  function ownerHtml(address,edit){
    const known=customers.contactsAt(address),text=known.length>1?`고객사 ${known.length}곳`:known.length?titleOf(known[0]):edit&&can('customers')?'＋ 연락처':''
    if(!text)return ''
    const name=`<bdi title="${safe(known.map(titleOf).join('\n'))}">${safe(text)}</bdi>`
    return edit?`<button type="button" class="quiet" aria-haspopup="dialog" aria-expanded="false">${name}${known.length?'<i aria-hidden="true">▾</i>':''}</button>`:name
  }

  // #app 밖에 하나만 두어 상세를 다시 그려도 적던 값이 남는다. 바깥을 눌러도 먼저 물을 수 있게 직접 닫는다.
  const panel=document.createElement('div')
  panel.id='contactPanel'
  panel.popover='manual'
  panel.setAttribute('role','dialog')
  panel.setAttribute('aria-labelledby','contactHeading')
  document.body.append(panel)
  // 열린 창. typed는 적던 값이 있는지, saving은 보내고 답을 기다리는지다.
  let now,last
  const twins=(mail,address)=>[...document.querySelectorAll('.turn')].filter(el=>el.dataset.mail===mail)
    .flatMap(el=>[...el.querySelectorAll('.addressOwner')]).filter(el=>el.dataset.address===address)
  // 창을 연 단추. 상세를 다시 그렸으면 같은 메일의 같은 자리에서 찾는다.
  function anchor(){
    if(!now.owner.isConnected)now.owner=twins(now.mail,now.address)[now.at]||now.owner
    return now.owner.querySelector('button')
  }
  function open(button){
    const owner=button.closest('.addressOwner'),{address,name}=owner.dataset,mail=owner.closest('.turn').dataset.mail,known=customers.contactsAt(address)
    now={owner,mail,address,name,at:twins(mail,address).indexOf(owner),typed:()=>false}
    button.setAttribute('aria-expanded',true)
    panel.showPopover()
    if(known.length>1)drawList()
    else if(known.length)drawDetail(known[0])
    else drawAdd()
  }
  function close(focus=true){
    if(!now)return
    const button=anchor()
    now=undefined
    panel.hidePopover()
    panel.replaceChildren()
    button?.setAttribute('aria-expanded',false)
    if(focus)button?.focus({preventScroll:true})
  }
  const mayLeave=()=>!now.typed()||confirm('적던 연락처가 있습니다. 저장하지 않고 닫을까요?')
  // 저장하는 중에는 결과를 알릴 자리가 남도록 닫지 않는다.
  const tryClose=()=>{if(!now.saving&&mayLeave())close()}

  function draw(heading,body,back){
    panel.innerHTML=`<header>${back?'<button type="button" class="quiet back">← 목록</button>':''}<h3 id="contactHeading">${heading}</h3><button type="button" class="quiet close" aria-label="닫기">×</button></header>${body}`
    panel.querySelector('.close').onclick=tryClose
    if(back)panel.querySelector('.back').onclick=()=>{if(!now.saving&&mayLeave())drawList()}
    place()
  }
  function drawList(){
    const known=customers.contactsAt(now.address)
    now.typed=()=>false
    draw(`등록된 연락처 ${known.length}`,`<div class="choices">${known.map(c=>`<button type="button" class="quiet" data-contact="${c.id}"><b>${safe(titleOf(c))}</b><small>${safe(c.address)}</small></button>`).join('')}</div>`)
    for(const button of panel.querySelectorAll('[data-contact]'))button.onclick=()=>{
      const c=customers.contact(Number(button.dataset.contact))
      c?drawDetail(c):drawList()
    }
    panel.querySelector('.choices button')?.focus()
  }
  const names=['name','address','phone']
  const fields=`<label>이름 *<input name="name" maxlength="300" required autocomplete="off"></label><label>이메일<input name="address" type="email" maxlength="300" autocomplete="off"></label>
    <label>전화번호<input name="phone" type="tel" maxlength="50" autocomplete="off" placeholder="선택 입력"></label><div role="status"></div>`
  const actions=label=>`<div class="productActions"><button type="button" class="cancel">${label?'취소':'닫기'}</button>${label?`<button type="submit">${label}</button>`:''}</div>`
  const read=form=>Object.fromEntries(names.map(name=>[name,form.elements[name].value.trim()]))
  const sameValues=(c,values)=>c.name===values.name&&c.address===values.address.toLowerCase()&&c.phone===values.phone
  // 안내와 함께 누를 것을 둔다. choices는 [글자, 누르면 할 일]이다.
  function offer(form,message,...choices){
    const status=form.querySelector('[role=status]')
    status.replaceChildren(message,...choices.map(([textContent,run])=>{
      const button=Object.assign(document.createElement('button'),{type:'button',className:'quiet',textContent})
      button.onclick=async()=>{
        button.disabled=true
        try{await run()}
        catch{if(form.isConnected)status.textContent='최신 내용을 불러오지 못했습니다. 다시 저장해 주세요.'}
        button.disabled=false
      }
      return button
    }))
  }
  // 이미 있는 연락처를 다른 화면에서 방금 추가했으면 여기에는 아직 없다.
  async function openKnown(form,id){
    if(!customers.contact(id))await reread()
    const c=customers.contact(id)
    if(!form.isConnected)return
    if(c)drawDetail(c)
    else form.querySelector('[role=status]').textContent='그사이 지운 연락처입니다. 다시 저장해 주세요.'
  }
  /* 양식 하나를 저장한다. send(again)은 보내고, 앞의 요청이 저장된 것을 알면 보내지 않는다. again은 앞의 결과를 몰라 자료를 새로 읽은 뒤인지다.
     오류에 unsettled가 있으면 앞의 결과를 아직 모르는 것이라, 다음에도 자료를 먼저 읽는다.
     refused는 오류에 맞는 안내를 두었으면 참을 돌려준다. */
  function bindForm(form,send,refused){
    const mine=now,submit=form.querySelector('[type=submit]'),inputs=[...form.querySelectorAll('input')],status=form.querySelector('[role=status]')
    const here=()=>now===mine&&form.isConnected
    form.querySelector('.cancel').onclick=tryClose
    if(!submit){
      for(const input of inputs)input.readOnly=true
      return
    }
    const lock=on=>{
      mine.saving=submit.disabled=on
      for(const input of inputs)input.readOnly=on
    }
    let unknown=false
    form.onsubmit=async event=>{
      event.preventDefault()
      if(submit.disabled)return
      lock(true)
      status.textContent=''
      let stored=false
      try{
        if(unknown)await reread().catch(()=>{throw Error('저장 결과를 확인하지 못했습니다. 연결을 확인하고 다시 저장해 주세요.')})
        await send(unknown)
        stored=true
        mine.typed=()=>false
        await reread()
        lock(false)
        if(here())close()
      }catch(error){
        lock(false)
        // 저장했는데 다시 읽지 못했으면 한 번 더 눌러 둘이 되지 않게 한다.
        submit.disabled=stored
        if(!stored)unknown=error.unsure||error.unsettled||unknown&&!error.status
        const message=error.saved||error.message
        if(!here())return alert(message)
        if(!refused?.(error))status.textContent=message
        if(!panel.contains(document.activeElement))inputs[0].focus()
      }
    }
  }
  function drawDetail(c){
    const label=can('customers')?'변경 저장':'',several=customers.contactsAt(now.address).length>1
    draw('연락처 상세',`<form><div class="contactOwner"><b>${safe(customers.get(c.customer_id)?.name||'')}</b><a href="#customers/${c.customer_id}">고객사 상세 ↗</a></div>${fields}${actions(label)}</form>`,several)
    const form=panel.querySelector('form')
    for(const name of names)form.elements[name].value=c[name]
    const first=JSON.stringify(read(form))
    now.typed=()=>JSON.stringify(read(form))!==first
    bindForm(form,async again=>{
      const values=read(form),saved=again&&customers.contact(c.id)
      if(saved&&sameValues(saved,values))return
      await post('./customer-contacts',{action:'edit',contact:c.id,version:c.version,...values})
    },error=>{
      if(error.status!==409)return false
      const same=error.answer.contact
      if(same)offer(form,error.message,['이 연락처 열기',()=>openKnown(form,same)])
      // 먼저 고친 사람이 있다. 적던 값은 누를 때까지 둔다.
      else offer(form,error.message,['새 내용 보기',async()=>{
        await reread()
        await openKnown(form,c.id)
      }])
      return true
    })
    form.elements.name.focus()
  }
  function drawAdd(){
    const {address,name}=now,domain=address.split('@').at(-1)
    draw('연락처 추가',`<form><label>고객사 *<input type="search" name="customer" maxlength="100" autocomplete="off" placeholder="고객사명으로 찾기"></label><small class="fresh" hidden>새 고객사입니다. 저장할 때 함께 등록합니다.</small>
      <div class="choices"></div>${fields}${actions('저장')}</form>`)
    const form=panel.querySelector('form'),search=form.elements.customer,choices=form.querySelector('.choices'),fresh=form.querySelector('.fresh')
    // 고른 고객사. 새로 등록할 것이면 id가 없다.
    let chosen
    function choose(picked){
      chosen=picked
      if(chosen)search.value=chosen.name
      fresh.hidden=!chosen||!!chosen.id
      drawChoices()
    }
    function drawChoices(){
      const words=search.value.trim(),near=new Set(customers.near(address).map(c=>c.customer_id)),list=customers.search(words).sort((a,b)=>near.has(b.id)-near.has(a.id))
      choices.hidden=!!chosen
      choices.innerHTML=chosen?'':list.slice(0,foundLimit).map(c=>`<button type="button" class="quiet" data-customer="${c.id}"><b>${safe(c.name)}</b>${near.has(c.id)?`<small>${safe(domain)} · 도메인 일치</small>`:''}</button>`).join('')+moreFound(list.length)+
        (words&&!list.some(c=>c.name===words)?`<button type="button" class="quiet newCustomer">＋ ‘${safe(words)}’ 고객사 신규 등록</button>`:'')
    }
    choices.onclick=event=>{
      const button=event.target.closest('button')
      if(!button||now.saving)return
      const c=customers.get(Number(button.dataset.customer))
      choose(c?{id:c.id,name:c.name}:{name:search.value.trim()})
      form.elements.name.focus()
    }
    search.oninput=()=>choose()
    // 찾는 말을 적고 Enter를 누르면 저장하지 않고 결과로 옮긴다.
    search.onkeydown=event=>{
      if(event.key!=='Enter'||event.isComposing||chosen)return
      event.preventDefault()
      choices.querySelector('button')?.focus()
    }
    form.elements.name.value=name
    form.elements.address.value=address
    choose()
    const state=()=>JSON.stringify([read(form),search.value.trim()]),first=state()
    now.typed=()=>state()!==first
    // 답을 받지 못한 추가. 보낸 값과 그때 그 고객사에 있던 연락처의 번호다. 서버가 아직 처리하고 있을 수도 있다. extra는 [새로 추가]를 눌렀는지다.
    let lost,extra=false
    // 다시 보내도 되는지 본다. 이메일이 같고 그 뒤 새로 생긴 연락처가 없으면 서버가 겹치지 않게 막는다. 아니면 스스로 보내지 않고, 새로 생긴 연락처를 보이며 묻는다. 저장된 것이면 참이다.
    function settled(values){
      const {customer,before}=lost,added=customers.contactsIn(customer).filter(c=>!before.has(c.id))
      const guarded=!!values.address&&chosen.id===customer&&values.address.toLowerCase()===lost.values.address.toLowerCase()
      if(guarded&&!added.length)return false
      const same=guarded?added.filter(c=>sameValues(c,lost.values)):[]
      if(same.length&&names.every(name=>values[name]===lost.values[name]))return true
      // 보낸 값과 같은 것이 없으면 다른 화면에서 이메일까지 고쳤을 수 있어 모두 보인다.
      const found=same.length?same:added
      throw Object.assign(Error(found.length?`앞에서 저장을 누른 뒤 ${customers.get(customer)?.name||'그 고객사'}에 새로 생긴 연락처가 있습니다. 앞에서 저장한 것인지 열어서 확인하고, 아니면 지금 적은 값으로 새로 추가해 주세요.`:
        '앞의 저장이 아직 처리 중일 수 있습니다. 잠시 뒤 [저장]을 다시 눌러 확인하거나, 저장되지 않은 것이 확실하면 새로 추가해 주세요.'),{found})
    }
    async function send(again,extra){
      if(!chosen)throw Object.assign(Error('고객사를 찾아 골라 주세요.'),{field:search})
      const values=read(form)
      let made=false
      if(lost&&!extra&&settled(values))return
      if(!chosen.id){
        const known=again&&customers.search(chosen.name).find(c=>c.name===chosen.name)
        if(known)choose({id:known.id,name:known.name})
        else{
          const result=await post('./customers',{name:chosen.name})
          choose({id:Number(result.headers.get('Location').split('/').pop()),name:chosen.name})
          made=true
        }
      }
      const sent={customer:chosen.id,values,before:new Set(customers.contactsIn(chosen.id).map(c=>c.id))}
      try{await post('./customer-contacts',{action:'add',customer:chosen.id,...values})}
      catch(error){
        if(error.unsure)lost=sent
        if(made){
          error.message='고객사는 등록했습니다. '+(error.unsure?'':'연락처를 저장하지 못했습니다: ')+error.message
          await reread().catch(()=>{})
        }
        throw error
      }
    }
    bindForm(form,async again=>{
      const adding=extra
      extra=false
      try{await send(again,adding)}
      catch(error){throw Object.assign(error,{unsettled:!!lost})}
    },error=>{
      extra=false
      const {customer,contact}=error.answer||{}
      if(customer)offer(form,error.message,['이 고객사 선택',async()=>{
        if(!customers.get(customer))await reread()
        const c=customers.get(customer)
        if(!form.isConnected||!c)return
        choose({id:c.id,name:c.name})
        form.querySelector('[role=status]').textContent=''
        form.querySelector('[type=submit]').focus()
      }])
      else if(contact)offer(form,error.message,['이 연락처 열기',()=>openKnown(form,contact)])
      else if(error.found)offer(form,error.message,...error.found.map(c=>[[c.name||'이름 없음',c.address,c.phone].filter(Boolean).join(' · ')+' 열기',()=>openKnown(form,c.id)]),['새로 추가',()=>{
        extra=true
        form.requestSubmit()
        // 꼭 적을 칸이 비어 보내지 않았으면 누르지 않은 것과 같다.
        if(!now?.saving)extra=false
      }])
      error.field?.focus()
      return !!(customer||contact||error.found)
    })
    search.focus()
  }

  // 단추 바로 아래에 두고, 화면 끝에서는 안쪽으로 당긴다. 상세나 페이지가 움직이면 따라간다.
  function place(){
    const box=now&&anchor()?.getBoundingClientRect()
    if(!box)return
    panel.style.left=Math.max(8,Math.min(box.right-panel.offsetWidth,document.documentElement.clientWidth-panel.offsetWidth-8))+'px'
    panel.style.top=Math.max(8,Math.min(box.bottom+4,innerHeight-panel.offsetHeight-8))+'px'
  }
  new ResizeObserver(place).observe(panel)
  addEventListener('resize',place)
  addEventListener('scroll',event=>{if(!panel.contains(event.target))place()},true)
  panel.addEventListener('focusin',({target})=>{last=target})
  document.addEventListener('keydown',event=>{
    if(!now||event.key!=='Escape'||event.isComposing)return
    event.preventDefault()
    tryClose()
  })
  // 창 안에서 누르기 시작해 바깥에서 뗀 것은 바깥을 누른 것이 아니다.
  let began=false
  document.addEventListener('pointerdown',({target})=>{began=panel.contains(target)},true)
  document.addEventListener('click',event=>{
    const button=event.target.closest('.addressOwner button'),inside=began||panel.contains(event.target)
    began=false
    if(now&&!inside){
      const again=button===anchor(),link=event.target.closest('a[href]')
      // 새 탭으로 열거나 파일을 받는 것은 이 화면을 바꾸지 않는다.
      if(link&&(event.ctrlKey||event.metaKey||event.shiftKey||link.hasAttribute('download')||!['','_self'].includes(link.target)))return
      if(now.saving){
        if(button)event.stopPropagation()
        return
      }
      // 다른 화면으로 가는 링크면 옮길 때 접수 칸에 고른 것과 함께 한 번만 묻는다. 옮기지 않기로 하면 둘 다 남는다.
      if(link&&link.href!==location.href&&now.typed())return
      // 닫지 않기로 했으면 누른 것도 하지 않는다.
      if(!mayLeave()){
        event.preventDefault()
        event.stopPropagation()
        last?.focus({preventScroll:true})
        return
      }
      close(document.activeElement.tabIndex<0||panel.contains(document.activeElement))
      if(again)return
    }
    if(button&&!inside)open(button)
  },true)
  return {ownerHtml,close,unsaved:()=>!!now&&(now.saving?'saving':now.typed())}
}
