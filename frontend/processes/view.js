// 공정 탭. 사양서의 QR을 찍거나 작지번호를 입력해 지금 있는 공정을 기록하고, 공정마다 있는 사양서와 찍은 사양서의 양식을 보인다.
const shortTime=text=>text.slice(5)
const deviceKey='pcb-desk-process'
const noAnswer='서버의 답을 받지 못했습니다.'
const notKnown={look:'no',title:'기록됐는지 알 수 없습니다. 다시 찍어 주세요.',note:`${noAnswer} 이미 기록됐으면 다시 찍어도 겹치지 않습니다.`}
const tooLate={look:'no',title:'기록하지 않았습니다. 다시 찍어 주세요.',note:'앞에 찍은 것의 답이 늦어 5초가 넘도록 보내지 못했습니다.'}
const pickingNow={look:'picking',title:'공정을 고르는 동안 찍은 것은 받지 않습니다.',note:'그동안 찍은 것이 있으면 목록을 닫고 다시 찍어 주세요.'}
const scanLimit=8000,sendLimit=5000,boardGap=2000,boardLimit=4000
// 같은 작지번호인지. 한글로 찍힌 글자는 어느 영문자인지 따지지 않고 나머지만 견준다.
function sameNumber(...texts){
  const [a,b]=texts.map(text=>text.normalize('NFKD').trim().toUpperCase()),rest=text=>text.replace(/[^\d-]+/g,'?')
  return a===b||/[\u1100-\u11ff]/.test(a+b)&&rest(a)===rest(b)
}

// 공정의 이름과 순서는 이 안에만 둔다. 다른 화면은 돌려주는 함수를 쓴다.
// paper는 사양서의 양식을 그리는 함수다.
export function createProcessesView({host:page,dialog,safe,can,reason,paper}){
  let processes=[]
  const processName=code=>processes.find(p=>p.code===code)?.name||code
  // 사양서가 지금 있는 공정과 들어온 시각
  const place=s=>`<em class="placeText">${safe(processName(s.process))}</em> ${s.entered}`

  // 결과와 보내는 줄은 화면을 떠났다 돌아와도 이어지게 여기에 하나만 둔다. 맨 앞이 크게 보이는 결과다.
  // unrecorded는 기록하지 못한 찍기다. 같은 번호를 기록하거나 사람이 지울 때까지 밀어내지 않는다.
  let results=[],sending=Promise.resolve(),latest,fresh=false,picking=false,screen
  // below를 주면 맨 앞이 아니라 그만큼 아래에 둔다.
  function tell(entry,below=0){
    results.splice(below,0,entry)
    picking=false
    settle(entry)
  }
  function settle(entry){
    // 기록했으면 같은 번호의 앞선 실패를 지운다. 다시 실패했으면 앞의 것을 지워 번호마다 하나만 남긴다.
    const recorded=entry.process&&entry.sheet
    if(recorded||entry.unrecorded)results=results.filter(r=>r===entry||!(recorded?r.look==='no':r.unrecorded)||!sameNumber(r.typed,recorded?entry.sheet.number:entry.typed))
    screen.drawResults()
  }
  // 답을 받지 못한 찍기가 있으면 닫거나 새로고침할 때 묻는다.
  addEventListener('beforeunload',event=>{if(results.some(r=>r.look==='wait'&&r.process))event.preventDefault()})

  // 화면을 떠나거나 다시 그리면 앞의 화면이 문서에 건 것을 거둔다.
  let life=new AbortController()
  function render(){
    page.innerHTML=`<h1>공정</h1><section class="scanPanel">
        <div class="scanTop"><label>이 기기의 공정<select><option value="">공정을 골라 주세요</option>${processes.map(p=>`<option value="${p.code}">${safe(p.name)}</option>`).join('')}</select></label>
        <form class="scanForm"><input autocomplete="off" autocapitalize="off" spellcheck="false" aria-label="작지번호" placeholder="사양서의 QR을 찍거나 작지번호를 입력해 주세요">
          <button class="record">기록</button><button type="button" class="quiet">찾기</button></form></div>
        <small class="switched" role="status"></small>
        <div class="scanResult" role="status"></div></section>
      <p class="boardNote" role="status"></p><div class="board"></div><section class="foundSheet" hidden></section>`
    const here=page.querySelector('.scanPanel select'),switched=page.querySelector('.switched'),form=page.querySelector('.scanForm')
    const box=form.querySelector('input'),record=form.querySelector('.record'),answers=page.querySelector('.scanResult')
    const host=page.querySelector('.board'),note=page.querySelector('.boardNote'),found=page.querySelector('.foundSheet')
    let places,version,composing=false,watching=0,timer
    // 아래에 양식으로 보이는 사양서와 그린 내용
    let shown,drawn,answered
    picking=false
    // 앞의 화면에서 찍은 것은 그 뒤에 고쳤을 수 있으므로 돌아온 화면에는 글만 보이고 모델과 양식은 보이지 않는다.
    for(const r of results)r.past=!!r.sheet
    // 사양서가 지금 있는 자리. 현황이 답보다 새것이면 현황을, 아니면 답을 따르므로 늦게 온 답이 새 자리를 덮지 않는다.
    const placeNow=s=>version>=s.board?places.find(p=>p.sheet===s.sheet)||{}:s

    // 기록할 권한이 없으면 공정을 고르지 못하게 해 찾기와 현황만 남긴다. 이 기기에서 고른 공정은 지우지 않는다.
    const editable=can('processes')
    if(editable)here.value=localStorage.getItem(deviceKey)||''
    else{
      here.options[0].text='조회 전용'
      here.disabled=true
      switched.textContent='조회 전용입니다. 기록하거나 뺄 권한이 없어 찾기와 현황만 볼 수 있습니다.'
    }
    if(here.selectedIndex<0)here.value=''
    function choose(){
      record.hidden=!here.value
      here.classList.toggle('unset',editable&&!here.value)
    }
    let chosen=here.value
    here.onchange=()=>{
      const name=code=>code?processName(code):'고르지 않음'
      switched.textContent=`공정을 바꿨습니다: ${name(chosen)} → ${name(here.value)}. ${here.value?`이제 찍으면 ${name(here.value)}에 기록합니다.`:'고르기 전에는 찾기만 됩니다.'}`
      chosen=here.value
      localStorage.setItem(deviceKey,chosen)
      choose()
      drawBoard()
      box.focus()
    }

    // 목록을 펼친 동안 찍은 글자는 이 페이지에 오지 않는다. 앞의 결과를 보고 기록된 줄 알지 않게 다음에 찍을 때까지 크게 알린다.
    function warnPicking(){
      picking=true
      drawResults()
    }
    here.onmousedown=event=>{if(!event.button)warnPicking()}
    here.onkeydown=event=>{if([' ','Enter','F4','ArrowUp','ArrowDown'].includes(event.key))warnPicking()}

    // 찾기의 결과 글은 자리가 바뀌면 따라 바뀐다. 찍기의 결과 글은 그때 일어난 일이라 그대로 둔다.
    function wording(r){
      if(r.look!=='find'||!r.sheet)return r
      if(r.sheet.recalled)return {...r,title:'회수한 사양서입니다. 공정에 넣지 마세요.',note:`회수한 시각 ${shortTime(r.sheet.recalled)}. ${r.note}`}
      const {process,entered}=placeNow(r.sheet)
      return {...r,title:process?`지금 ${processName(process)}에 있습니다.`:'어느 공정에도 없습니다.',note:(process?`들어온 시각 ${shortTime(entered)}. `:'')+r.note}
    }
    function drawResults(){
      // 잇달아 찍으면 오래된 것부터 밀어낸다. 기록하지 못한 찍기와 답을 기다리는 것, 나머지 가운데 가장 새로운 둘은 남긴다.
      while(results.length>4){
        const others=results.filter(r=>!r.unrecorded).slice(2),old=others.findLast(r=>!['wait','no'].includes(r.look))||others.findLast(r=>r.look==='no')
        if(!old)break
        results.splice(results.indexOf(old),1)
      }
      const earlier=results.slice(picking?0:1),now=picking?pickingNow:results[0]&&wording(results[0])
      if(!now)return
      const s=now.sheet,packed=earlier.filter(r=>r.unrecorded).slice(3)
      const forget=r=>r.unrecorded?`<button type="button" class="forget" data-at="${results.indexOf(r)}" title="지우기" aria-label="${safe(r.typed)} 지우기">×</button>`:''
      const line=r=>{
        const {look,title,note}=wording(r)
        return `<li class="${look}">${safe(r.sheet?.number||r.typed)}　${safe(title)}　${safe(note||'')}${forget(r)}</li>`
      }
      const next=`<div class="${now.look}"><header><b>${safe(now.title)}</b><strong>${safe(s?.number||now.typed||'')}</strong>${s?`<a href="#specs/${s.sheet}">사양서 열기 →</a>`:''}</header><p>${safe(now.note||'')}</p>
        ${s&&!now.past?`<div class="scanned"><table><tr><th>고객사</th><th>모델</th><th>수량</th><th>납기</th></tr>${s.rows.map(({cells:m},i)=>`<tr><td>${i?'':safe(s.head.cells.company||'')}</td><td>${safe(m.name||'')}</td><td>${safe(m.quantity||'')}</td><td>${safe(m.due||'')}</td></tr>`).join('')}</table></div>`:''}</div>
        ${earlier.length?`<ol>${earlier.filter(r=>!packed.includes(r)).map(line).join('')}${packed.length?
          `<li class="no packed">그 밖에 기록하지 못한 번호 ${packed.length}개${packed.map(r=>`<span>${safe(r.typed)}${forget(r)}</span>`).join('')}</li>`:''}</ol>`:''}`
      if(next!==answered)answers.innerHTML=answered=next
      drawSheet(now)
    }
    answers.onclick=event=>{
      const button=event.target.closest('.forget')
      if(!button)return
      results.splice(Number(button.dataset.at),1)
      drawResults()
      box.focus()
    }
    // 크게 보이는 결과의 사양서를 보인다. 답을 기다리거나 공정을 고르는 동안은 앞의 것을 흐리게 두고, 찾지 못했거나 거절되면 지운다.
    function drawSheet({look,sheet,taken,past}){
      const waiting=look==='wait'||look==='picking'
      found.classList.toggle('waiting',waiting)
      if(waiting||taken&&taken===shown?.sheet)return
      shown=past?undefined:sheet
      found.hidden=!shown
      const next=shown?`<div class="foundHead"><strong>${safe(shown.number)}</strong><p></p><a href="#specs/${shown.sheet}">사양서 열기 →</a>
        <a href="#specs/${shown.sheet}/print" target="_blank">사양서 보기 · PDF ↗</a></div><div class="specArea"><div class="specPaper">${paper(shown)}</div></div>`:''
      if(next!==drawn)found.innerHTML=drawn=next
      drawPlace()
    }
    // 현황이 바뀌면 지금 공정만 고친다. 양식은 다시 그리지 않는다.
    function drawPlace(){
      if(!shown)return
      const now=placeNow(shown)
      found.querySelector('p').innerHTML=shown.recalled?`<b>회수</b> ${shown.recalled}`:`<b>지금 공정</b> ${now.process?place(now):'없음'}`
    }
    // 서버가 적은 까닭이 있으면 그대로 보인다. 없으면 중간에서 온 답일 수 있어 기록됐는지 모른다.
    async function ask(url,options,failed){
      try{
        const result=await fetch(url,{...options,signal:AbortSignal.timeout(scanLimit)})
        if(result.ok)return {sheet:await result.json()}
        const why=await reason(result,'')
        return why?{look:'no',title:options?'기록하지 않았습니다.':'찾지 못했습니다.',note:why}:failed
      }catch{return failed}
    }
    async function put(text,process){
      const answer=await ask('./process-scan',{method:'POST',body:JSON.stringify({text,process})},notKnown),s=answer.sheet
      if(!s)return answer
      const name=processName(s.process)
      return {sheet:s,...{
        '들어옴':{look:'in',title:`${name}에 들어왔습니다.`,note:`들어온 시각 ${shortTime(s.entered)}`},
        '옮김':{look:'move',title:`${processName(s.came_from)} → ${name}`,note:`옮겨 왔습니다. 들어온 시각 ${shortTime(s.entered)}`},
        '이미 있음':{look:'same',title:`이미 ${name}에 있습니다.`,note:`들어온 시각 ${shortTime(s.entered)}. 바뀐 것은 없습니다.`}
      }[s.result]}
    }
    async function look(text){
      const answer=await ask('./process-find/'+encodeURIComponent(text),undefined,{look:'no',title:'찾지 못했습니다. 다시 찾아 주세요.',note:noAnswer}),s=answer.sheet
      if(!s)return answer
      return {sheet:s,look:'find',note:`찾기만 하고 기록하지 않았습니다.${!editable?' 기록할 권한이 없습니다.':here.value?'':' 기록하려면 이 기기의 공정을 골라 주세요.'}`}
    }
    function send(process){
      const text=box.value
      if(!text.trim())return
      box.value=''
      const entry={typed:text.trim().slice(0,40),process,look:'wait',title:process?'기록하는 중…':'찾는 중…'},at=Date.now()
      tell(entry)
      // 답이 늦어도 찍은 차례대로 하나씩 보낸다. 오래 밀린 것은 그사이 다른 기기가 옮겼을 수 있어 보내지 않는다.
      sending=sending.then(async()=>{
        Object.assign(entry,await (!process?look(text):Date.now()-at>sendLimit?tooLate:put(text,process)))
        entry.unrecorded=!!process&&!entry.sheet
        settle(entry)
        if(entry.unrecorded||!process)return
        latest=entry.sheet.sheet
        fresh=true
        screen.watch()
      }).catch(reportError)
    }
    box.addEventListener('compositionstart',()=>composing=true)
    box.addEventListener('compositionend',()=>composing=false)
    form.onsubmit=event=>{
      event.preventDefault()
      // 한글을 조합하는 중의 Enter는 글자를 맺기만 한다.
      if(!composing)send(here.value)
      box.focus()
    }
    form.querySelector('.quiet').onclick=()=>{
      send('')
      box.focus()
    }

    function drawBoard(){
      // 다시 그려도 현황의 스크롤과 초점은 그대로 둔다.
      const at=document.activeElement.closest('.board li'),kept=at&&`[data-sheet="${at.dataset.sheet}"] ${document.activeElement.localName}`
      const lists=()=>[...host.querySelectorAll('ol')],tops=lists().map(list=>list.scrollTop)
      const known=processes.map(p=>p.code),groups=Map.groupBy(places||[],p=>p.process)
      // 목록에서 빠진 공정에 남은 사양서도 보인다.
      host.innerHTML=[...known,...[...groups.keys()].filter(code=>!known.includes(code))].map(code=>{
        const own=code===here.value,list=groups.get(code)||[]
        return `<section class="${own?'own':''}" data-process="${safe(code)}"><h2>${safe(processName(code))} <span>${places?list.length:'…'}</span></h2><ol>${list.map(p=>`<li data-sheet="${p.sheet}" class="${p.sheet===latest?'latest':''}"><a href="#specs/${p.sheet}">${safe(p.number)}</a><small>${shortTime(p.entered)}</small>${
          own?`<button type="button" class="takeOut" data-scan="${p.scan}" aria-label="${safe(p.number)} 빼기">×</button>`:''}</li>`).join('')}</ol></section>`
      }).join('')
      lists().forEach((list,i)=>list.scrollTop=tops[i]||0)
      // 방금 찍은 것이 보이게 한다.
      const row=fresh&&host.querySelector('.latest'),list=row&&row.parentElement
      fresh=false
      if(row&&(row.offsetTop<list.scrollTop||row.offsetTop+row.offsetHeight>list.scrollTop+list.clientHeight))list.scrollTop=row.offsetTop
      if(kept)(host.querySelector(kept)||box).focus({preventScroll:true})
    }
    // 번호만 물어 바뀌었을 때만 현황을 받는다. 답이 없으면 멈춘 화면임을 알리고 계속 묻는다.
    async function watch(){
      if(!host.isConnected)return
      const turn=++watching,current=()=>turn===watching&&host.isConnected
      clearTimeout(timer)
      let why=''
      try{
        const result=await fetch('./process-board'+(version===undefined?'':'/'+version),{signal:AbortSignal.timeout(boardLimit)})
        if(!result.ok){
          why=await reason(result,'')
          throw Error()
        }
        const board=result.status===204?null:await result.json()
        if(!current())return
        if(board){
          ({places,version}=board)
          drawPlace()
          drawResults()
        }
        if(board||fresh)drawBoard()
        note.textContent=''
      }catch{
        if(!current())return
        note.textContent=why?`${why} 현황은 멈춰 있습니다.`:'연결이 끊겨 멈춘 화면입니다. 이어지면 저절로 바뀝니다.'
      }
      host.classList.toggle('stopped',!!note.textContent)
      if(!document.hidden)timer=setTimeout(watch,boardGap)
    }
    life.abort()
    const mine=life=new AbortController()
    const listen=(type,heard)=>document.addEventListener(type,event=>form.isConnected?heard(event):mine.abort(),{signal:mine.signal})
    // 스캐너는 글자를 치는 키보드다. 다른 곳을 눌러 커서가 찍는 칸을 떠났어도 찍은 글자를 그 칸으로 보낸다.
    listen('keydown',event=>{
      const typing=event.key.length===1&&event.key!==' '||event.key==='Process'
      if(typing&&!event.ctrlKey&&!event.metaKey&&!event.altKey&&!document.querySelector('dialog[open]')&&!event.target.closest('input,textarea'))box.focus()
    })
    // 보이지 않는 탭에서는 현황을 묻지 않다가 돌아오면 바로 묻는다.
    listen('visibilitychange',()=>{if(!document.hidden)watch()})
    host.onclick=event=>{
      const button=event.target.closest('.takeOut')
      if(button)takeOut(places.find(p=>p.scan===Number(button.dataset.scan)))
    }
    function takeOut(taken){
      const name=processName(taken.process)
      dialog.innerHTML=`<h2 id="deleteHeading">공정에서 빼기</h2><p><b>${safe(taken.number)}</b></p>
        <p>${safe(name)}에서 뺍니다. 빼면 어느 공정에도 없게 되고, 맞는 공정에서 다시 찍으면 들어옵니다.</p><p class="missed" role="status"></p>
        <div class="detailActions"><button type="button" autofocus>취소</button><button type="button" class="confirmDelete">빼기</button></div>`
      const [close,confirmButton]=dialog.querySelectorAll('button')
      // close 이벤트는 다음 화면을 그릴 때 온다. 그사이에 찍은 글자를 잃지 않게 닫자마자 찍는 칸으로 돌린다.
      const leave=()=>{
        document.removeEventListener('keydown',catchScan,true)
        box.focus()
      }
      const shut=()=>{
        dialog.close()
        leave()
      }
      close.onclick=shut
      // 묻는 중에 찍으면 초점이 단추에 있든 창 밖에 있든 빼지도 기록하지도 않고 닫은 뒤 크게 알린다.
      // 빼기를 보낸 뒤에는 뺐는지 아직 모르므로 받지 못했다고만 알리고, 답이 올 때까지 닫지 않는다.
      let typed='',sent=false
      const caught=new Set()
      const catchScan=event=>{
        if(sent&&event.key==='Escape')return event.preventDefault()
        const letter=event.key==='Process'?event.code.replace(/^(Key|Digit)/,''):event.key
        if(event.key==='Enter'&&typed){
          event.preventDefault()
          const number=typed.slice(0,40)
          typed=''
          const entry={typed:number,unrecorded:true,look:'no',title:'기록하지 않았습니다. 다시 찍어 주세요.',
            note:sent?'빼는 중이라 받지 못했습니다.':'빼기를 묻는 창이 열려 있어 받지 못했습니다. 빼지도 않았습니다.'}
          caught.add(entry)
          tell(entry)
          if(!sent)return shut()
          dialog.querySelector('.missed').textContent=`빼는 중이라 ‘${number}’ 번호를 받지 못했습니다. 창이 닫히면 다시 찍어 주세요.`
        }else if(letter.length===1&&!event.ctrlKey&&!event.metaKey&&!event.altKey&&(typed||letter!==' ')){
          event.preventDefault()
          typed+=letter
        }
      }
      document.addEventListener('keydown',catchScan,true)
      dialog.addEventListener('close',leave,{once:true})
      dialog.showModal()
      confirmButton.onclick=async()=>{
        sent=true
        typed=''
        close.disabled=confirmButton.disabled=true
        confirmButton.textContent='빼는 중…'
        const unknown={look:'no',title:'뺐는지 알 수 없습니다.',note:`${noAnswer} 아래 현황에서 확인해 주세요.`}
        let answer={look:'find',title:`${name}에서 뺐습니다.`,note:'맞는 공정에서 다시 찍으면 들어옵니다.'}
        try{
          const result=await fetch('./process-removal',{method:'POST',body:JSON.stringify({scan:taken.scan}),signal:AbortSignal.timeout(scanLimit)})
          const why=result.ok?'':await reason(result,'')
          if(!result.ok)answer=!why&&result.status>=500?unknown:{look:'no',title:'빼지 않았습니다.',note:why||'새로고침해 확인해 주세요.'}
        }catch{answer=unknown}
        // 그사이 화면을 떠났으면 창은 이미 닫혔고 다른 화면이 쓰고 있을 수 있다.
        if(form.isConnected){
          shut()
          // 답이 온 순간에 찍고 있었으면 치던 글자를 찍는 칸으로 넘겨 이어지게 한다.
          if(typed)box.value=typed
        }
        // 뺐으면 다시 찍으라는 안내를 크게 두고 그 아래에 알린다. 빼지 못했거나 모르면 묻히지 않게 그것을 크게 둔다.
        tell({typed:taken.number,taken:taken.sheet,...answer},answer.look==='no'?0:results.findLastIndex(r=>caught.has(r))+1)
        screen.watch()
      }
    }
    screen={drawResults,watch}
    choose()
    drawResults()
    drawBoard()
    watch()
    box.focus()
  }
  return {replace:list=>{processes=list},list:()=>processes,name:processName,place,render}
}
