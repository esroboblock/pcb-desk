import {startNavigation} from './common/navigation.js'

// 임시 어댑터: classic script의 lexical state는 #65~#70에서 각 view로 이전한다.
// module은 모든 classic script 평가 후 실행되므로 기존 함수가 준비된 상태다.
startNavigation({load,unsaved:()=>unsaved(),shownHash:()=>shownHash})
