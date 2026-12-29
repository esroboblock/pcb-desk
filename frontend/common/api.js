// HTTP 오류의 기존 메시지와 status 계약을 두 화면에서 공유한다.
// 까닭 없는 5xx는 중간에서 막힌 답일 수 있어 처리됐는지 모른다. 입력이 틀린 것처럼 알리지 않는다. reading이면 읽기만 한 것이다.
const stopped=reading=>'서비스가 일시 중단되었습니다. '+(reading?'잠시 뒤 다시 시도해 주세요.':'복구된 뒤 처리 결과를 확인하고 다시 시도해 주세요.')

// 서버가 적은 까닭을 읽는다. 빈 fallback은 부른 쪽이 결과를 모른다고 직접 알리는 것이라 그대로 돌려준다.
export async function reason(response, fallback, reading=false){
  const message=(await response.json().catch(()=>null))?.message
  return message||(fallback&&response.status>=500?stopped(reading):fallback)
}

// 이관 전 탭이 같은 번호로 다른 고객의 견적을 변경하지 않도록 서버가 이 헤더를 확인한다.
export function quoteRequest(url, options){
  const headers=new Headers(options.headers)
  headers.set('X-Quote-Identity','unified-v1')
  return fetch(url,{...options,headers})
}

export async function requestJSON(url, options, fallback='메일을 확인할 수 없습니다.'){
  const response=await (options?.method==='POST'?quoteRequest(url,options):fetch(url,options))
  if(!response.ok){
    // 까닭 말고 함께 알려 준 것은 answer에서 읽는다.
    const answer=await response.json().catch(()=>null)
    throw Object.assign(Error(answer?.message||(response.status>=500?stopped(!options?.method):fallback)),{status:response.status,answer})
  }
  return response.json()
}
