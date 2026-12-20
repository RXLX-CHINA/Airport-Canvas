const $=s=>document.querySelector(s);
$('#toggle').onclick=()=>$('#nav').classList.toggle('show');
const light=$('dialog');
document.querySelectorAll('.shot').forEach(a=>a.onclick=e=>{
 if(e.ctrlKey||e.metaKey||!light.showModal)return;
 e.preventDefault();
 const image=light.querySelector('img');
 image.src=a.href;image.alt=a.querySelector('img').alt;image.className='';
 light.showModal();
});
light.querySelector('img').onclick=e=>e.target.classList.toggle('big');
light.onclick=e=>{if(e.target===light||e.target.tagName==='BUTTON')light.close()};
document.addEventListener('keydown',e=>{
 if(e.key==='Escape')$('#nav').classList.remove('show');
 if(e.key==='/'&&!/INPUT|TEXTAREA|SELECT/.test(e.target.tagName)&&!light.open){e.preventDefault();($('#find input')||$('form input')).focus()}
});
if($('#find')){
 const input=$('#find input'),cat=$('#cat'),list=$('#results'),more=$('#more');
 const params=new URLSearchParams(location.search);
 input.value=params.get('q')||'';
 for(const name of new Set(wiki.map(x=>x[0])))cat.add(new Option(name,name));
 cat.value=params.get('c')||'';
 let matches=[],words=[],shown=0;
 function highlight(el,s){
  if(!words.length){el.textContent=s;return}
  const lower=s.toLowerCase();let start=0;
  while(start<s.length){
   let best=s.length,hit='';
   for(const w of words){let idx=lower.indexOf(w,start);if(idx>=0&&idx<best){best=idx;hit=w}}
   el.append(s.slice(start,best));if(!hit)break;
   const m=document.createElement('mark');m.textContent=s.slice(best,best+hit.length);el.append(m);start=best+hit.length;
  }
 }
 function next(){
  for(const {row:[group,title,desc,href]} of matches.slice(shown,shown+15)){
   const card=document.createElement('a');card.className='result';card.href=href;
   const label=document.createElement('small');label.textContent=group;
   const h=document.createElement('h3');highlight(h,title);
   let at=words.map(w=>desc.toLowerCase().indexOf(w)).filter(x=>x>=0).sort((a,b)=>a-b)[0]||0;
   let start=Math.max(0,at-32);
   const p=document.createElement('p');highlight(p,(start?'…':'')+desc.slice(start,start+130)+(desc.length>start+130?'…':''));
   card.append(label,h,p);list.append(card);
  }
  shown+=15;more.hidden=shown>=matches.length;
 }
 function search(update=true){
  const q=input.value.trim().normalize('NFKC').toLowerCase();
  words=q.split(/\s+/).filter(Boolean);
  matches=[];
  for(const row of wiki){
   const [group,title,desc,href,tags]=row;
   if(cat.value&&group!==cat.value)continue;
   const label=title.normalize('NFKC').toLowerCase();
   const full=[group,label,desc,tags].join(' ').normalize('NFKC').toLowerCase();
   if(!words.every(w=>full.includes(w)))continue;
   const score=(label===q?100:0)+words.reduce((s,w)=>s+(label.includes(w)?10:0)+(tags.toLowerCase().includes(w)?3:0),0);
   matches.push({row,score})
  }
  matches.sort((a,b)=>b.score-a.score);list.replaceChildren();shown=0;
  $('#count').textContent=matches.length?'找到 '+matches.length+' 条结果':'没有匹配结果。试试较短的词，或清除分类筛选。';
  next();
  if(update)try{history.replaceState(null,'','?'+new URLSearchParams({q:input.value,c:cat.value}))}catch{}
 }
 input.oninput=cat.onchange=()=>search();$('#find').onsubmit=e=>{e.preventDefault();search()};
 more.onclick=next;$('#reset').onclick=()=>{input.value=cat.value='';search();input.focus()};search(false);
}
