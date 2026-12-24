import {startNavigation} from './common/navigation.js'
import {createCustomersView} from './customers/view.js'
import {createProductsView} from './products/view.js'
import {createKitsView} from './kits/view.js'
import {createQuoteRequestsView} from './quote_requests/view.js'
import {createEstimatesView} from './estimates/view.js'
import {createOrdersView,setKeys} from './orders/view.js'
import {createProcessesView} from './processes/view.js'
import {createSpecificationsView} from './specifications/view.js'
import {createMemo} from './common/memo.js'

const memo=createMemo({app:document.querySelector('#app'),safe,can,reason,refresh})
// 생성 중에는 상대 모듈을 읽지 않는다. callback은 최초 load 이후에만 호출된다.
customers=createCustomersView({host:document.querySelector('#app'),
  getRelatedData:()=>({rows,products:products.all(),kits:kits.all()}),safe,hasWords,searchList,backLink,
  quoteTable:list=>quoteRequests.table(list),productTable:(...args)=>products.table(...args),kitTable:list=>kits.table(list),can,
  openProductDialog:options=>products.openEditor(options)})
products=createProductsView({host:document.querySelector('#app'),safe,can,customers,nameKey,matchesSpec,hasWords,searchList,backLink,
  quoteTable:list=>quoteRequests.table(list),getQuoteItems:()=>quoteRequests.items(),getCombos:()=>kits.combos(),getRows:()=>rows,getOrders:()=>orders.all(),getKits:()=>kits.all(),
  kitTable:list=>kits.table(list),kitSizeText:i=>kits.sizeText(i),arrayText:i=>kits.arrayText(i),
  reason,redrawHere,openSaved,tell,quoteScreen:request=>quoteRequests.screen(request),setKeys,openFinder,foundLimit,moreFound,having,finder,number,orderNo:o=>orders.number(o),
  bindRows:(...args)=>estimates.bindRows(...args)})
kits=createKitsView({host:document.querySelector('#app'),products,safe,can,searchList,backLink,
  quoteTable:list=>quoteRequests.table(list),getRows:()=>rows,getEstimates:()=>estimates.all(),reason,redrawHere,openSaved})
quoteRequests=createQuoteRequestsView({host:document.querySelector('#app'),safe,can,customers,products,kits,searchList,backLink,number,stateBadge,
  ...memo,estimateLinks:(...args)=>estimates.links(...args),issueEstimate:(...args)=>estimates.issue(...args),letterEntry,keepLetter,reason,refocus,redrawHere,madeNote,
  getRows:()=>rows,unsaved:()=>unsaved(),setUnsaved:check=>{unsaved=check},shownHash:()=>shownHash})
estimates=createEstimatesView({host:document.querySelector('#app'),finder:document.querySelector('#finder'),safe,can,customers,products,kits,hasWords,having,searchList,backLink,
  number,stateBadge,openFinder,foundLimit,moreFound,mailPanel,bindMails,reason,refocus,redrawHere,openSaved,tell,load,refresh,
  ordersOf:e=>orders.ordersOf(e),orderLine:(...args)=>orders.line(...args),orderable:e=>orders.orderable(e),orderNo:o=>orders.number(o),estimatesOf:(...args)=>orders.estimatesOf(...args),
  confirmQuoted:(...args)=>orders.confirmQuoted(...args),findModel:id=>orders.findModel(id),modelTexts:m=>orders.modelTexts(m),quantityText:n=>orders.quantityText(n),
  getRows:()=>rows,getOrders:()=>orders.all(),shownHash:()=>shownHash,unsaved:()=>unsaved(),setUnsaved:check=>{unsaved=check}})
orders=createOrdersView({host:document.querySelector('#app'),finder:document.querySelector('#finder'),cancelDialog:document.querySelector('#cancelDialog'),safe,can,customers,products,estimates,
  getSpecs:()=>specs,getRows:()=>rows,getMessages:()=>messages,searchList,hasWords,having,backLink,number,stateBadge,...memo,mailPanel,bindMails,openFinder,foundLimit,moreFound,
  reason,refocus,redrawHere,openSaved,tell,unsaved:()=>unsaved(),setUnsaved:check=>{unsaved=check}})

// 아직 옮기지 않은 업무의 함수와 자료는 여기서 넘긴다. 자료는 쓸 때마다 최신 것을 읽는다.
const host=document.querySelector('#app')
processes=createProcessesView({host,dialog:document.querySelector('#deleteDialog'),safe,can,reason,
  paper:sheet=>specs.paper(sheet)})
specs=createSpecificationsView({host,finder:document.querySelector('#finder'),processes,getOrders:()=>orders.all(),findModel:orders.findModel,orderLine:orders.line,orderNo:orders.number,safe,can,josa,
  nameKey,plainText,matchesSpec,openFinder,bothSides:products.bothSides,arrayText,quantityText:orders.quantityText,reason,load,refresh,setUnsaved:check=>{unsaved=check}})

// 임시 어댑터: classic script의 lexical state는 #65~#70에서 각 view로 이전한다.
// module은 모든 classic script 평가 후 실행되므로 기존 함수가 준비된 상태다.
startNavigation({load,unsaved:()=>unsaved(),shownHash:()=>shownHash})
