// 업무 화면이 함께 쓰는 찾기 창.
const finder=document.querySelector('#finder')
export const foundLimit=50
export const moreFound=count=>count>foundLimit?`<small>${count-foundLimit}건이 더 있습니다. 찾는 말을 더 적어 주세요.</small>`:''
// 목록만 다시 그려 한글을 이어 치는 동안 입력이 끊기지 않게 한다.
export function openFinder(title,label,draw,rest){
  finder.innerHTML=`<form><h2 id="finderHeading">${title}</h2><label>${label}<input type="search" name="words" autocomplete="off"></label>
    <div class="found" tabindex="-1"></div>${rest}</form>`
  const form=finder.querySelector('form'),words=form.elements.words,found=form.querySelector('.found')
  const show=()=>{found.innerHTML=draw(words.value);found.scrollTop=0}
  words.oninput=show
  // 화면을 다시 그려도 창을 남기려면 연 쪽에서 stay에 그 주소를 적는다. render가 새 자료로 redraw를 부른다.
  finder.stay=null
  finder.redraw=()=>{found.innerHTML=draw(words.value)}
  words.onkeydown=event=>{if(event.key==='Enter')event.preventDefault()}
  form.querySelector('.productActions [type=button]').onclick=()=>finder.close()
  finder.onclose=null
  show()
  finder.showModal()
  return form
}
