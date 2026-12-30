// 누구나 쓰는 메일의 도메인. 같아도 같은 회사라고 볼 수 없다.
const personalDomains=['naver.com','gmail.com','daum.net','hanmail.net','nate.com','kakao.com','hotmail.com','outlook.com','live.com',
  'yahoo.com','yahoo.co.kr','icloud.com','me.com']
// 고객사 데이터는 이 인스턴스만 보관하고 다른 화면은 공개 함수를 사용한다.
export function createCustomersView({host,dialog,reread,unsaved,getRelatedData,safe,hasWords,searchList,backLink,
  quoteTable,productTable,kitTable,can,openProductDialog,reason,redrawHere,tell,setUnsaved}){
  let customers=[],contacts=[]
  const get=id=>customers.find(c=>c.id===id)
  // 새로 고르거나 메일 주소로 찾을 때는 사용 중인 고객사의 사용 중인 담당자만 본다. 이미 이어진 것은 get과 contact로 그대로 읽는다.
  const active=c=>!!c&&c.active!==false
  const search=words=>customers.filter(c=>active(c)&&hasWords(words,[c.name]))
  const link=(id,name)=>`<a href="#customers/${id}">${safe(name)}</a>`
  const stopped=' (사용 안 함)',stoppedBadge='<em class="canceled">사용 안 함</em>'
  const options=selected=>customers.filter(c=>active(c)||c.id===selected)
    .map(c=>`<option value="${c.id}" ${c.id===selected?'selected':''}>${safe(c.name)}${active(c)?'':stopped}</option>`).join('')
  // 저장한 담당자는 메일 주소 전체가 같을 때만 같은 사람이다. 서버는 주소를 소문자로 저장한다.
  const addressOf=m=>(m?.sender_address||'').trim().toLowerCase()
  // 주소의 소속을 찾는 곳은 여기 하나다.
  const usable=k=>active(k)&&active(get(k.customer_id))
  const contactsAt=address=>address?contacts.filter(c=>c.address===address&&usable(c)):[]
  const contactsOf=m=>contactsAt(addressOf(m))
  const contactsIn=id=>contacts.filter(c=>c.customer_id===id)
  // 도메인이 같은 담당자. 같은 회사인지는 사람이 확인한다.
  function near(address){
    const domain=address.split('@')[1]
    return domain&&!personalDomains.includes(domain)?contacts.filter(c=>c.address.endsWith('@'+domain)&&usable(c)):[]
  }
  // 이 고객사에서 온 메일인지. 보낸 회사이거나 이 고객사에 저장한 담당자의 주소다. 도메인만 같은 것은 넣지 않는다.
  const sentBy=(id,m)=>m.sender_company_id===id||contactsOf(m).some(c=>c.customer_id===id)
  // 메일을 보낸 고객사 담당자의 이름. 그 고객사에 저장한 이름이 먼저다.
  const senderName=(id,m)=>contactsOf(m).find(c=>c.customer_id===id)?.name||m?.sender||''
  function namesOf(list){
    const names=customers.filter(c=>list.some(k=>k.customer_id===c.id)).map(c=>c.name)
    return names.slice(0,3).join(', ')+(names.length>3?` 외 ${names.length-3}곳`:'')
  }
  // 메일을 열 때 골라 둘 고객사(id)와 알릴 글. 한 고객사에만 저장된 주소일 때만 골라 두고, 나머지는 후보로 알리기만 한다.
  function suggest(m){
    const known=contactsOf(m)
    if(known.length===1)return {id:known[0].customer_id,note:`저장된 담당자라 골라 두었습니다: ${namesOf(known)}${known[0].name&&' · '+known[0].name}`}
    if(known.length)return {note:`여러 고객사의 담당자로 저장된 주소입니다. 고객사를 골라 주세요: ${namesOf(known)}`}
    const others=near(addressOf(m))
    return {note:others.length?`메일 주소의 도메인이 같은 담당자가 있는 고객사입니다. 확인하고 골라 주세요: ${namesOf(others)}`:''}
  }
  /* 메일을 보낸 주소를 고객사의 담당자로 저장할지 고르는 칸. show에 고른 고객사를 알리고 value로 읽는다. 물을 것이 없으면 숨긴다.
     given은 앞 화면에서 고른 값이고, picked는 처음 값에서 바꿨을 때만 그 값을 돌려준다. */
  function contactChoice(el,m,given){
    let shown=null,wanted,note='',byHand=false
    const box=()=>el.querySelector('input'),now=()=>box().disabled?wanted:box().checked
    // chosen은 저장된 담당자를 골랐는지다. 그때는 보낸 사람을 저장하지 않으므로 끄고 막는다.
    function show(id,chosen=false){
      const c=get(id),known=contactsOf(m),others=known.filter(k=>k.customer_id!==id),none=!c||!addressOf(m)||others.length<known.length
      // 퇴사한 사람의 주소를 이어받았을 수 있다. 저장하면 새 담당자가 된다.
      const former=c&&contactsIn(id).find(k=>!active(k)&&k.address&&k.address===addressOf(m))
      const notes=[others.length?`${namesOf(others)}의 담당자로 저장된 주소입니다.`:'',
        former?`이 고객사에서 사용하지 않는 담당자(${former.name||'이름 없음'})의 주소입니다. 저장하면 새 담당자로 추가합니다.`:''].filter(Boolean)
      const noted=notes.length?`<small>${safe(notes.join(' '))}</small>`:''
      // 이 고객사에 같은 주소의 담당자를 방금 추가했으면 물을 것이 없어진다.
      if(id!==shown||none!==el.hidden){
        shown=id
        el.hidden=none
        el.innerHTML=none?'':`<label><input type="checkbox" ${given??!others.length?'checked':''}> 이 주소(${safe(addressOf(m))})를 ${safe(c.name)}의 담당자로 저장</label>${noted}`
        byHand=given!==undefined
        if(c)given=undefined
        box()?.addEventListener('change',()=>{byHand=true})
      }else if(!none&&noted!==note){
        // 고객사를 고른 뒤 다른 고객사의 담당자로 저장했거나 지웠다. 손대지 않은 체크는 고객사를 새로 고른 때와 같게 한다.
        const input=box(),value=byHand?now():!others.length
        input.defaultChecked=!others.length
        input.checked=!input.disabled&&value
        if(input.disabled)wanted=value
        el.querySelector('small')?.remove()
        el.insertAdjacentHTML('beforeend',noted)
      }
      note=noted
      const input=box()
      if(!input||input.disabled===chosen)return
      if(chosen)wanted=input.checked
      input.checked=!chosen&&wanted
      input.disabled=chosen
    }
    return {show,value:()=>!!box()?.checked,picked:()=>box()&&now()!==box().defaultChecked?now():null}
  }
  // 이름이 같은 담당자를 구분하도록 주소와 전화를 함께 보인다.
  const contactText=k=>[k.name||'이름 없음',k.address,k.phone].filter(Boolean).join(' · ')
  const contact=id=>contacts.find(k=>k.id===id)
  // 고객사(id)의 담당자를 고르는 선택 칸. 고를 담당자가 없으면 두지 않는다. 이미 고른 담당자는 사용하지 않게 됐어도 그 줄을 남긴다.
  function contactSelect(id,selected){
    const own=contactsIn(id).filter(k=>usable(k)||k.id===selected)
    return own.length?`<select aria-label="${safe(get(id).name)} 담당자"><option value="">담당자 선택 안 함</option>${own
      .map(k=>`<option value="${k.id}" ${k.id===selected?'selected':''}>${safe(contactText(k))}${active(k)?'':stopped}</option>`).join('')}</select>`:''
  }
  const addContactButton=()=>can('customers')?'<button type="button" class="quiet addContact">＋ 담당자 추가</button>':''
  /* 고객사 옆에서 그 고객사의 담당자를 고르는 칸. show에 고른 고객사를 알리고 value로 번호를 읽는다. 고르지 않았으면 null이다.
     mail을 보낸 주소가 저장돼 있으면 그 담당자를 골라 둔다. given은 앞 화면에서 고르거나 저장한 번호(0은 선택 안 함)이고, picked는 골라 둔 것을 바꿨을 때만 그 번호다.
     touched는 이 화면에서 바꿨는지고, reset은 처음 값으로 되돌린다. refresh는 새 자료로 목록만 채우고 사람이 고른 것은 둔다. changed는 고른 담당자가 바뀐 때 부르고, blocked는 추가하지 못하는 까닭을 돌려준다. */
  function contactPicker(el,{mail,given,changed=()=>{},blocked=()=>''}={}){
    let shown=null,known=null,first=null,listed,byHand=false
    const select=()=>el.querySelector('select'),value=()=>Number(select()?.value)||null
    function draw(selected){
      listed=contactSelect(shown)
      el.innerHTML=contactSelect(shown,selected)+(active(get(shown))?addContactButton():'')
      if(select())select().onchange=()=>{
        byHand=true
        changed()
      }
      const button=el.querySelector('.addContact')
      if(button)button.onclick=()=>{
        const message=blocked()
        if(message)return alert(message)
        openContact({customer:shown,done:id=>{
          byHand=true
          draw(id)
          select().focus()
          changed()
        }})
      }
    }
    const senderAt=id=>contactsOf(mail).find(k=>k.customer_id===id)?.id??null
    function refresh(){
      if(el.hidden||!get(shown))return
      const before=value(),focused=el.contains(document.activeElement)&&document.activeElement.tagName
      known=senderAt(shown)
      // 손대지 않았으면 고객사를 새로 고른 때처럼, 방금 저장한 보낸 사람을 골라 둔다.
      const selected=before??(byHand?null:known)
      if(contactSelect(shown)===listed&&selected===before)return
      draw(selected)
      if(!byHand)first=value()
      if(focused)el.querySelector(focused)?.focus({preventScroll:true})
    }
    function show(id){
      if(id===shown)return
      shown=id
      el.hidden=!get(id)
      known=first=null
      byHand=false
      if(el.hidden)return el.replaceChildren()
      known=senderAt(id)
      draw(given??known)
      first=value()
      given=undefined
    }
    return {show,value,refresh,reset:()=>draw(first),touched:()=>value()!==first,picked:()=>value()===known?null:value()||0}
  }
  /* 고객사나 담당자를 적는 창. 고르는 화면 위에 열리고 그 화면은 다시 그리지 않으므로 적던 것이 남는다. values는 칸에 채울 값이다.
     추가했거나 이미 있는 것(same)을 고르면 done에 번호를 알린다. done이 없으면 저장한 뒤 화면을 다시 그린다. */
  function openForm({heading,note='',fields,values,submit:label,url,data,idOf,same,has,keep,pick,unread,added,unsure,done}){
    dialog.innerHTML=`<form><h2 id="customerHeading">${heading}</h2>${note&&`<small class="note">${note}</small>`}${fields}<div role="status"></div>
      <div class="productActions"><button type="button">취소</button><button type="submit">${label}</button></div></form>`
    const form=dialog.querySelector('form'),inputs=[...form.querySelectorAll('input')],status=form.querySelector('[role=status]'),submit=form.querySelector('[type=submit]')
    for(const input of inputs)input.value=values[input.name]||''
    form.querySelector('.productActions [type=button]').onclick=()=>dialog.close()
    function choose(id){
      dialog.close()
      done(id)
    }
    // 이미 있는 것을 다른 화면에서 방금 추가했으면 여기에는 아직 없다.
    function offer(message,id){
      const button=Object.assign(document.createElement('button'),{type:'button',className:'quiet',textContent:pick})
      button.onclick=async()=>{
        if(!has(id))await reread().catch(()=>{})
        if(!dialog.contains(button))return
        if(has(id))choose(id)
        else tell(status,unread)
      }
      status.replaceChildren(message,button)
    }
    const lock=on=>{for(const input of [submit,...inputs])input[input===submit?'disabled':'readOnly']=on}
    form.onsubmit=async event=>{
      event.preventDefault()
      if(submit.disabled)return
      // 저장한 뒤 화면을 다시 그리는 창이면, 답이 오기 전에 창을 닫아도 뒤의 화면에 적지 못하게 한다.
      const release=done?()=>{}:freeze()
      const redraw=redrawHere(),written=Object.fromEntries(inputs.map(input=>[input.name,input.value.trim()]))
      let stored=false
      lock(true)
      status.textContent=''
      try{
        const result=await fetch(url,{method:'POST',body:JSON.stringify({...data,...written})})
        if(!result.ok){
          const answer=await result.json().catch(()=>({})),id=answer[same]
          if(id&&done&&dialog.contains(form)&&dialog.open)return offer(answer.message,id)
          return tell(status,answer.message||(result.status<500?'저장하지 못했습니다. 적은 값을 확인해 주세요.':unsure))
        }
        if(!done){
          stored=true
          await redraw()
          return
        }
        const id=idOf(result)
        // 추가는 됐으므로 자료를 다시 읽지 못했어도 고를 수 있게 한다.
        await reread().catch(()=>{})
        if(!has(id))keep(id,written)
        if(dialog.contains(form)&&dialog.open)choose(id)
        else alert(added(written))
      }catch(error){tell(status,error.saved||unsure)}
      finally{
        lock(false)
        release()
        // 저장했는데 다시 읽지 못했으면 한 번 더 눌러 둘이 되지 않게 한다.
        submit.disabled=stored
      }
    }
    dialog.showModal()
    inputs[0].select()
  }
  // 고객사를 추가하거나(done) 이름을 고친다(customer). name은 채워 둘 이름이다.
  const openEditor=({customer,name='',done})=>openForm({heading:`고객사 ${customer?'이름 고치기':'추가'}`,submit:customer?'저장':'추가',
    note:customer?'이미 접수한 견적과 발주, 만든 견적서와 사양서에는 전의 이름이 그대로 남고, 새로 접수하는 것부터 고친 이름이 적힙니다.':'',
    fields:'<label>고객사명 (필수)<input name="name" maxlength="100" required autocomplete="off"></label>',values:{name:customer?customer.name:name.trim()},
    url:customer?'./customer-names':'./customers',data:customer&&{customer:customer.id,version:customer.version},
    idOf:result=>Number(result.headers.get('Location').split('/').pop()),same:'customer',has:get,keep:(id,{name})=>{customers=[...customers,{id,name,version:1}]},
    pick:'이 고객사 선택',unread:'고객사를 불러오지 못했습니다. 새로고침해 확인해 주세요.',added:({name})=>`‘${name}’ 고객사를 추가했습니다.`,
    unsure:'저장 결과를 확인하지 못했습니다. 고객사 목록을 새로고침해 확인해 주세요.',done})
  // 고객사(customer)의 담당자를 추가한다.
  const openContact=({customer,done})=>openForm({heading:`${safe(get(customer).name)} 담당자 추가`,submit:'추가',
    fields:`<label>담당자 이름 (필수)<input name="name" maxlength="300" required autocomplete="off"></label>
      <label>메일 주소<input name="address" type="email" maxlength="300" autocomplete="off"></label><label>전화번호<input name="phone" type="tel" maxlength="50" autocomplete="off"></label>`,values:{},
    url:'./customer-contacts',data:{action:'add',customer},
    idOf:result=>Number(result.headers.get('Contact-Id')),same:'contact',has:contact,keep:(id,values)=>{contacts=[...contacts,{id,customer_id:customer,version:1,...values}]},
    pick:'이 담당자 선택',unread:'담당자를 불러오지 못했습니다. 새로고침해 확인해 주세요.',added:({name})=>`‘${name}’ 담당자를 추가했습니다.`,
    unsure:'저장 결과를 확인하지 못했습니다. 고객사 상세를 새로고침해 확인해 주세요.',done})
  // 고객사를 고르는 화면에 두는 단추. 고객사 권한이 없으면 두지 않는다. name은 찾던 말, done은 고른 고객사를 받는다.
  const addButton=()=>can('customers')?'<button type="button" class="quiet addCustomer">＋ 고객사 추가</button>':''
  function bindAdd(el,name,done){
    const button=el.querySelector('.addCustomer')
    if(button)button.onclick=()=>openEditor({name:name(),done})
  }
  // 저장하면 화면을 다시 그려 그사이 적은 값이 사라지므로, 답을 기다리고 다시 그릴 때까지 지금 화면 전체를 잠근다. 푸는 함수를 돌려준다.
  function freeze(){
    const parts=[...host.children]
    for(const el of parts)el.inert=true
    return ()=>{for(const el of parts)el.inert=false}
  }
  // 고객사 상세의 저장
  async function send(url,data,status){
    const redraw=redrawHere(),release=freeze()
    try{
      const result=await fetch(url,{method:'POST',body:JSON.stringify(data)})
      if(!result.ok)return tell(status,await reason(result,'저장하지 못했습니다. 새로고침해 확인해 주세요.'))
      await redraw()
    }catch(error){tell(status,error.saved||'저장 결과를 확인하려면 새로고침해 주세요.')}
    finally{release()}
  }
  // 고객사 상세의 담당자 표. 한 번에 한 줄만 고친다.
  function bindContacts(form,id){
    const body=form.querySelector('tbody'),status=form.querySelector('[role=status]'),own=()=>contactsIn(id)
    let editing,saving=false
    const barred=can('customers')?'':'disabled'
    const field=name=>form.elements[name],names=['name','address','phone']
    const changed=()=>!!editing&&(names.some(name=>field(name).value!==editing[name]))
    function draw(){
      body.innerHTML=own().map(c=>`<tr data-contact="${c.id}">${c===editing?
        `<td><input name="name" required maxlength="300" aria-label="담당자 이름"></td><td><input name="address" type="email" maxlength="300" aria-label="메일 주소"></td>
         <td><input name="phone" type="tel" maxlength="50" aria-label="전화번호"></td><td><button>저장</button> <button type="button" class="quiet" data-act="cancel">취소</button></td>`:
        `<td>${safe(c.name)||'<small>이름 없음</small>'}${active(c)?'':' '+stoppedBadge}</td><td>${safe(c.address)}</td><td>${safe(c.phone)}</td>
         <td><button type="button" class="quiet" data-act="edit" ${barred}>고치기</button> <button type="button" class="quiet" data-act="${active(c)?'deactivate':'activate'}" ${barred}>${active(c)?'사용 안 함':'다시 사용'}</button> <button type="button" class="quiet" data-act="remove" ${barred}>삭제</button></td>`}</tr>`).join('')
      if(!editing)return
      for(const name of names)field(name).value=editing[name]
      field('name').focus()
    }
    async function save(data){
      saving=true
      await send('./customer-contacts',data,status)
      saving=false
    }
    form.onsubmit=event=>{
      event.preventDefault()
      save({contact:editing.id,version:editing.version,action:'edit',...Object.fromEntries(names.map(name=>[name,field(name).value]))})
    }
    form.onclick=event=>{
      const {act}=event.target.dataset,c=act&&own().find(c=>c.id===Number(event.target.closest('tr').dataset.contact))
      if(!act)return
      // 삭제하거나 사용 여부를 바꿔도 화면을 다시 그리므로 고치던 값이 사라진다.
      if(act!=='cancel'&&changed()&&!confirm('고치던 담당자가 있습니다. 저장하지 않고 넘어갈까요?'))return
      const asks={remove:'담당자를 삭제할까요? 견적이나 발주에 이은 적이 있는 담당자는 삭제할 수 없으니 [사용 안 함]을 눌러 주세요.',
        deactivate:'담당자를 더 사용하지 않을까요? 담당자를 고르거나 메일 주소로 찾을 때 나오지 않습니다. 이미 이어진 견적과 발주는 그대로입니다.',activate:''}
      if(act in asks){
        if(!asks[act]||confirm(`‘${c.name||c.address}’ ${asks[act]}`))save({contact:c.id,version:c.version,action:act})
        return
      }
      editing=act==='edit'?c:undefined
      status.textContent=''
      draw()
      if(!editing)body.querySelector(`[data-contact="${c.id}"] [data-act=edit]`).focus()
    }
    setUnsaved(()=>changed()&&(saving?'saving':true))
    draw()
  }
  function render(id,list){
    const {rows,products,kits}=getRelatedData()
    function relations(c){
      const requests=list.filter(r=>r.customer_id===c.id)
      // 메일함에서 고객사 이름으로 찾을 때와 같이 보낸 회사와 이어진 모든 업무의 고객사를 본다.
      const mails=rows.filter(r=>r.sender_company_id===c.id||r.works.some(w=>w.customer.id===c.id))
      const items=products.filter(p=>p.customer_id===c.id)
      return {mails,requests,items}
    }
    if(!id){
      host.innerHTML=`<div class="productTitle"><h1>고객사 목록 <span>${customers.length}</span></h1><button type="button" id="newCustomer" ${can('customers')?'':'disabled'}>＋ 고객사 추가</button></div><div id="list"></div>`
      host.querySelector('#newCustomer').onclick=()=>openEditor({done:added=>{location.hash='customers/'+added}})
      searchList(host.querySelector('#list'),{page:'customers',name:'고객사',hint:'고객사명',list:customers,texts:c=>[c.name,active(c)?'':'사용 안 함'],
        none:'<section class="empty">등록된 고객사가 없습니다.</section>',
        draw:found=>`<section><table><tr><th>고객사명</th><th>메일</th><th>견적요청</th><th>제품</th></tr>
        ${found.map(c=>{
          const {mails,requests,items}=relations(c)
          return `<tr><td>${link(c.id,c.name)}${active(c)?'':' '+stoppedBadge}</td><td>${mails.length}건</td>
            <td>${requests.length}건</td><td>${items.length}개</td></tr>`
        }).join('')}</table></section>`})
      return
    }
    const c=customers.find(c=>c.id===Number(id))
    if(!c){location.hash='customers';return}
    const {mails,requests,items}=relations(c)
    function group(title,entries,content){
      return `<h3>${title} <span>${entries.length}</span></h3>
        <section>${entries.length?content:'<div class="empty">연결된 항목이 없습니다.</div>'}</section>`
    }
    const people=contactsIn(c.id),barred=can('customers')?'':'disabled'
    const mailTable=`<table><tr><th>보낸 사람</th><th>발신 회사</th><th>제목</th><th>수신 시각</th></tr>
      ${mails.map(m=>`<tr><td>${safe(m.sender)}</td><td>${safe(m.company)}</td>
        <td><a href="#mail/${m.id}">${safe(m.title)}</a></td><td>${safe(m.time)}</td></tr>`).join('')}</table>`
    host.innerHTML=`<h1>고객사 상세</h1>
      <section class="detail">${backLink('customers')}<h2>${safe(c.name)}${active(c)?'':' '+stoppedBadge}</h2><div><button type="button" class="quiet addCustomer" id="renameCustomer" ${barred}>이름 고치기</button>
        <button type="button" class="quiet addCustomer" id="customerState" ${barred}>${active(c)?'사용 안 함':'다시 사용'}</button> <small role="status"></small></div>
        ${active(c)?'':'<small class="note">사용하지 않는 고객사라 새 견적요청, 견적, 발주, 제품에서 고를 수 없습니다. 진행 중인 업무는 이어서 할 수 있습니다.</small>'}</section>
      <div class="productTitle"><h3>담당자 <span>${people.length}</span></h3><button type="button" id="newContact" ${barred}>＋ 담당자 추가</button></div>
      <section>${people.length?`<form class="contacts"><table><thead><tr><th>이름</th><th>메일 주소</th><th>전화번호</th><th>관리</th></tr></thead><tbody></tbody></table><small role="status"></small></form>`:
        '<div class="empty">저장된 담당자가 없습니다. 여기에서 추가하거나 받은 메일을 견적요청이나 발주로 올릴 때 저장합니다.</div>'}</section>
      ${group('연결된 메일',mails,mailTable)}
      ${group('연결된 견적요청',requests,quoteTable(requests))}
      <div class="productTitle"><h3>보유 제품 <span>${items.length}</span></h3><button class="newProduct" ${can('products')&&active(c)?'':'disabled'}>＋ 제품 등록</button></div>
      <section>${items.length?productTable(items,requests):'<div class="empty">등록된 제품이 없습니다.</div>'}</section>
      <h3>보유 키트</h3>${kits.some(k=>k.customer_id===c.id)?kitTable(kits.filter(k=>k.customer_id===c.id)):'<section class="empty">등록된 키트가 없습니다.</section>'}`
    function changeState(){
      if(active(c)&&!confirm(`‘${c.name}’ 고객사를 더 사용하지 않을까요? 새 견적요청, 견적, 발주, 제품에서 고를 수 없습니다. 이미 이어진 업무와 담당자는 그대로입니다.`))return
      send('./customer-states',{customer:c.id,version:c.version,active:!active(c)},host.querySelector('.detail [role=status]'))
    }
    for(const [button,open] of [['#renameCustomer',()=>openEditor({customer:c})],['#customerState',changeState],['#newContact',()=>openContact({customer:c.id})]])host.querySelector(button).onclick=()=>{
      if(unsaved())return alert('저장하지 않은 내용이 있습니다. 먼저 저장해 주세요.')
      open()
    }
    if(people.length)bindContacts(host.querySelector('.contacts'),c.id)
    host.querySelector('.newProduct').onclick=()=>openProductDialog({customer:c.id})
  }
  return {replace:(data,people)=>{customers=data;contacts=people},get,active:id=>active(get(id)),search,link,options,sentBy,senderName,suggest,contactsAt,contactsIn,near,contact,contactChoice,contactPicker,contactSelect,addContactButton,openContact,addButton,bindAdd,render}
}
