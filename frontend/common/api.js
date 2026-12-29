// HTTP 오류의 기존 메시지와 status 계약을 두 화면에서 공유한다.
export async function reason(response, fallback){
  try{return (await response.json()).message||fallback}catch{return fallback}
}

export async function requestJSON(url, options, fallback='메일을 확인할 수 없습니다.'){
  const response=await fetch(url, options)
  if(!response.ok){
    // 까닭 말고 함께 알려 준 것은 answer에서 읽는다.
    const answer=await response.json().catch(()=>null)
    throw Object.assign(Error(answer?.message||fallback),{status:response.status,answer})
  }
  return response.json()
}
