import {startNavigation} from './common/navigation.js'
import {createCustomersView} from './customers/view.js'
import {createProductsView} from './products/view.js'
import {createKitsView} from './kits/view.js'
import {createProcessesView} from './processes/view.js'
import {createSpecificationsView} from './specifications/view.js'

// 생성 중에는 상대 모듈을 읽지 않는다. callback은 최초 load 이후에만 호출된다.
customers=createCustomersView({host:document.querySelector('#app'),
  getRelatedData:()=>({rows,products:products.all(),kits:kits.all()}),safe,hasWords,searchList,backLink,
  quoteTable,productTable:(...args)=>products.table(...args),kitTable:list=>kits.table(list),can,
  openProductDialog:options=>products.openEditor(options)})
products=createProductsView({host:document.querySelector('#app'),safe,can,customers,nameKey,matchesSpec,hasWords,searchList,backLink,quoteTable,
  getQuoteItems:()=>quoteItems,getCombos:()=>kits.combos(),getRows:()=>rows,getOrders:()=>orders,getKits:()=>kits.all(),
  kitTable:list=>kits.table(list),kitSizeText:i=>kits.sizeText(i),arrayText:i=>kits.arrayText(i),comboCells:items=>kits.comboCells(items),
  reason,redrawHere,openSaved,tell,quoteScreen,setKeys,openFinder,foundLimit,moreFound,having,finder,number,orderNo,bindRows})
kits=createKitsView({host:document.querySelector('#app'),products,safe,can,searchList,backLink,quoteTable,
  getRows:()=>rows,getEstimates:()=>estimates,reason,redrawHere,openSaved})

// 아직 옮기지 않은 업무의 함수와 자료는 여기서 넘긴다. 자료는 쓸 때마다 최신 것을 읽는다.
const host=document.querySelector('#app')
processes=createProcessesView({host,dialog:document.querySelector('#deleteDialog'),safe,can,reason,
  paper:sheet=>specs.paper(sheet)})
specs=createSpecificationsView({host,finder:document.querySelector('#finder'),processes,getOrders:()=>orders,findModel,orderLine,orderNo,safe,can,josa,
  nameKey,plainText,matchesSpec,openFinder,bothSides:products.bothSides,arrayText,quantityText,reason,load,refresh,setUnsaved:check=>{unsaved=check}})

// 임시 어댑터: classic script의 lexical state는 #65~#70에서 각 view로 이전한다.
// module은 모든 classic script 평가 후 실행되므로 기존 함수가 준비된 상태다.
startNavigation({load,unsaved:()=>unsaved(),shownHash:()=>shownHash})
