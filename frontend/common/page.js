// 모든 화면이 쓰는 권한과 글자 바꾸기. 직원 화면과 가상 고객 화면 모두 서버가 식별한 사용자의 권한을 쓴다.
const permissions=new Set(document.querySelector('meta[name=permissions]').content.split(' '))
export const can=area=>permissions.has(area)
export function safe(value){
  const el=document.createElement('div')
  el.textContent=value
  // 속성값에도 넣으므로 따옴표까지 바꾼다.
  return el.innerHTML.replaceAll('"','&quot;')
}
