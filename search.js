// 목록에서 찾기와 거르기. 찾는 말과 거르기는 주소 끝에 ?q=…&state=…로 남긴다.
let shownHash=''
const route=()=>location.hash.slice(1).split('?')[0].split('/')
// 탭마다 마지막에 본 찾기. 상세에서 목록으로 돌아가는 링크가 이어 쓴다.
const searched={}

// 띄어 쓴 낱말이 모두 들어 있는지 본다. 대소문자는 구분하지 않는다.
const plainText=text=>String(text).normalize('NFC').toLowerCase()
function hasWords(words,texts){
  const text=plainText(texts.filter(Boolean).join('\n'))
  return plainText(words).split(/\s+/).every(word=>text.includes(word))
}
// 제품 찾기의 규칙. 제품명, 코드, 재질은 띄어쓰기와 붙임표, 밑줄이 달라도 같은 것으로 보고 칸마다 따로 비교한다.
const crossed=text=>plainText(text).replace(/[×*]/g,'x')
const nameKey=text=>crossed(text).replace(/[\s_-]+/g,'')
// 층수, 두께, 크기는 앞에서부터 맞아야 한다. '4층'으로 14층을, '1.6'으로 11.6 mm를 찾지 않는다.
// 제품명에 숫자가 많으므로 크기는 '100x'처럼 x를 적은 낱말만 비교한다.
const matchesProduct=(words,p)=>matchesSpec(words,[p.name,p.code,p.material],p)
// names는 글자 어디든, 층수와 두께, more는 앞에서부터 비교한다.
function matchesSpec(words,names,p,more=[]){
  names=names.filter(Boolean)
  const specs=[p.layers&&p.layers+'층',p.thickness&&p.thickness+'mm',...more].filter(Boolean).map(crossed),size=p.width?`${p.width}x${p.height}mm`:''
  return crossed(words).trim().replace(/(\d)\s*x\s*(?=\d|$)/g,'$1x').replace(/(\d)\s+(?=층|mm|oz)/g,'$1').split(/\s+/).every(word=>{
    const key=nameKey(word)
    return specs.some(text=>text.startsWith(word))||word.includes('x')&&size.startsWith(word)||names.some(text=>key?nameKey(text).includes(key):crossed(text).includes(word))
  })
}
// 마지막 글자에 받침이 있으면 앞의 조사를, 없으면 뒤의 조사를 붙인다.
function josa(word,closed,open){
  const last=word.normalize('NFC').at(-1),code=last.charCodeAt(0)-0xac00
  return word+((code>=0&&code<11172?code%28:/[ㄱ-ㅎ0136-8lmnr]/i.test(last))?closed:open)
}
const having=words=>`'${josa(words,"'이","'가")} 든 `
/* 목록 위에 찾기 칸을 둔다. 치는 동안에는 표만 다시 그려 한글 조합과 초점이 끊기지 않게 한다.
   같은 자리에 다시 부르면 찾기 칸은 그대로 두고 목록만 바꾼다. more는 찾을 때 더 읽을 것이 있으면 읽고 true를 준다. */
function searchList(host,{page,name,hint,list,texts,states=[],stateOf,draw,none,more,failed}){
  shownHash=location.hash
  if(!host.querySelector('.search'))host.innerHTML=`<form class="search" role="search"><input type="search" autocomplete="off" aria-label="${name} 찾기" placeholder="${hint}">
    ${states.map(s=>`<button type="button" class="filter" value="${s}">${s} <b></b></button>`).join('')}
    <button type="button" class="all">모두 보기</button></form><div class="results"></div>`
  const form=host.querySelector('.search'),input=form.querySelector('input'),all=form.querySelector('.all'),results=host.querySelector('.results')
  const filters=[...form.querySelectorAll('.filter')],query=new URLSearchParams(location.hash.split('?')[1])
  const read=()=>list.map(row=>({row,text:texts(row).filter(Boolean).join('\n')}))
  let entries=read(),notice=''
  let state=states.find(s=>s===query.get('state'))||''
  if(input.value!==(query.get('q')||''))input.value=query.get('q')||''
  form.hidden=!list.length
  function show(){
    const words=input.value.trim(),hits=entries.filter(e=>hasWords(words,[e.text])).map(e=>e.row)
    const found=state?hits.filter(row=>stateOf(row)===state):hits
    for(const button of filters){
      button.querySelector('b').textContent=hits.filter(row=>stateOf(row)===button.value).length
      button.setAttribute('aria-pressed',button.value===state)
    }
    all.hidden=!words&&!state
    const next=new URLSearchParams({...words&&{q:input.value},...state&&{state}}).toString()
    searched[page]=next&&'?'+next
    results.innerHTML=(words?notice:'')+(found.length?draw(found):!list.length?none:`<p class="empty">${words&&safe(having(words))}${
      !state?josa(name,'이','가'):words?`${name} 가운데 '${josa(state,"'은","'는")}`:`'${state}'인 ${josa(name,'이','가')}`} 없습니다.</p>`)
    if(words&&more&&!notice)more().then(added=>{if(added)again()},()=>{
      notice=failed
      again()
    })
  }
  function again(){
    if(input.oninput!==change)return
    entries=read()
    show()
  }
  function change(){
    // 다른 화면으로 옮기는 중이면 그 주소를 건드리지 않는다.
    if(location.hash!==shownHash)return
    show()
    history.replaceState(null,'',location.hash.split('?')[0].replace(/^#?/,'#')+searched[page])
    shownHash=location.hash
  }
  input.oninput=change
  form.onsubmit=event=>event.preventDefault()
  for(const button of filters)button.onclick=()=>{
    state=state===button.value?'':button.value
    change()
  }
  all.onclick=()=>{
    input.value=state=''
    change()
    input.focus()
  }
  show()
}
