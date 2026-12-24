import {startNavigation} from './common/navigation.js'
import {createCustomersView} from './customers/view.js'
import {createProductsView} from './products/view.js'
import {createKitsView} from './kits/view.js'

// 생성 중에는 상대 모듈을 읽지 않는다. callback은 최초 load 이후에만 호출된다.
customers=createCustomersView({host:document.querySelector('#app'),
  getRelatedData:()=>({rows,products:products.all(),kits:kits.all()}),safe,hasWords,searchList,backLink,
  quoteTable,productTable:(...args)=>products.table(...args),kitTable:list=>kits.table(list),can,
  openProductDialog:options=>products.openEditor(options)})
products=createProductsView({host:document.querySelector('#app'),safe,can,customers,plainText,hasWords,searchList,backLink,quoteTable,
  getQuoteItems:()=>quoteItems,getCombos:()=>kits.combos(),getRows:()=>rows,getOrders:()=>orders,getKits:()=>kits.all(),
  kitTable:list=>kits.table(list),kitSizeText:i=>kits.sizeText(i),arrayText:i=>kits.arrayText(i),comboCells:items=>kits.comboCells(items),
  reason,load,keepDrafts,quoteScreen,setKeys,openFinder,foundLimit,moreFound,having,finder,number,orderNo,bindRows})
kits=createKitsView({host:document.querySelector('#app'),products,safe,can,searchList,backLink,quoteTable,
  getRows:()=>rows,getEstimates:()=>estimates,reason,load})

startNavigation({load,unsaved:()=>unsaved(),shownHash:()=>shownHash})
