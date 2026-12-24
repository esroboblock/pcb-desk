// 초기 조회와 이벤트 설치는 앱 수명 동안 한 번만 실행한다.
let started=false

export function startNavigation({load,unsaved,shownHash}){
  if(started)return
  started=true
  // mail.js의 BroadcastChannel 호출은 #70에서 등록 방식으로 이전한다.
  // unsaved는 남은 것이 보내고 답을 기다리는 값뿐이면 'saving'을 돌려준다.
  const question=()=>unsaved()==='saving'?'저장하는 중입니다. 나가도 저장은 계속됩니다. 나갈까요?':'저장하지 않은 내용이 있습니다. 저장하지 않고 나갈까요?'
  window.onhashchange=()=>{
    if(location.hash!==shownHash()&&unsaved()&&!confirm(question())){
      history.replaceState(null,'',shownHash()||'#')
      return
    }
    return load()
  }
  window.onbeforeunload=event=>{if(unsaved())event.preventDefault()}
  return load()
}
