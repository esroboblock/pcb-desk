// 모든 화면이 쓰는 권한과 글자 바꾸기. 직원 화면과 가상 고객 화면 모두 서버가 식별한 사용자의 권한을 쓴다.
const permissions=new Set(document.querySelector('meta[name=permissions]').content.split(' '))
export const can=area=>permissions.has(area)
// 이 브라우저에만 남기는 화면의 설정. 읽거나 쓰지 못해도 화면은 처음 값으로 그대로 쓴다.
export function remembered(key){
  try{return localStorage.getItem('desk.'+key)}catch{return null}
}
export function remember(key,value){
  try{localStorage.setItem('desk.'+key,value)}catch{}
}
// 메일의 시각은 'YYYY-MM-DD HH:MM:SS'(한국 시간)이다. 시각을 모르는 옛 메일은 비었거나 적힌 글 그대로다.
export const dated=time=>/^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$/.test(time)
// 오늘이면 시와 분, 올해면 월일까지, 그 전이면 날짜만 보인다.
export function shortTime(text){
  if(!dated(text))return text||''
  const today=new Date().toLocaleDateString('sv-SE',{timeZone:'Asia/Seoul'}),[day,time]=text.split(' '),date=day.replaceAll('-','.')
  return day===today?time.slice(0,5):day.slice(0,4)===today.slice(0,4)?`${date.slice(5)} ${time.slice(0,5)}`:date
}
// 누른 단추가 사라질 때 글이 있는 자리로 초점을 옮긴다. 떠나면 되돌려, 눌러서 초점을 받는 자리로 남지 않게 한다.
export function focusText(el){
  el.tabIndex=-1
  el.addEventListener('blur',()=>el.removeAttribute('tabindex'),{once:true})
  el.focus({preventScroll:true})
}
// 저장하면 화면을 다시 그려 그사이 적은 값이 사라지므로, 답을 기다리고 다시 그릴 때까지 지금 화면(host) 전체를 잠근다. 푸는 함수를 돌려준다.
export function freeze(host){
  const parts=[...host.children]
  for(const el of parts)el.inert=true
  return ()=>{for(const el of parts)el.inert=false}
}
export function safe(value){
  const el=document.createElement('div')
  el.textContent=value
  // 속성값에도 넣으므로 따옴표까지 바꾼다.
  return el.innerHTML.replaceAll('"','&quot;')
}
