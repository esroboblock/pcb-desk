import {startNavigation} from './common/navigation.js'
import {createProcessesView} from './processes/view.js'
import {createSpecificationsView} from './specifications/view.js'

// 아직 옮기지 않은 업무의 함수와 자료는 여기서 넘긴다. 자료는 쓸 때마다 최신 것을 읽는다.
const host=document.querySelector('#app')
processes=createProcessesView({host,dialog:document.querySelector('#deleteDialog'),safe,can,reason})
specs=createSpecificationsView({host,finder:document.querySelector('#finder'),processes,getOrders:()=>orders,findModel,orderLine,orderNo,safe,can,josa,
  nameKey,plainText,matchesSpec,openFinder,bothSides,arrayText,quantityText,reason,load,refresh,setUnsaved:check=>{unsaved=check}})

// 임시 어댑터: classic script의 lexical state는 #65~#70에서 각 view로 이전한다.
// module은 모든 classic script 평가 후 실행되므로 기존 함수가 준비된 상태다.
startNavigation({load,unsaved:()=>unsaved(),shownHash:()=>shownHash})
