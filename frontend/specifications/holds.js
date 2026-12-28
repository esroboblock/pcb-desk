// 사양서에 넣었지만 아직 저장하지 않은 수주 대기 모델을 다른 화면에서 고르지 못하게 서버에 알린다.
// 서버는 5분 뒤에 저절로 풀므로 그 전에 다시 알린다. 답을 받지 못한 것은 뺏긴 것으로 보지 않는다.
const every=60000

export function createHolds(){
  // 지금 열어 둔 사양서 화면과, 앞서 보낸 것의 답을 기다리는 약속
  let current,asked=Promise.resolve([])

  // models는 지금 쓰는 모델의 번호를 돌려주는 함수, told는 저절로 다시 알린 뒤 쥐지 못한 모델을 받는 함수다.
  function open(models,told){
    // 보안 연결이 아니어도 쓸 수 있는 함수로 만든다.
    const screen=Array.from(crypto.getRandomValues(new Uint32Array(4)),n=>n.toString(36).padStart(7,'0')).join('-')
    const body=ids=>JSON.stringify({screen,models:ids})
    let timer,held=false
    // 쓰는 모델 전체를 알리고 쥐지 못한 모델과 쥔 사람을 돌려준다. 보낸 차례대로 처리되게 앞의 답을 기다린다.
    function tell(ids=models()){
      clearTimeout(timer)
      if(!ids.length&&!held)return Promise.resolve([])
      held=ids.length>0
      if(held)timer=setTimeout(again,every)
      return asked=asked.then(async()=>{
        try{
          const answer=await fetch('./spec-holds',{method:'POST',body:body(ids),signal:AbortSignal.timeout(10000)})
          return answer.ok?(await answer.json()).lost:[]
        }catch{return []}
      })
    }
    const again=async()=>told(await tell())
    // 저장한 모델은 서버가 푼다.
    function saved(){
      clearTimeout(timer)
      held=false
    }
    return current={screen,tell,again,saved,quit:()=>held&&navigator.sendBeacon('./spec-holds',body([]))}
  }
  // 화면을 옮기거나 다시 그리면 앞의 화면이 쥔 것을 푼다.
  function leave(){
    current?.tell([])
    current=undefined
  }
  // 탭을 닫을 때는 답을 기다릴 수 없다. 뒤로 가기로 되살아난 화면은 다시 쥔다.
  addEventListener('pagehide',()=>current?.quit())
  addEventListener('pageshow',event=>{if(event.persisted)current?.again()})
  return {open,leave,settled:()=>asked}
}
