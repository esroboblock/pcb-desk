// 견적요청과 수주(kind)가 함께 쓰는 업무 메모 칸.
export function createMemo({app,safe,can,reason,refresh}){
// 같은 문서를 다시 그릴 때 이전 칸을 찾도록 어느 문서의 메모인지 적어 둔다.
const memoOf=(kind,id)=>app.querySelector(`#memoText[data-memo="${kind}/${id}"]`)
const memoPanel=(kind,id,m,button=true)=>`<form id="memo"><label for="memoText">업무 메모</label>
  <textarea id="memoText" name="memo" rows="2" maxlength="5000" data-memo="${kind}/${id}" ${!can(kind+'s')||m.status==='취소'?'readonly':''}>\n${safe(m.memo)}</textarea>
  <footer><small role="status">${!can(kind+'s')?'조회 전용입니다.':m.status==='취소'?'취소한 견적요청이라 고칠 수 없습니다.':'견적서에는 나오지 않습니다.'}</small>${!can(kind+'s')||m.status==='취소'||!button?'':'<button>메모 저장</button>'}</footer></form>`
// 답을 기다리는 메모다. 그사이 다시 그린 칸에서도 보낸 값인지 알 수 있게 화면 밖에 둔다.
const sentMemos=new Map()
// 저장해도 화면을 다시 그리지 않으므로 옆에 적던 값이 남는다. 저장하지 않은 메모가 있는지 알려 주는 함수를 돌려준다.
function bindMemo(kind,id,read,previous){
  const key=kind+'/'+id
  const form=app.querySelector('#memo'),{memo}=form.elements,button=form.querySelector('button')
  // 같은 문서를 다시 그리면 입력과 편집을 시작한 시점의 DB 값을 함께 옮긴다.
  if(previous&&!memo.readOnly&&previous.value!==previous.defaultValue){
    memo.defaultValue=previous.defaultValue
    memo.value=previous.value
  }
  form.onsubmit=async event=>{
    event.preventDefault()
    button.disabled=memo.readOnly=true
    sentMemos.set(key,memo.value)
    try{
      const result=await fetch(`./${kind}-memo`,{method:'POST',body:JSON.stringify({[kind]:id,memo:memo.value,before:memo.defaultValue})})
      if(!result.ok)return alert(await reason(result,'업무 메모를 저장하지 못했습니다. 새로고침해 확인해 주세요.'))
      // 저장하는 동안 다시 그렸으면 새 칸의 기준도 저장한 값으로 바꾸고 그 사이 새로 적은 값은 남긴다.
      const saved=memoOf(kind,id)
      if(saved){
        const changed=saved.value!==memo.value
        saved.defaultValue=memo.value.trim()
        if(!changed)saved.value=saved.defaultValue
      }
      const fresh=await refresh().catch(()=>false)&&read(),current=memoOf(kind,id)
      if(!current)return
      // 적던 값이 있으면 기준을 바꾸지 않아 다른 화면에서 고친 메모를 덮어쓰지 않는다.
      if(fresh&&current.value===current.defaultValue)current.value=current.defaultValue=fresh.memo
      current.form.querySelector('[role=status]').textContent='업무 메모를 저장했습니다.'
    }catch{alert('저장 결과를 확인하려면 새로고침해 주세요.')}
    finally{
      button.disabled=memo.readOnly=false
      sentMemos.delete(key)
    }
  }
  return ()=>memo.isConnected&&memo.value!==memo.defaultValue&&(sentMemos.get(key)!==memo.value||'saving')
}
return {memoOf,memoPanel,bindMemo}
}
