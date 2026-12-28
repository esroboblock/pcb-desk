// 누구나 쓰는 메일의 도메인. 같아도 같은 회사라고 볼 수 없다.
const personalDomains=['naver.com','gmail.com','daum.net','hanmail.net','nate.com','kakao.com','hotmail.com','outlook.com','live.com',
  'yahoo.com','yahoo.co.kr','icloud.com','me.com']
// 고객사 데이터는 이 인스턴스만 보관하고 다른 화면은 공개 함수를 사용한다.
export function createCustomersView({host,getRelatedData,safe,hasWords,searchList,backLink,
  quoteTable,productTable,kitTable,can,openProductDialog,reason,redrawHere,tell,setUnsaved}){
  let customers=[],contacts=[]
  const get=id=>customers.find(c=>c.id===id)
  const search=words=>customers.filter(c=>hasWords(words,[c.name]))
  const link=(id,name)=>`<a href="#customers/${id}">${safe(name)}</a>`
  const options=selected=>customers.map(c=>`<option value="${c.id}" ${c.id===selected?'selected':''}>${safe(c.name)}</option>`).join('')
  // 저장한 담당자는 메일 주소 전체가 같을 때만 같은 사람이다. 서버는 주소를 소문자로 저장한다.
  const addressOf=m=>(m?.sender_address||'').trim().toLowerCase()
  const contactsOf=m=>contacts.filter(c=>c.address===addressOf(m))
  // 메일을 보낸 고객사 담당자의 이름. 그 고객사에 저장한 이름이 먼저다.
  const senderName=(id,m)=>contactsOf(m).find(c=>c.customer_id===id)?.name||m?.sender||''
  function namesOf(list){
    const names=customers.filter(c=>list.some(k=>k.customer_id===c.id)).map(c=>c.name)
    return names.slice(0,3).join(', ')+(names.length>3?` 외 ${names.length-3}곳`:'')
  }
  // 메일을 열 때 골라 둘 고객사(id)와 알릴 글. 한 고객사에만 저장된 주소일 때만 골라 두고, 나머지는 후보로 알리기만 한다.
  function suggest(m){
    const known=contactsOf(m),domain=addressOf(m).split('@')[1]
    if(known.length===1)return {id:known[0].customer_id,note:`저장된 담당자라 골라 두었습니다: ${namesOf(known)}${known[0].name&&' · '+known[0].name}`}
    if(known.length)return {note:`여러 고객사의 담당자로 저장된 주소입니다. 고객사를 골라 주세요: ${namesOf(known)}`}
    const near=domain&&!personalDomains.includes(domain)?contacts.filter(c=>c.address.endsWith('@'+domain)):[]
    return {note:near.length?`메일 주소의 도메인이 같은 담당자가 있는 고객사입니다. 확인하고 골라 주세요: ${namesOf(near)}`:''}
  }
  /* 메일을 보낸 주소를 고객사의 담당자로 저장할지 고르는 칸. show에 고른 고객사를 알리고 value로 읽는다. 물을 것이 없으면 숨긴다.
     given은 앞 화면에서 고른 값이고, picked는 처음 값에서 바꿨을 때만 그 값을 돌려준다. */
  function contactChoice(el,m,given){
    let shown=null
    const box=()=>el.querySelector('input')
    function show(id){
      if(id===shown)return
      shown=id
      const c=get(id),known=contactsOf(m),others=known.filter(k=>k.customer_id!==id)
      el.hidden=!c||!addressOf(m)||others.length<known.length
      el.innerHTML=el.hidden?'':`<label><input type="checkbox" ${given??!others.length?'checked':''}> 이 주소(${safe(addressOf(m))})를 ${safe(c.name)}의 담당자로 저장</label>
        ${others.length?`<small>${safe(namesOf(others))}의 담당자로 저장된 주소입니다.</small>`:''}`
      if(c)given=undefined
    }
    return {show,value:()=>!!box()?.checked,picked:()=>box()&&box().checked!==box().defaultChecked?box().checked:null}
  }
  // 고객사 상세의 담당자 표. 한 번에 한 줄만 고친다.
  function bindContacts(form,id){
    const body=form.querySelector('tbody'),status=form.querySelector('[role=status]'),own=()=>contacts.filter(c=>c.customer_id===id)
    let editing,saving=false
    const barred=can('customers')?'':'disabled'
    const field=name=>form.elements[name]
    const changed=()=>!!editing&&(field('name').value!==editing.name||field('address').value!==editing.address)
    function draw(){
      body.innerHTML=own().map(c=>`<tr data-contact="${c.id}">${c===editing?
        `<td><input name="name" required maxlength="300" aria-label="담당자 이름"></td><td><input name="address" type="email" required maxlength="300" aria-label="메일 주소"></td>
         <td><button>저장</button> <button type="button" class="quiet" data-act="cancel">취소</button></td>`:
        `<td>${safe(c.name)||'<small>이름 없음</small>'}</td><td>${safe(c.address)}</td>
         <td><button type="button" class="quiet" data-act="edit" ${barred}>고치기</button> <button type="button" class="quiet" data-act="remove" ${barred}>삭제</button></td>`}</tr>`).join('')
      if(!editing)return
      for(const name of ['name','address'])field(name).value=editing[name]
      field('name').focus()
    }
    async function save(data){
      const redraw=redrawHere()
      form.inert=saving=true
      try{
        const result=await fetch('./customer-contacts',{method:'POST',body:JSON.stringify(data)})
        if(!result.ok)return tell(status,await reason(result,'저장하지 못했습니다. 새로고침해 확인해 주세요.'))
        await redraw()
      }catch{tell(status,'저장 결과를 확인하려면 새로고침해 주세요.')}
      finally{form.inert=saving=false}
    }
    form.onsubmit=event=>{
      event.preventDefault()
      save({contact:editing.id,version:editing.version,action:'edit',name:field('name').value,address:field('address').value})
    }
    form.onclick=event=>{
      const {act}=event.target.dataset,c=act&&own().find(c=>c.id===Number(event.target.closest('tr').dataset.contact))
      if(!act)return
      // 삭제해도 화면을 다시 그리므로 고치던 값이 사라진다.
      if(act!=='cancel'&&changed()&&!confirm('고치던 담당자가 있습니다. 저장하지 않고 넘어갈까요?'))return
      if(act==='remove'){
        if(confirm(`‘${c.name||c.address}’ 담당자를 삭제할까요? 이미 만든 견적서와 메일은 그대로입니다.`))save({contact:c.id,version:c.version,action:'remove'})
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
      const mails=rows.filter(r=>r.sender_company_id===c.id || r.customer_id===c.id)
      const items=products.filter(p=>p.customer_id===c.id)
      return {mails,requests,items}
    }
    if(!id){
      host.innerHTML=`<h1>고객사 목록 <span>${customers.length}</span></h1><div id="list"></div>`
      searchList(host.querySelector('#list'),{page:'customers',name:'고객사',hint:'고객사명',list:customers,texts:c=>[c.name],
        none:'<section class="empty">등록된 고객사가 없습니다.</section>',
        draw:found=>`<section><table><tr><th>고객사명</th><th>메일</th><th>견적요청</th><th>제품</th></tr>
        ${found.map(c=>{
          const {mails,requests,items}=relations(c)
          return `<tr><td>${link(c.id,c.name)}</td><td>${mails.length}건</td>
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
    const people=contacts.filter(k=>k.customer_id===c.id)
    const mailTable=`<table><tr><th>보낸 사람</th><th>발신 회사</th><th>제목</th><th>수신 시각</th></tr>
      ${mails.map(m=>`<tr><td>${safe(m.sender)}</td><td>${safe(m.company)}</td>
        <td><a href="#mail/${m.id}">${safe(m.title)}</a></td><td>${safe(m.time)}</td></tr>`).join('')}</table>`
    host.innerHTML=`<h1>고객사 상세</h1>
      <section class="detail">${backLink('customers')}<h2>${safe(c.name)}</h2></section>
      <h3>담당자 <span>${people.length}</span></h3>
      <section>${people.length?`<form class="contacts"><table><thead><tr><th>이름</th><th>메일 주소</th><th>관리</th></tr></thead><tbody></tbody></table><small role="status"></small></form>`:
        '<div class="empty">저장된 담당자가 없습니다. 받은 메일을 견적요청이나 발주로 올릴 때 저장합니다.</div>'}</section>
      ${group('연결된 메일',mails,mailTable)}
      ${group('연결된 견적요청',requests,quoteTable(requests))}
      <div class="productTitle"><h3>보유 제품 <span>${items.length}</span></h3><button class="newProduct" ${can('products')?'':'disabled'}>＋ 제품 등록</button></div>
      <section>${items.length?productTable(items,requests):'<div class="empty">등록된 제품이 없습니다.</div>'}</section>
      <h3>보유 키트</h3>${kits.some(k=>k.customer_id===c.id)?kitTable(kits.filter(k=>k.customer_id===c.id)):'<section class="empty">등록된 키트가 없습니다.</section>'}`
    if(people.length)bindContacts(host.querySelector('.contacts'),c.id)
    host.querySelector('.newProduct').onclick=()=>openProductDialog({customer:c.id})
  }
  return {replace:(data,people)=>{customers=data;contacts=people},get,search,link,options,senderName,suggest,contactChoice,render}
}
