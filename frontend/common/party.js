// 견적과 수주(kind)에 적힌 담당자를 보이고 그 업무에서만 바로잡는 칸. 고객사의 담당자 정보는 바꾸지 않는다.
import {quoteRequest,reason} from './api.js'
import {freeze} from './page.js'

const fields={person:['담당자 이름','maxlength="300"'],email:['메일 주소','type="email" maxlength="300"'],phone:['전화번호','type="tel" maxlength="50"']}

export function createParty({app,dialog,safe,redrawHere,refocus,tell,unsaved}){
const partyText=party=>Object.keys(fields).map(name=>party[name]).filter(Boolean).join(' · ')||'없음'
const partyPanel=(party,editable)=>`<div class="workParty"><div>담당자　${safe(partyText(party))}</div>${editable?'<button type="button" class="quiet">고치기</button>':''}</div>`
// readVersion은 화면이 마지막으로 읽거나 저장한 업무의 버전을 돌려준다.
function bindParty(kind,id,readVersion,party){
  const open=app.querySelector('.workParty button')
  if(open)open.onclick=()=>{
    if(unsaved())return alert('저장하지 않은 내용이 있습니다. 먼저 저장해 주세요.')
    dialog.innerHTML=`<form><h2 id="customerHeading">담당자 정보 고치기</h2>
      <small class="note">이 업무에 적힌 내용만 바뀝니다. 고객사에 저장된 담당자와 이미 발행한 견적서, 사양서는 바뀌지 않습니다.</small>
      ${Object.entries(fields).map(([name,[label,limits]])=>`<label>${label}<input name="${name}" ${limits} autocomplete="off"></label>`).join('')}<div role="status"></div>
      <div class="productActions"><button type="button">취소</button><button type="submit">저장</button></div></form>`
    const form=dialog.querySelector('form'),status=form.querySelector('[role=status]'),submit=form.querySelector('[type=submit]'),inputs=[...form.querySelectorAll('input')]
    for(const input of inputs)input.value=party[input.name]
    form.querySelector('.productActions [type=button]').onclick=()=>dialog.close()
    form.onsubmit=async event=>{
      event.preventDefault()
      if(submit.disabled)return
      // 답이 오기 전에 창을 닫아도 뒤의 화면에 적지 못하게 한다.
      const release=freeze(app),redraw=redrawHere(),lock=on=>{
        submit.disabled=on
        for(const input of inputs)input.readOnly=on
      }
      let stored=false
      lock(true)
      status.textContent=''
      try{
        const result=await quoteRequest(`./${kind}-party`,{method:'POST',body:JSON.stringify({[kind]:id,version:readVersion(),...Object.fromEntries(inputs.map(input=>[input.name,input.value.trim()]))})})
        if(!result.ok)return tell(status,await reason(result,'저장하지 못했습니다. 적은 값을 확인해 주세요.'))
        stored=true
        if(await redraw())refocus('.workParty button')
      }catch(error){tell(status,error.saved||'저장 결과를 확인하지 못했습니다. 새로고침해 확인해 주세요.')}
      finally{
        release()
        lock(false)
        // 저장했는데 다시 읽지 못했으면 옛 버전으로 한 번 더 보내지 않게 한다.
        submit.disabled=stored
      }
    }
    dialog.showModal()
    inputs[0].select()
  }
}
return {partyPanel,bindParty}
}
