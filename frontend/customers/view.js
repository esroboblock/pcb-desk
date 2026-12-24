// 고객사 데이터는 이 인스턴스만 보관하고 다른 화면은 공개 함수를 사용한다.
export function createCustomersView({host,getRelatedData,safe,hasWords,searchList,backLink,
  quoteTable,productTable,kitTable,can,openProductDialog}){
  let customers=[]
  const get=id=>customers.find(c=>c.id===id)
  const search=words=>customers.filter(c=>hasWords(words,[c.name]))
  const link=(id,name)=>`<a href="#customers/${id}">${safe(name)}</a>`
  const options=selected=>customers.map(c=>`<option value="${c.id}" ${c.id===selected?'selected':''}>${safe(c.name)}</option>`).join('')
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
    const mailTable=`<table><tr><th>보낸 사람</th><th>발신 회사</th><th>제목</th><th>수신 시각</th></tr>
      ${mails.map(m=>`<tr><td>${safe(m.sender)}</td><td>${safe(m.company)}</td>
        <td><a href="#mail/${m.id}">${safe(m.title)}</a></td><td>${safe(m.time)}</td></tr>`).join('')}</table>`
    host.innerHTML=`<h1>고객사 상세</h1>
      <section class="detail">${backLink('customers')}<h2>${safe(c.name)}</h2></section>
      ${group('연결된 메일',mails,mailTable)}
      ${group('연결된 견적요청',requests,quoteTable(requests))}
      <div class="productTitle"><h3>보유 제품 <span>${items.length}</span></h3><button class="newProduct" ${can('products')?'':'disabled'}>＋ 제품 등록</button></div>
      <section>${items.length?productTable(items,requests):'<div class="empty">등록된 제품이 없습니다.</div>'}</section>
      <h3>보유 키트</h3>${kits.some(k=>k.customer_id===c.id)?kitTable(kits.filter(k=>k.customer_id===c.id)):'<section class="empty">등록된 키트가 없습니다.</section>'}`
    host.querySelector('.newProduct').onclick=()=>openProductDialog({customer:c.id})
  }
  return {replace:data=>{customers=data},get,search,link,options,render}
}
