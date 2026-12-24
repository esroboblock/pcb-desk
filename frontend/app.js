import {startNavigation} from './common/navigation.js'
import {createCustomersView} from './customers/view.js'

// 점진 이전 조립: legacy 배열을 복사하지 않고 렌더링할 때 최신 연결 자료를 읽는다.
customers=createCustomersView({host:document.querySelector('#app'),
  getRelatedData:()=>({rows,products,kits}),safe,hasWords,searchList,backLink,
  quoteTable,productTable,kitTable,can,openProductDialog})

// 임시 어댑터: classic script의 lexical state는 #65~#70에서 각 view로 이전한다.
// module은 모든 classic script 평가 후 실행되므로 기존 함수가 준비된 상태다.
startNavigation({load,unsaved:()=>unsaved(),shownHash:()=>shownHash})
