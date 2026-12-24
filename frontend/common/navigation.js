// 초기 조회와 이벤트 설치는 앱 수명 동안 한 번만 실행한다.
let started=false

export function startNavigation({load,unsaved,shownHash}){
  if(started)return
  started=true
  // mail.js의 BroadcastChannel 호출은 #70에서 등록 방식으로 이전한다.
  window.onhashchange=()=>{
    if(location.hash!==shownHash()&&unsaved()&&!confirm('저장하지 않은 내용이 있습니다. 저장하지 않고 나갈까요?')){
      history.replaceState(null,'',shownHash()||'#')
      return
    }
    return load()
  }
  window.onbeforeunload=event=>{if(unsaved())event.preventDefault()}
  return load()
}
