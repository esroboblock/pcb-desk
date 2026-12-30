// 제품 사양 입력과 공용 편집창. 호출 업무는 저장/복귀 callback을 제공한다.
import {focusText} from '../common/page.js'

export function createProductEditor({app,safe,can,setKeys,customers,getProduct,getProducts,getCombos,
  reason,redrawHere,reread,openSaved,tell,showBeside,quoteScreen,findItem,nameKey,productFacts}){
const productDialog=document.querySelector('#productDialog')
// 새 제품에만 넣는 처음 값이다. 수정과 복사에서는 저장된 값만 보여 준다. 발주에 적는 새 모델은 빈칸으로 열고 제품 분석에서 넣는다.
const newSpecs={material:'FR-4',layers:2,thickness:1.6,finish:'HASL',drill_holes:8000,min_drill:0.3,
  min_line:'100 ↑',min_gap:'100 ↑',vcut:'1',array_cols:1,array_rows:1}
const specNames={material:'재질',layers:'층수',thickness:'두께',finish:'표면처리',drill_holes:'드릴 타수',min_drill:'최소드릴',
  min_line:'최소회로',min_gap:'최소간격',vcut:'Vcut',array_cols:'ARRAY',array_rows:'ARRAY'}
// 비어 있는 칸에 넣을 처음 값. 층수를 넣으면 막혀 지워질 내층 동박이 있으면 층수는 비워 둔다.
const blankSpecs=spec=>Object.fromEntries(Object.entries(newSpecs).filter(([key])=>
  spec[key]===null&&!(key.startsWith('array_')&&spec.array_none)&&!(key==='layers'&&spec.cu_inner)))
const plating='+단자금'
function specInput(label,name,{list='',attrs='maxlength="100"',unit=''}={}){
  return `<label>${label}<span class="combo"><input name="${name}" ${attrs}>${unit?`<i>${unit}</i>`:''}
    ${list?`<select data-fill="${name}" tabindex="-1" aria-label="${label} 목록"><option value="" hidden></option>
      ${list.split('|').map(v=>`<option>${v}</option>`).join('')}</select>`:''}</span></label>`
}
function specFields(kit=false){
  const size=(label,prefix='')=>`<div class="pair"><b>${label}</b>
    <label>가로 (mm)<input name="${prefix}width" type="number" min="0" step="any"></label>
    <label>세로 (mm)<input name="${prefix}height" type="number" min="0" step="any"></label></div>`
  const pair=(label,name,list)=>`<div class="pair">${specInput(label+' TOP',name+'_top',{list})}
    ${specInput(label+' BOT',name+'_bottom',{list})}
    <label class="check"><input type="checkbox" data-same="${name}">같음</label></div>`
  return `<b>기본 사양</b>
  <div class="specFields">
    ${specInput('재질','material',{list:'FR-4|High-TG|할로겐|로저스|테프론'})}
    ${specInput('층수','layers',{list:'1|2|4|6|8|10|12|14|16',attrs:'type="number" min="1" step="1"'})}
    ${specInput('두께','thickness',{attrs:'type="number" min="0" step="any"',unit:'mm'})}
  </div>
  <div class="specFields">
    ${specInput('내층 동박','cu_inner',{list:'H|1|2',unit:'oz'})}
    ${specInput('외층 동박','cu_outer',{list:'1/3|H|1|2|3',unit:'oz'})}
  </div>
  ${pair('PSR','psr','GREEN|유광검정|무광검정|파랑')}
  ${pair('SILK','silk','흰색|검정|노랑')}
  <div class="pair">${specInput('표면처리','finish',{list:'HASL|무연납|금도금|OSP|TIN'})}
    <label class="check"><input type="checkbox" data-plating>${plating}</label></div>
  <b>크기</b>
  ${size('PCS 크기')}${kit?size('KIT 크기','kit_'):''}
  <small>가로와 세로를 함께 입력하세요. 적은 순서대로 저장합니다.</small>
  <label class="noteField">특이사항<textarea name="note" rows="3" maxlength="300"></textarea></label>`
}
function detailFields(){
  return `<details class="moreSpecs"><summary>세부 사양 <i aria-hidden="true">v</i></summary><div class="specFields">
    ${specInput('드릴 타수(Hole)','drill_holes',{attrs:'inputmode="numeric" pattern="\\s*[0-9][0-9,]*\\s*" title="0 이상의 정수를 입력해 주세요."'})}
    ${specInput('최소드릴','min_drill',{list:'0.15|0.2|0.25|0.3',attrs:'type="number" min="0.001" step="0.001"'})}
    ${specInput('최소회로','min_line',{list:'100 ↑|99 ↓'})}
    ${specInput('최소간격','min_gap',{list:'100 ↑|99 ↓'})}
    ${specInput('Vcut','vcut',{unit:'line up'})}
    ${specInput('비아공법','via',{list:'오픈|도포|HP|HPL'})}
  </div></details>`
}
// 막은 칸은 비운다. 다시 풀면 정한 처음 값이나 막기 전에 적은 값을 넣는다.
function block(input,blocked,initial){
  if(blocked===input.disabled)return
  if(blocked)input.dataset.kept=initial??input.value
  input.value=blocked?'':input.dataset.kept||''
  input.disabled=blocked
}
const canEditSpecs=form=>form.hasAttribute('data-quote-item')||can('products')
function syncSpecs(form){
  const {layers,cu_inner,array_none,array_cols,array_rows}=form.elements
  if(canEditSpecs(form))block(cu_inner,layers.value!==''&&Number(layers.value)<=2)
  if(array_none)for(const input of [array_cols,array_rows])block(input,array_none.checked,'1')
  for(const same of form.querySelectorAll('[data-same]')){
    const bottom=form.elements[same.dataset.same+'_bottom']
    bottom.disabled=same.checked
    if(same.checked)bottom.value=form.elements[same.dataset.same+'_top'].value
  }
  if(!canEditSpecs(form)){
    for(const field of form.querySelectorAll('input,select,textarea')){
      if(!setKeys.includes(field.name)&&field.name!=='type')field.disabled=true
    }
  }
  for(const list of form.querySelectorAll('[data-fill]'))list.disabled=form.elements[list.dataset.fill].disabled
}
function bindSpecs(form,values){
  for(const name of ['name','note','width','height','kit_width','kit_height','array_cols','array_rows',
    ...[...form.querySelectorAll('.combo input')].map(input=>input.name)]){
    if(form.elements[name])form.elements[name].value=values[name]??''
  }
  if(form.elements.array_none)form.elements.array_none.checked=!!values.array_none
  for(const same of form.querySelectorAll('[data-same]')){
    const name=same.dataset.same
    same.checked=(values[name+'_top']??'')===(values[name+'_bottom']??'')
  }
  const finish=values.finish||''
  const plated=finish.endsWith(plating)
  form.querySelector('[data-plating]').checked=plated
  if(plated)form.elements.finish.value=finish.slice(0,-plating.length)
  syncSpecs(form)
  form.addEventListener('input',()=>syncSpecs(form))
  form.addEventListener('change',event=>{
    const list=event.target
    if(!list.dataset.fill)return
    const input=form.elements[list.dataset.fill]
    input.value=list.value
    list.value=''
    input.focus()
    input.dispatchEvent(new Event('input',{bubbles:true}))
  })
  // 접힌 세부 사양에 잘못된 값이 있으면 펼쳐야 브라우저가 그 칸과 이유를 보여 준다.
  form.addEventListener('invalid',event=>{
    const details=event.target.closest('details')
    if(details)details.open=true
  },true)
}
function readSpecs(form){
  const data=Object.fromEntries(new FormData(form))
  if(canEditSpecs(form))data.drill_holes=data.drill_holes.replaceAll(',','').trim()
  for(const key of ['width','height','thickness','layers','customer_id','cols','rows',
    'array_cols','array_rows','kit_width','kit_height','drill_holes','min_drill']){
    if(key in data)data[key]=data[key]===''?null:Number(data[key])
  }
  for(const same of form.querySelectorAll('[data-same]')){
    if(canEditSpecs(form)&&same.checked)data[same.dataset.same+'_bottom']=data[same.dataset.same+'_top']
  }
  if(canEditSpecs(form)&&form.querySelector('[data-plating]').checked)data.finish=data.finish.trim().replace(/\+단자금$/,'')+plating
  if(form.elements.array_none)data.array_none=form.elements.array_none.checked
  if((data.width===null)!==(data.height===null))throw Error('PCS 크기는 가로와 세로를 모두 입력해 주세요.')
  if((data.kit_width===null)!==(data.kit_height===null))throw Error('KIT 크기는 가로와 세로를 모두 입력해 주세요.')
  if(['width','height','thickness','kit_width','kit_height'].some(k=>typeof data[k]==='number'&&data[k]<=0))throw Error('크기와 두께는 0보다 크게 입력해 주세요.')
  if(data.array_none&&data.kit_width&&!form.elements.width.value)throw Error('ARRAY가 없는 단품에 KIT 크기를 적으면 PCS 크기도 입력해 주세요.')
  if('array_cols' in data&&(data.array_cols===null)!==(data.array_rows===null))throw Error('ARRAY는 가로와 세로 개수를 모두 입력해 주세요.')
  if('cols' in data&&!Number.isSafeInteger(data.cols*data.rows))throw Error('키트 구성 수량을 확인해 주세요.')
  if(data.name!==undefined&&!data.name.trim())throw Error('제품명을 입력해 주세요.')
  return data
}
/* read는 이 양식이 읽은 값({seen})이다. 함께 보내 그사이 다른 사람이 바꾼 값을 덮어쓰지 않는다. 저장하면 보낸 값으로 바꾼다.
   다시 그리지 못한 채 이어서 저장해도 제 저장과 부딪히지 않고, 새로 읽은 자료에 남이 바꾼 것이 있으면 여전히 알게 된다.
   next가 있으면 저장한 뒤에도 창을 두고 이어서 등록한다. 뒤의 화면을 다시 그린 다음에 부른다. */
async function submitProduct(form,url,extra,{read,next,body=data=>({...data,...extra,...read})}={}){
  const notice=form.querySelector('[role=status]')
  const buttons=form.querySelectorAll('[type=submit],.reset')
  const lock=on=>{for(const button of buttons)button.disabled=on}
  let data
  notice.classList.remove('done')
  try{data=readSpecs(form)}catch(error){notice.textContent=error.message;return}
  const at=location.hash,back=redrawHere(),here=()=>form.isConnected&&productDialog.open&&location.hash===at
  // 다시 그리는 동안에만 창을 둔다. 표시가 남으면 다른 까닭으로 그릴 때 닫혀야 할 창이 남는다.
  const redraw=!next?back:Object.assign(async()=>{
    productDialog.stay=at
    try{return await back()}finally{productDialog.stay=undefined}
  },back)
  let made=false
  lock(true)
  try{
    const result=await fetch(url,{method:'POST',body:JSON.stringify(body(data))})
    if(!result.ok){
      tell(notice,await reason(result,'제품 정보를 확인해 주세요.'))
      if(read&&result.status===409)await catchUp(form,redraw)
      return
    }
    productDialog.onclose=null
    if(read)read.seen={...read.seen,...data}
    made=extra.action==='create'||!!result.headers.get('Location')
    if(result.headers.get('Location'))return await openSaved(result,redraw)
    if(await redraw()){
      const message=app.querySelector('#products [role=status],#productSpecs [role=status]')
      if(message)message.textContent=extra.action==='create'?'제품을 등록하고 요청에 추가했습니다.':
        extra.action==='add'?'품목을 요청에 추가했습니다.':extra.action?'제품을 저장했습니다.':'제품 사양을 저장했습니다.'
    }else if(extra.action==='create'&&!here())alert(`‘${data.name}’ 제품을 등록하고 요청에 추가했습니다.`)
    if(next&&here()){
      made=false
      lock(false)
      next(true)
    }
  }catch(error){
    // 답을 받지 못했으면 뒤의 화면을 새로 그려 등록됐는지 보이고 나서 단추를 켠다. 다시 그리지 못했으면 켜지 않는다.
    if(next&&!error.saved&&here()){
      made=true
      if(await redraw().then(()=>here(),()=>false)){
        made=false
        lock(false)
        return next(false)
      }
    }
    tell(notice,error.saved||'새로고침 후 저장 여부를 확인해 주세요.')
  }finally{lock(made)}
}
// 먼저 바뀐 것이 있어 저장하지 못했으면 자료만 새로 읽는다. 적은 값은 그대로 두고, 창이면 닫을 때 뒤의 화면을 다시 그린다.
// 제품 분석에서는 부르지 않는다. 마칠 때 화면이 읽은 사양과 견주므로, 몰래 새로 읽으면 보지 않은 값으로 마칠 수 있다.
async function catchUp(form,redraw){
  if(form.closest('dialog'))productDialog.onclose=()=>{
    productDialog.onclose=null
    redraw().catch(()=>{})
  }
  await reread().catch(()=>{})
}
const itemTypes=['신규','반복','수정']
// 바꾸면 구분이 수정이 되는 값들이다. 1.60과 1.6처럼 적은 모양만 다르면 같은 값이 되게 읽는다.
function modelValues(form){
  const {name,note,array_none,array_cols,array_rows}=form.elements,plated=form.querySelector('[data-plating]').checked
  const number=text=>text&&String(Number(text.replaceAll(',','')))
  const values=[...form.querySelectorAll('.combo input,[name$=width],[name$=height]')].map(({name,type,value})=>{
    value=value.trim()
    if(type==='number'||name==='drill_holes')return number(value)
    if(name==='finish')return value+(plated?plating:'')
    return name.startsWith('cu_')?value.replace(/\s*oz$/i,''):value
  })
  return [name.value.trim(),note.value.trim(),...values,array_none.checked?'없음':array_cols.value+array_rows.value&&`${number(array_cols.value)}x${number(array_rows.value)}`]
}
// 반복 제품의 값을 하나라도 바꾸면 구분을 수정으로, 모두 되돌리면 반복으로 바꿔 보여 준다. 직접 고르면 그 값을 둔다.
// 저장할 때는 보이는 구분을 그대로 보낸다.
function followType(form){
  const field=form.elements.type,before=modelValues(form)
  let picked=false
  form.addEventListener('input',event=>{
    if(event.target===field)picked=true
    else if(!picked)field.value=modelValues(form).some((value,i)=>value!==before[i])?'수정':'반복'
  })
}
// request가 있으면 견적요청의 품목을 저장하고, order가 있으면 발주 화면에 모델로 담고, 없으면 제품 목록에 제품을 등록한다.
// order.analysis가 있으면 제품 분석에서 연 발주 모델이고 바로 저장한다.
// item과 copy로 수정과 복사를 구분한다.
// mails와 key를 받으면 왼쪽에 메일을 함께 보인다. 보일 메일이 없으면 양식만 있는 창이다.
function openProductDialog({customer,request,order,item,variant,copy=false,name='',mails=[],key}={}){
  const dialog=productDialog
  const editing=item&&!copy,model=request||order
  const {analysis}=order||{},readOnly=!can(request||analysis?'quotes':order?'orders':'products')
  const locked=readOnly||!!request&&!['접수','분석 중'].includes(request.status)||!!order&&editing&&!(analysis?['분석']:['분석','대기']).includes(item.status)
  const combo=item&&getCombos().find(c=>c.id===item.combo_id)
  const kit=combo||item
  const filled=analysis&&!locked&&can('products')?blankSpecs(item.spec):{}
  const values=variant||(!item?{...order?{}:newSpecs,name}:
    order?{...item.spec,...filled}:{...item,kit_width:kit.kit_width,kit_height:kit.kit_height})
  const notes=[
    copy?`‘${values.name}’의 값을 복사했습니다. ${order?'올리면':'저장하면'} 새 제품으로 추가되고 원래 제품은 바뀌지 않습니다.`:'',
    readOnly?'조회 전용입니다.':locked?request?`${request.status}한 견적요청이라 고칠 수 없습니다.`:analysis&&item.status!=='취소'?'분석을 마친 모델입니다. 사양은 발주 상세에서 고칩니다.':
      `${item.status}한 모델이라 고칠 수 없습니다. ${analysis?'재개하면':'대기로 되돌리면'} 고칠 수 있습니다.`:'',
    Object.keys(filled).length?`빈칸에 처음 값을 넣었습니다: ${[...new Set(Object.keys(filled).map(key=>specNames[key]))].join(', ')}. 확인해 주세요.`:'',
    !request&&!locked&&!can('products')?'제품은 조회 전용입니다. 구분, KIT 크기, ARRAY만 변경할 수 있습니다.':'',
    can('products')&&order&&editing&&item.product_id&&!locked?'사양은 이 발주에 저장됩니다. 제품 기본 사양은 분석 완료 시에만 갱신합니다.':'',
    analysis&&!locked?'구분을 바꿔도 분석 중으로 남습니다. 분석 완료 시 신규는 제품에 반영하고 반복·수정은 제품 기본 사양 갱신을 선택할 수 있습니다.':'',
    request&&(editing||variant)&&!locked?'변경한 사양은 이 품목에만 저장됩니다.':'',
    editing&&item.type==='반복'&&!locked?'하나라도 바꾸면 구분이 반복에서 수정으로 바뀝니다. 다르게 하려면 구분을 직접 고르세요.':'',
    editing&&item.combo_id&&!locked?'조합한 제품의 KIT 크기는 요청 제품 표의 KIT 사이즈에서 고칩니다.':'',
  ].filter(Boolean)
  const read={seen:item},reset=!locked&&!!(request||analysis),creating=!!request&&!editing&&!variant
  // [초기화]는 양식만 새로 그린다. 왼쪽의 메일은 그대로 둔다.
  function drawForm(){
    const form=document.createElement('form')
    form.className='measure'
    form.innerHTML=`<div class="formBody"><h2 id="productHeading">${variant?'다른 사양 추가':'제품 '+(locked?'보기':editing?'수정':'등록')}</h2>
      ${notes.map(note=>`<small class="note">${safe(note)}</small>`).join('')}
      ${model?'':`<div class="pickCustomer"><label>고객사 (필수)<select name="customer_id" required ${customer?'disabled':''}>
        <option value="">고객사 선택</option>${customers.options(customer)}
      </select></label>${customer?'':customers.addButton()}</div>`}
      <label>제품명 (필수)<input name="name" maxlength="100" required></label>
      ${model&&!editing&&!variant?'<div class="sameName" aria-live="polite"></div>':''}
      ${model?`<label>구분<select name="type">${itemTypes.map(type=>`<option>${type}</option>`).join('')}</select></label>`:''}
      ${specFields(!!model)}
      ${model?`<b>ARRAY</b>
      <div class="pair">
        <label>가로 개수<input type="number" name="array_cols" min="1"></label>
        <label>세로 개수<input type="number" name="array_rows" min="1"></label>
        <label class="check"><input type="checkbox" name="array_none">ARRAY 없음</label>
      </div>`:`<b>키트 배열</b>
      <div class="fields">
        <label>가로 개수<input type="number" name="cols" min="1" value="1" required></label>
        <label>세로 개수<input type="number" name="rows" min="1" value="1" required></label>
      </div>
      <small id="kitPreview"></small>`}
      ${detailFields()}</div>
      <div class="formFoot"><div role="status"></div>
      <div class="productActions"><div><button type="button" class="closeForm">${locked?'닫기':'취소'}</button>${reset?'<button type="button" class="reset">초기화</button>':''}</div>
        ${locked?'':`<button type="submit">${variant?'요청에 추가':order&&!analysis?editing?'담기':'모델 추가':editing?'저장':request?'등록 후 요청에 추가':'등록'}</button>`}</div></div>`
    dialog.querySelector('form')?.remove()
    dialog.append(form)
    if(request&&(editing||variant)&&!locked)form.dataset.quoteItem=''
    bindSpecs(form,values)
    // 조합 원본을 수정할 때만 KIT 크기를 보내지 않아 해제 후 쓸 개별 크기를 남긴다.
    if(editing&&combo)for(const name of ['kit_width','kit_height'])form.elements[name].disabled=true
    if(model)form.elements.type.value=editing?item.type:variant?'수정':'신규'
    if(editing&&item.type==='반복')followType(form)
    function previewKit(){
      const {cols,rows,width,height}=form.elements
      const count=cols.valueAsNumber*rows.valueAsNumber
      const preview=form.querySelector('#kitPreview')
      if(!cols.validity.valid||!rows.validity.valid||!Number.isSafeInteger(count)){
        preview.textContent='가로와 세로 개수를 1 이상의 정수로 입력하세요.'
        return
      }
      const x=width.valueAsNumber,y=height.valueAsNumber
      const w=x*cols.valueAsNumber,h=y*rows.valueAsNumber
      const label=`제품 ${count.toLocaleString('ko-KR')}개로 구성된 키트 1개 · `
      preview.textContent=label+(w>0&&h>0&&Number.isFinite(w+h)
        ?`${Number(w.toPrecision(15))} × ${Number(h.toPrecision(15))} mm`
        :'제품 크기를 입력하면 키트 크기가 계산됩니다.')
    }
    if(!model){
      customers.bindAdd(form,()=>'',id=>{
        form.elements.customer_id.innerHTML='<option value="">고객사 선택</option>'+customers.options(id)
        form.elements.customer_id.focus()
      })
      form.addEventListener('input',previewKit)
      previewKit()
    }
    const lookAgain=model&&!editing&&!variant?bindSameName(form,order||quoteScreen(request)):undefined
    if(locked)form.querySelectorAll('input,select,textarea').forEach(el=>el.disabled=true)
    form.querySelector('.closeForm').onclick=()=>dialog.close()
    if(reset)form.querySelector('.reset').onclick=()=>{
      drawForm()
      dialog.querySelector('form :is(input,select,textarea):enabled').focus()
    }
    const notice=form.querySelector('[role=status]')
    let typed=false
    form.addEventListener('input',()=>{
      typed=true
      // 다음 제품까지 등록된 것으로 보이지 않게 한다.
      if(notice.classList.contains('done'))notice.textContent=''
    })
    // 이어서 등록할 수 있게 창을 맞춘다. known은 등록된 것을 아는지다. 답을 기다리는 동안 적거나 메일을 보고 있었으면 초점을 옮기지 않는다.
    function next(known){
      lookAgain()
      notice.classList.toggle('done',known)
      notice.textContent=known?'등록되었습니다.':'저장 결과를 확인하지 못했습니다. 뒤의 요청 제품에 없더라도 아직 처리 중일 수 있으니, 잠시 뒤 확인하고 다시 등록해 주세요.'
      if(known){
        if(typed||dialog.querySelector('.besideMail')?.contains(document.activeElement))return
        form.elements.name.focus()
        form.elements.name.select()
        return
      }
      const same=form.querySelector('.sameName')
      if(same.hasChildNodes())same.scrollIntoView({block:'nearest'})
      if(document.activeElement===document.body)focusText(notice)
    }
    // 저장한 뒤에도 창이 남으므로, 더블클릭의 둘째 클릭이나 누르고 있는 Enter가 다시 켜진 단추로 한 번 더 저장하지 않게 한다.
    if(creating&&!locked){
      form.querySelector('[type=submit]').onclick=event=>{if(event.detail>1)event.preventDefault()}
      form.onkeydown=event=>{if(event.key==='Enter'&&event.repeat&&event.target.tagName!=='TEXTAREA')event.preventDefault()}
    }
    form.onsubmit=event=>{
      event.preventDefault()
      if(locked)return
      if(analysis)return submitProduct(form,'./order-analysis',{action:'update'},{body:data=>order.body(data,item)})
      if(order){
        try{order.keep(readSpecs(form),editing&&item,copy)}catch(error){
          form.querySelector('[role=status]').textContent=error.message
          return
        }
        return dialog.close()
      }
      typed=false
      submitProduct(form,request?'./quote-items':'./products',
        editing?{action:'update',quote:request.qid,item:item.id,...(request.reanalysis?{version:item.review_version}:{})}:
        variant?{action:'add',quote:request.qid,product:variant.id}:
        request?{action:'create',quote:request.qid,copy}:
        customer?{customer_id:customer}:{},
        editing?{read}:creating?{next}:{})
    }
    return form
  }
  dialog.replaceChildren()
  dialog.classList.remove('beside')
  const form=drawForm()
  dialog.showModal()
  dialog.scrollTop=0
  if(!mails.length)return
  const side=document.createElement('div')
  side.className='besideMail'
  dialog.prepend(side)
  if(!showBeside(side,mails,key))return side.remove()
  dialog.classList.add('beside')
  form.querySelector('.formBody').scrollTop=0
  if(locked)form.querySelector('.closeForm').focus()
}
// 새로 등록하려는 이름의 제품이 이 고객사에 이미 있으면 알린다. 그래도 같은 이름으로 등록할 수 있다.
function bindSameName(form,screen){
  const {name}=form.elements,notice=form.querySelector('.sameName')
  let owned,used,shown=''
  const show=()=>{
    const key=nameKey(name.value)
    if(key===shown)return
    shown=key
    const same=key?owned.filter(p=>nameKey(p.name)===key):[]
    notice.innerHTML=same.length?`같은 이름의 제품이 있습니다.${same.map(p=>`<div class="hit"><div><b>${safe(p.name)}</b><small>${productFacts(p)}</small></div>
      <button type="button" class="quiet" data-same-product="${p.id}">${used.has(p.id)&&screen.variant?'다른 사양 추가':'이 제품 넣기'}</button></div>`).join('')}`:''
  }
  // 등록한 뒤에는 새 제품 목록으로 다시 본다.
  const lookAgain=()=>{
    owned=getProducts().filter(p=>p.customer_id===screen.customer_id)
    used=screen.used()
    shown=''
    show()
  }
  form.addEventListener('input',show)
  notice.onclick=event=>{
    const id=event.target.dataset.sameProduct
    if(!id)return
    const p=getProduct(Number(id))
    productDialog.close()
    findItem(screen,`${p.name} ${p.code}`)
  }
  lookAgain()
  return lookAgain
}
return {specFields,detailFields,bindSpecs,submitProduct,open:openProductDialog}
}
