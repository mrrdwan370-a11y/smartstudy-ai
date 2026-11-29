(function(){
const I18N = window.I18N || {};
window.T = s => I18N[s] || s;
function csrf(){const m=document.cookie.match(/csrftoken=([^;]+)/);return m?m[1]:(document.querySelector('[name=csrfmiddlewaretoken]')||{}).value||''}
window.api = async function(path, opts){
  opts = opts||{}; const h = {'X-CSRFToken': csrf()};
  let body = opts.body;
  if(body && !(body instanceof FormData)){h['Content-Type']='application/json'; body = JSON.stringify(body)}
  const r = await fetch('/api/v1/'+path, {method: opts.method||(body?'POST':'GET'), headers:h, body, credentials:'same-origin'});
  let j = {}; try{ j = await r.json() }catch(e){}
  if(!r.ok){ const e = new Error(j.error || j.detail || ('HTTP '+r.status)); e.status=r.status; e.data=j; throw e }
  return j;
};
window.toast = function(msg){const t=document.createElement('div');t.className='toast';t.textContent=msg;document.body.appendChild(t);setTimeout(()=>t.remove(),3800)};
window.esc = s => String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
window.barChart = function(el, data, key, label, max){
  max = max || Math.max(1, ...data.map(d=>d[key]));
  el.innerHTML = data.map(d=>`<div class="col"><span class="v">${d[key]}</span><div class="b" style="height:${Math.max(2,Math.round(d[key]/max*100))}%"></div><span>${esc(d[label])}</span></div>`).join('');
};
document.addEventListener('click', e=>{
  const b=e.target.closest('[data-burger]'); if(b){document.querySelector('.side').classList.toggle('open')}
});
})();
