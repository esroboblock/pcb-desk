// 지금 그린 화면의 주소. 주소가 이것과 다르면 화면을 옮기는 중이다.
export let shownHash=''
export const setShown=hash=>{shownHash=hash}
export const route=()=>location.hash.slice(1).split('?')[0].split('/')
// 주소 끝의 조건. 찾는 말에도 물음표가 들어 있을 수 있으므로 첫 물음표 뒤를 모두 읽는다.
export const hashQuery=()=>new URLSearchParams(location.hash.split('?').slice(1).join('?'))
// 초기 조회와 이벤트 설치는 앱 수명 동안 한 번만 실행한다.
let started=false

export function startNavigation({load,unsaved}){
  if(started)return
  started=true
  // unsaved는 남은 것이 보내고 답을 기다리는 값뿐이면 'saving'을, 메일을 보내는 중이면 'sending'을 돌려준다.
  const waiting={saving:'저장하는 중입니다. 나가도 저장은 계속됩니다. 나갈까요?',sending:'보내는 중입니다. 나가도 발송은 계속됩니다. 나갈까요?'}
  const question=()=>waiting[unsaved()]||'저장하지 않은 내용이 있습니다. 저장하지 않고 나갈까요?'
  // 메일 화면은 다른 탭의 알림을 받으면 이것을 부른다.
  window.onhashchange=()=>{
    if(location.hash!==shownHash&&unsaved()&&!confirm(question())){
      history.replaceState(null,'',shownHash||'#')
      return
    }
    return load()
  }
  window.onbeforeunload=event=>{if(unsaved())event.preventDefault()}
  return load()
}
