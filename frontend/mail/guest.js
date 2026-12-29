// 가상 고객의 메일함. 합성 메일만 쓰고, 적은 고객은 이 브라우저에 남긴다.
import {setShown,startNavigation} from '../common/navigation.js'
import {mailRequest,reportUnsaved,showMailbox} from './view.js'

const form=document.querySelector('form'), pick=form.querySelector('select')
const storageKey=location.pathname+'/people'
const people=JSON.parse(localStorage.getItem(storageKey)||'null')||[
  {name:'가상 고객 A',address:'a@example.test'},{name:'가상 고객 B',address:'b@example.test'}]
for(const p of people)pick.add(new Option(p.name+' · '+p.address,p.address))
pick.onchange=()=>{
  const p=people.find(p=>p.address===pick.value)
  form.elements.person.value=p?.name||''
  form.elements.address.value=p?.address||''
}
form.onsubmit=event=>{
  event.preventDefault()
  const person={name:form.elements.person.value.trim(),address:form.elements.address.value.trim().toLowerCase()}
  if(!person.name)return
  localStorage.setItem(storageKey,JSON.stringify([person,...people.filter(p=>p.address!==person.address)]))
  location.href='./guest?box='+encodeURIComponent(person.address)
}
const box=new URLSearchParams(location.search).get('box')
const identity=people.find(p=>p.address===box)
if(identity){
  pick.value=box
  pick.onchange()
  const url='./messages/'+encodeURIComponent(box)
  let version=0,unsaved=()=>false
  const load=async()=>{
    const current=++version
    try{
      const messages=await mailRequest(url)
      if(current!==version)return
      // 그린 주소를 남겨야 옮기지 않겠다고 했을 때 제자리로 돌아온다.
      setShown(location.hash)
      await showMailbox(messages,url,identity)
    }catch(error){
      if(current===version)document.getElementById('app').textContent=error.message
    }
  }
  reportUnsaved(check=>{unsaved=check})
  startNavigation({load,unsaved:()=>unsaved()})
}
