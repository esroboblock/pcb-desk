// 취소나 회수의 사유를 적거나 보는 창. 수주의 모델과 견적요청, 사양서가 함께 쓴다.
export function createCancelDialog({dialog,safe,tell}){
const form=dialog.querySelector('form'),heading=form.querySelector('h2'),about=form.querySelector('b'),label=form.querySelector('label'),what=label.querySelector('span'),warning=form.querySelector('.warning'),
  written=form.querySelector('p'),status=form.querySelector('small'),[close,submit]=form.querySelectorAll('button')
close.onclick=()=>dialog.close()
// reading이면 적는 칸 대신 적어 둔 사유를 보여 준다.
function open(title,name,reading){
  form.reset()
  heading.textContent=title
  about.textContent=name
  status.textContent=warning.textContent=''
  label.hidden=submit.hidden=reading
  written.hidden=!reading
}
// send는 취소하지 못했으면 그 까닭을 돌려준다. 누르기 전에 알릴 글도 바뀌었으면 {message,warn}으로 함께 돌려준다. unsure는 결과를 알 수 없을 때의 안내, warn은 누르기 전에 알릴 글이다.
function ask({title,name,send,unsure,reason='취소 사유',warn=''}){
  open(title,name,false)
  what.textContent=reason
  warning.textContent=warn
  submit.textContent=title
  form.onsubmit=async event=>{
    event.preventDefault()
    submit.disabled=true
    // 답이 오기 전에 창을 닫고 다른 것의 창을 열었을 수 있다.
    const {closings}=dialog
    const answer=message=>dialog.closings===closings?tell(status,message):alert(message)
    try{
      const failed=await send(form.elements.reason.value),{message=failed,warn}=failed||{}
      if(warn!==undefined&&dialog.closings===closings)warning.textContent=warn
      if(message)answer(message)
    }catch(error){answer(error.saved||unsure)}
    finally{submit.disabled=false}
  }
  dialog.showModal()
}
function show(name,reason,title='취소 사유'){
  open(title,name,true)
  // 사람이 적은 글이라 글자로만 넣는다.
  written.textContent=reason||'적어 둔 사유가 없습니다.'
  dialog.showModal()
}
// 취소한 것의 상태 글자를 감싸 누르면 사유가 보이게 한다. app.js가 kind의 화면에서 사유를 찾아 연다. 조회 전용이어도 볼 수 있다.
const reasonButton=(kind,id,name,badge,title='취소 사유')=>`<button type="button" class="why" data-why="${kind}/${id}" aria-haspopup="dialog" aria-label="${safe(name)} ${title} 보기">${badge}</button>`
return {ask,show,reasonButton}
}
