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
  const pn=e.target.closest('[data-pn]'),hd=document.querySelector('.pub-nav');if(hd){if(pn){hd.classList.toggle('open');return}if(e.target.closest('#pn a.l,#pn a.cta')||!e.target.closest('.pub-nav'))hd.classList.remove('open')}
  const b=e.target.closest('[data-burger]'); if(b){document.querySelector('.side').classList.toggle('open');return}
  if(!e.target.closest('.side')){const sd=document.querySelector('.side');if(sd)sd.classList.remove('open')}
});
})();

/* Minimal safe markdown for tutor answers: input is escaped first, then a few patterns are turned into tags. */
window.md = function(src){
  let s = esc(src).replace(/\r/g,'');
  const math = m => m.replace(/\\frac\{([^{}]*)\}\{([^{}]*)\}/g,'($1)/($2)').replace(/\\times/g,'×').replace(/\\cdot/g,'·').replace(/\\div/g,'÷')
    .replace(/\\leq?/g,'≤').replace(/\\geq?/g,'≥').replace(/\\neq/g,'≠').replace(/\\sqrt\{([^{}]*)\}/g,'√($1)').replace(/\\(?:text|mathrm)\{([^{}]*)\}/g,'$1')
    .replace(/\^\{([^{}]*)\}/g,'^$1').replace(/_\{([^{}]*)\}/g,'_$1').replace(/\\([a-zA-Z]+)/g,'$1').replace(/[{}]/g,'');
  s = s.replace(/\\\(([\s\S]*?)\\\)/g,(_,m)=>'<i class="mth">'+math(m)+'</i>').replace(/\\\[([\s\S]*?)\\\]/g,(_,m)=>'<i class="mth">'+math(m)+'</i>');
  s = s.replace(/&lt;br\s*\/?&gt;/g,'<br>');
  const lines = s.split('\n'), out = []; let i = 0;
  const inl = t => t.replace(/`([^`]+)`/g,'<code>$1</code>').replace(/\*\*([^*]+)\*\*/g,'<b>$1</b>').replace(/(^|[^*])\*([^*\s][^*]*)\*/g,'$1<em>$2</em>');
  while (i < lines.length) {
    const l = lines[i];
    if (/^\s*\|.*\|\s*$/.test(l) && i+1 < lines.length && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i+1])) {
      const row = r => r.trim().replace(/^\||\|$/g,'').split('|').map(c=>inl(c.trim()));
      let h = '<table class="mdt"><thead><tr>' + row(l).map(c=>'<th>'+c+'</th>').join('') + '</tr></thead><tbody>'; i += 2;
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) { h += '<tr>' + row(lines[i]).map(c=>'<td>'+c+'</td>').join('') + '</tr>'; i++; }
      out.push(h + '</tbody></table>'); continue;
    }
    let m;
    if ((m = l.match(/^(#{1,4})\s+(.*)$/))) { out.push('<h4>'+inl(m[2])+'</h4>'); i++; continue; }
    if (/^\s*(-{3,}|\*{3,})\s*$/.test(l)) { out.push('<hr>'); i++; continue; }
    if (/^&gt;\s?/.test(l)) { let b=[]; while (i<lines.length && /^&gt;\s?/.test(lines[i])) { b.push(inl(lines[i].replace(/^&gt;\s?/,''))); i++; } out.push('<blockquote>'+b.join('<br>')+'</blockquote>'); continue; }
    if (/^\s*[-*]\s+/.test(l)) { let b=''; while (i<lines.length && /^\s*[-*]\s+/.test(lines[i])) { b+='<li>'+inl(lines[i].replace(/^\s*[-*]\s+/,''))+'</li>'; i++; } out.push('<ul>'+b+'</ul>'); continue; }
    if (/^\s*\d+[.)]\s+/.test(l)) { let b=''; while (i<lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) { b+='<li>'+inl(lines[i].replace(/^\s*\d+[.)]\s+/,''))+'</li>'; i++; } out.push('<ol>'+b+'</ol>'); continue; }
    out.push(l.trim() ? '<p>'+inl(l)+'</p>' : ''); i++;
  }
  return out.join('');
};
