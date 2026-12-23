// HTTP 오류의 기존 메시지와 status 계약을 두 화면에서 공유한다.
export async function reason(response, fallback){
  try{return (await response.json()).message||fallback}catch{return fallback}
}

export async function requestJSON(url, options, fallback='메일을 확인할 수 없습니다.'){
  const response=await fetch(url, options)
  if(!response.ok){
    const error=Error(await reason(response,fallback))
    error.status=response.status
    throw error
  }
  return response.json()
}
