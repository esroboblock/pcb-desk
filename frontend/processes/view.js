// 공정 탭. 사양서의 QR을 찍거나 작지번호를 입력해 지금 있는 공정을 기록하고, 공정마다 있는 사양서와 찍은 사양서의 양식을 보인다.
const shortTime=text=>text.slice(5)
const deviceKey='pcb-desk-process'
const noAnswer='서버의 답을 받지 못했습니다.'
const notKnown={look:'no',title:'기록됐는지 알 수 없습니다. 다시 찍어 주세요.',note:`${noAnswer} 이미 기록됐으면 다시 찍어도 겹치지 않습니다.`}
const scanLimit=8000,boardGap=2000,boardLimit=4000

// 공정의 이름과 순서는 이 안에만 둔다. 다른 화면은 돌려주는 함수를 쓴다.
// paper는 사양서의 양식을 그리는 함수다.
export function createProcessesView({host:page,dialog,safe,can,reason,paper}){
  let processes=[]
  const processName=code=>processes.find(p=>p.code===code)?.name||code
  // 사양서가 지금 있는 공정과 들어온 시각
  const place=s=>`<em class="placeText">${safe(processName(s.process))}</em> ${s.entered}`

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
    let places,version,latest,composing=false,sending=Promise.resolve(),watching=0,timer
    // 맨 앞이 지금 크게 보이는 결과다. 잇달아 찍어 밀려난 결과는 아래에 작게 남긴다.
    let results=[],answered,held=0
    // 아래에 양식으로 보이는 사양서와 그린 내용
    let shown,drawn
    const oldest=(...looks)=>results.findLastIndex((r,i)=>i>Math.max(1,held)&&looks.includes(r.look))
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

    // 새 결과를 맨 앞에 둔다. below를 주면 그만큼 아래에 두고, 거기까지는 밀어내지 않는다.
    function tell(entry,below=0){
      results.splice(below,0,entry)
      held=below
      drawResults()
    }
    // 찾기의 결과 글은 자리가 바뀌면 따라 바뀐다. 찍기의 결과 글은 그때 일어난 일이라 그대로 둔다.
    function wording(r){
      if(r.look!=='find'||!r.sheet)return r
      const {process,entered}=placeNow(r.sheet)
      return {...r,title:process?`지금 ${processName(process)}에 있습니다.`:'어느 공정에도 없습니다.',note:(process?`들어온 시각 ${shortTime(entered)}. `:'')+r.note}
    }
    function drawResults(){
      // 기록하지 못한 것은 성공한 것보다 오래 남기고, 바로 앞의 결과와 답을 기다리는 것은 밀어내지 않는다.
      while(results.length>4){
        const done=oldest('in','move','same','find'),old=done<0&&results.length>5&&!results.some(r=>r.look==='wait')?oldest('no'):done
        if(old<0)break
        results.splice(old,1)
      }
      const [now,...earlier]=results.map(wording)
      const s=now.sheet
      const next=`<div class="${now.look}"><header><b>${safe(now.title)}</b><strong>${safe(s?.number||now.typed)}</strong>${s?`<a href="#specs/${s.sheet}">사양서 열기 →</a>`:''}</header><p>${safe(now.note||'')}</p>
        ${s?`<div class="scanned"><table><tr><th>고객사</th><th>모델</th><th>수량</th><th>납기</th></tr>${s.rows.map(({cells:m},i)=>`<tr><td>${i?'':safe(s.head.cells.company||'')}</td><td>${safe(m.name||'')}</td><td>${safe(m.quantity||'')}</td><td>${safe(m.due||'')}</td></tr>`).join('')}</table></div>`:''}</div>
        ${earlier.length?`<ol>${earlier.map(r=>`<li class="${r.look}">${safe(r.sheet?.number||r.typed)}　${safe(r.title)}　${safe(r.note||'')}</li>`).join('')}</ol>`:''}`
      if(next!==answered)answers.innerHTML=answered=next
      drawSheet(now)
    }
    // 크게 보이는 결과의 사양서를 보인다. 답을 기다리는 동안은 앞의 것을 흐리게 두고, 찾지 못했거나 거절되면 지운다.
    function drawSheet({look,sheet,taken}){
      found.classList.toggle('waiting',look==='wait')
      if(look==='wait'||taken&&taken===shown?.sheet)return
      shown=sheet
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
      found.querySelector('p').innerHTML=`<b>지금 공정</b> ${now.process?place(now):'없음'}`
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
      const entry={typed:text.trim().slice(0,40),look:'wait',title:process?'기록하는 중…':'찾는 중…'}
      tell(entry)
      // 답이 늦어도 찍은 차례대로 하나씩 보낸다.
      sending=sending.then(async()=>{
        Object.assign(entry,await (process?put(text,process):look(text)))
        // 다시 찍어 기록했으면 앞의 실패는 지운다.
        if(process&&entry.sheet)results=results.filter(r=>r.look!=='no'||r.typed!==entry.typed)
        if(!form.isConnected)return
        drawResults()
        if(process&&entry.sheet){
          latest=entry.sheet.sheet
          await watch(true)
        }
      })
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

    function drawBoard(scanned){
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
      const row=scanned&&host.querySelector('.latest'),list=row&&row.parentElement
      if(row&&(row.offsetTop<list.scrollTop||row.offsetTop+row.offsetHeight>list.scrollTop+list.clientHeight))list.scrollTop=row.offsetTop
      if(kept)(host.querySelector(kept)||box).focus({preventScroll:true})
    }
    // 번호만 물어 바뀌었을 때만 현황을 받는다. 답이 없으면 멈춘 화면임을 알리고 계속 묻는다.
    async function watch(scanned){
      if(!host.isConnected)return
      const turn=++watching,current=()=>turn===watching&&host.isConnected
      clearTimeout(timer)
      try{
        const result=await fetch('./process-board'+(version===undefined?'':'/'+version),{signal:AbortSignal.timeout(boardLimit)})
        if(!result.ok)throw Error()
        const board=result.status===204?null:await result.json()
        if(!current())return
        if(board){
          ({places,version}=board)
          drawPlace()
          if(results.length)drawResults()
        }
        if(board||scanned)drawBoard(scanned)
        note.textContent=''
      }catch{
        if(!current())return
        note.textContent='연결이 끊겨 멈춘 화면입니다. 이어지면 저절로 바뀝니다.'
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
      let typed='',sent=false,missed=0
      const catchScan=event=>{
        if(sent&&event.key==='Escape')return event.preventDefault()
        const letter=event.key==='Process'?event.code.replace(/^(Key|Digit)/,''):event.key
        if(event.key==='Enter'&&typed){
          event.preventDefault()
          const number=typed.slice(0,40)
          typed=''
          tell({typed:number,look:'no',title:'기록하지 않았습니다. 다시 찍어 주세요.',
            note:sent?'빼는 중이라 받지 못했습니다.':'빼기를 묻는 창이 열려 있어 받지 못했습니다. 빼지도 않았습니다.'})
          if(!sent)return shut()
          missed++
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
        let answer={look:'find',title:`${name}에서 뺐습니다.`,note:'지금은 어느 공정에도 없습니다.'}
        try{
          const result=await fetch('./process-removal',{method:'POST',body:JSON.stringify({scan:taken.scan}),signal:AbortSignal.timeout(scanLimit)})
          const why=result.ok?'':await reason(result,'')
          if(!result.ok)answer=!why&&result.status>=500?unknown:{look:'no',title:'빼지 않았습니다.',note:why||'새로고침해 확인해 주세요.'}
        }catch{answer=unknown}
        if(!form.isConnected)return
        shut()
        // 답이 온 순간에 찍고 있었으면 치던 글자를 찍는 칸으로 넘겨 이어지게 한다.
        if(typed)box.value=typed
        // 뺐으면 다시 찍으라는 안내를 크게 두고 그 아래에 알린다. 빼지 못했거나 모르면 묻히지 않게 그것을 크게 둔다.
        tell({typed:taken.number,taken:taken.sheet,...answer},answer.look==='no'?0:missed)
        await watch()
      }
    }
    choose()
    drawBoard()
    watch()
    box.focus()
  }
  return {replace:list=>{processes=list},list:()=>processes,place,render}
}
