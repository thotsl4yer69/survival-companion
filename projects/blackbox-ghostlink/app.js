'use strict';
// No outside JS libraries, CDNs, telemetry services or remote fonts.
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const clean = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const state = { status:null, supplies:[], messages:[], knowledge:[], notes:[], waypoints:[], telemetry:[], events:[], checklist:[], library:null };
function stored(key,fallback=null){try{const v=localStorage.getItem(key);return v===null?fallback:JSON.parse(v);}catch{return fallback;}}
function store(key,value){try{localStorage.setItem(key,JSON.stringify(value));}catch{}}
let token = '';
try { token = sessionStorage.getItem('blackbox_access_token') || ''; } catch {}
let noticeTimer;
let tileZoom = null;
let tileObjectURLs=[];
let tileRequestGeneration=0;

function notice(message) {
  $('#notice').textContent = message;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { $('#notice').textContent = ''; }, 6500);
}
function authenticatedHeaders(extra={}) {
  return {...extra, ...(token ? {'Authorization':'Bearer ' + token} : {})};
}
async function api(path, method='GET', payload=null, signal=undefined) {
  const options = {method, headers:authenticatedHeaders(payload===null ? {} : {'Content-Type':'application/json'})};
  if(signal)options.signal=signal;
  if(payload!==null) options.body = JSON.stringify(payload);
  let response;
  try { response = await fetch('/api/' + path, options); }
  catch (error) { $('#api-state').textContent='Not connected'; $('#api-state').className='chip error'; throw Error('The BLACKBOX server on this machine is not answering: ' + error.message); }
  if(response.status===401) { try { await response.text(); } catch {} $('#auth-gate').hidden=false; throw Error('Access token required or rejected'); }
  let data;
  try { data=await response.json(); }
  catch { throw Error('Unexpected server response'); }
  if(!response.ok) throw Error(data.error || `HTTP ${response.status}`);
  return data;
}
async function fetchFile(path, filename) {
  const response = await fetch('/api/' + path, {headers:authenticatedHeaders()});
  if(response.status===401) {try { await response.text(); } catch {} $('#auth-gate').hidden=false;throw Error('Access token required');}
  if(!response.ok) throw Error(`Could not export (${response.status})`);
  const blob=await response.blob(), url=URL.createObjectURL(blob), a=document.createElement('a');
  a.href=url; a.download=filename; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function empty(text) {return `<div class="empty">${clean(text)}</div>`;}
// ---- Markdown: escape first, then a small safe subset (headings, lists, bold/italic/code, http(s) and local links)
function mdInline(escaped){
  return escaped
    .replace(/`([^`\n]{1,300})`/g,'<code>$1</code>')
    .replace(/\*\*([^*\n]+?)\*\*|__([^_\n]+?)__/g,(m,a,b)=>`<strong>${a||b}</strong>`)
    .replace(/(^|[\s(])\*(?=\S)([^*\n]*?\S)\*(?=[\s).,;:!?]|$)/g,'$1<em>$2</em>')
    .replace(/(^|[\s(])_(?=\S)([^_\n]*?\S)_(?=[\s).,;:!?]|$)/g,'$1<em>$2</em>');
}
function mdLinks(escaped){
  return escaped.replace(/\[([^\]\n]{1,200})\]\(([^)\s]{1,500})\)/g,(m,text,url)=>/^(https?:\/\/|\/(?!\/)|#)/i.test(url)?`<a href="${url}" target="_blank" rel="noopener noreferrer">${text}</a>`:text);
}
function md(text,opts={}){
  const out=[];let list=null,para=[];
  const inline=t=>mdLinks(mdInline(t));
  const flush=()=>{if(para.length){out.push('<p>'+inline(para.join(' '))+'</p>');para=[];}};
  const close=()=>{if(list){out.push(`</${list}>`);list=null;}};
  for(const raw of clean(text).replace(/\r\n?/g,'\n').split('\n')){
    const line=raw.replace(/^\s*&gt;\s?/,'').trimEnd();let m;
    if(!line.trim()){flush();close();continue;}
    if((m=line.match(/^\s{0,3}(#{1,6})\s+(.+?)\s*#*$/))){flush();close();const lvl=m[1].length<=1?4:5;out.push(opts.headings?`<h${lvl}>${inline(m[2])}</h${lvl}>`:`<strong class="mdh">${inline(m[2])}</strong>`);continue;}
    if((m=line.match(/^\s*[-*+•]\s+(.*)$/))){flush();if(list!=='ul'){close();out.push('<ul>');list='ul';}out.push('<li>'+inline(m[1])+'</li>');continue;}
    if((m=line.match(/^\s*\d{1,3}[.)]\s+(.*)$/))){flush();if(list!=='ol'){close();out.push('<ol>');list='ol';}out.push('<li>'+inline(m[1])+'</li>');continue;}
    if(/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(line)){flush();close();continue;}
    if(/^\s*\|.*\|\s*$/.test(line)){flush();close();if(!/^\s*\|[\s:|-]+\|\s*$/.test(line))out.push('<p>'+inline(line.trim().replace(/^\||\|$/g,'').split('|').map(c=>c.trim()).filter(Boolean).join(' · '))+'</p>');continue;}
    close();para.push(line.trim());
  }
  flush();close();return out.join('');
}
// Plain text for previews: markdown markers removed.
function plain(text){
  return String(text??'').replace(/\[([^\]]*)\]\([^)]*\)/g,'$1').replace(/^\s{0,3}#{1,6}\s+(.+?)\s*#*$/gm,(m,t)=>/[.:!?]$/.test(t)?t:t+':').replace(/^\s*(?:[-*+•]|\d{1,3}[.)])\s+/gm,'')
    .replace(/\*\*|__|`/g,'').replace(/(^|\s)[*_](?=\S)/g,'$1').replace(/(\S)[*_](?=\s|[.,;:!?]|$)/g,'$1').replace(/\s+/g,' ').trim();
}
// One answer sentence: inline formatting only (passages are split mid-markdown).
function sentenceHtml(text){return mdInline(clean(String(text??'').replace(/(^|\s)#{1,6}\s+/g,'$1').replace(/^\s*(?:[-*+•]|\d{1,3}[.)])\s+/,'')));}
function tag(text,className=''){return `<span class="tag ${className}">${clean(text)}</span>`;}
function record(title,body,meta='',buttons=''){
  return `<div class="record"><strong>${clean(title)}</strong><p>${clean(body)}</p><div>${meta}</div><div class="actions">${buttons}</div></div>`;
}
function button(label,action,id,extra='') {return `<button class="btn slim" data-action="${clean(action)}" data-id="${Number(id)}" ${extra}>${clean(label)}</button>`;}
function renderStatus(){
  const s=state.status;if(!s)return;
  const radioWords={'disabled':'Off','serial-connected-not-range-tested':'Connected','not-connected':'Not connected'};
  const radioWord=radioWords[s.radio.state]||s.radio.state.replace(/-/g,' ').replace(/^./,c=>c.toUpperCase());
  $('#m-service').textContent='Online';
  $('#m-radio').textContent=radioWord;
  $('#m-radio-caption').textContent=s.radio.enabled ? 'Range and delivery not tested' : 'Radio bridge switched off';
  $('#m-supplies').textContent=s.inventory.items;
  $('#m-low').textContent=s.inventory.below_minimum+' below minimum';
  $('#m-queued').textContent=s.pending_radio_messages;
  $('#m-review').textContent=s.messages_needing_manual_review+' need manual review';
  $('#radio-mini').textContent='Radio '+radioWord.toLowerCase();
  $('#radio-state').textContent='Radio '+radioWord.toLowerCase();
  $('#radio-state').className='chip '+(s.radio.state==='serial-connected-not-range-tested'?'warn':'error');
  $('#api-state').textContent='Connected';
  $('#api-state').className='chip';
  $('#version-label').textContent='v'+s.version;
  $('#footerclock').textContent='Up '+Math.floor(s.uptime_seconds/60)+' min';
  $('#components').innerHTML=[
    ['Records database',s.database==='online'?'Working':'Error',s.database==='online'?'good':'bad'],
    ['Library search',s.assistant.search_available?'Working':'Not available',s.assistant.search_available?'good':'bad'],
    ['Offline library',s.library&&s.library.zims?`${s.library.zims} ZIM files, ${Number(s.library.documents).toLocaleString()} documents`:'No ZIM files served',s.library&&s.library.zims?'good':'warn'],
    ['Local AI',s.library&&s.library.chat_model?s.library.chat_model:(s.assistant.local_model_configured?'Set up, not tested':'Search only'),s.library&&s.library.chat_model?'good':''],
    ['LoRa radio (Meshtastic)',radioWord,s.radio.state==='serial-connected-not-range-tested'?'warn':''],
    ['Home Assistant',s.home_assistant.configured?'Set up, not tested':'Not set up',s.home_assistant.configured?'warn':''],
    ['Raster basemap',s.maps.mbtiles_configured?'File set up':'Not loaded',''],
    ['GPS receiver',s.maps.gps_receiver_connected?'Connected':'Not connected',''],
  ].map(([name,value,c])=>`<div class="statusrow"><b>${clean(name)}</b><span class="${c}">${clean(value)}</span></div>`).join('');
  $('#system-status').textContent=JSON.stringify(s,null,2);
}
function daysUntil(day){
  const t=Date.parse(String(day)+'T00:00:00');if(!Number.isFinite(t))return null;
  const now=new Date();now.setHours(0,0,0,0);return Math.round((t-now.getTime())/86400000);
}
const REVIEW_STATES=['requires-manual-review','failed-transmission-uncertain','failed','release-expired'];
function renderAttention(){
  const items=[],s=state.status,lib=state.library;
  const plural=(n,w)=>`${n} ${w}${n===1?'':'s'}`;
  for(const x of state.supplies){
    if(Number(x.quantity)<Number(x.minimum))items.push(['warn',x.name,`Below minimum: ${x.quantity} ${x.unit} on hand, minimum ${x.minimum} ${x.unit}`,'supplies','Stockpile']);
    const d=x.expiry?daysUntil(x.expiry):null;
    if(d!==null&&d<0)items.push(['bad',x.name,`Expired ${plural(-d,'day')} ago (${x.expiry})`,'supplies','Stockpile']);
    else if(d!==null&&d<=30)items.push(['warn',x.name,`${d===0?'Expires today':'Expires in '+plural(d,'day')} (${x.expiry})`,'supplies','Stockpile']);
  }
  const review=state.messages.filter(m=>m.direction==='outgoing'&&REVIEW_STATES.includes(m.status));
  if(review.length)items.push(['warn',`${plural(review.length,'message')} to review before resending`,'The radio outcome is failed or unknown','messages','GHOSTLINK']);
  if(s){
    if(s.database!=='online')items.push(['bad','Local database error','Records may not be saving','system','System']);
    if(s.radio.enabled&&s.radio.state!=='serial-connected-not-range-tested')items.push(['warn','Radio bridge is on but not connected',s.radio.state.replace(/-/g,' '),'messages','GHOSTLINK']);
  }
  if(lib){
    const k=lib.kiwix||{},o=lib.ollama||{},v=lib.vault||{};
    if(v.configured&&!v.present)items.push(['bad','Vault not found',`Check the drive is connected (${v.path||'no path'})`,'knowledge','Library']);
    else if(!v.configured)items.push(['warn','No Vault connected','The offline library, maps and print files live on the Vault','knowledge','Library']);
    if(v.present&&!k.reachable)items.push(['bad','Offline library is not running','kiwix-serve is not answering: restart BLACKBOX','knowledge','Library']);
    if(!o.reachable)items.push(['warn','Local AI (Ollama) is not running','Answers will be quoted passages only','knowledge','Library']);
    else if(!o.chat_model)items.push(['warn','No answer model installed','Answers will be quoted passages only','knowledge','Library']);
  }
  items.sort((a,b)=>(a[0]==='bad'?0:1)-(b[0]==='bad'?0:1));
  const acts=items.filter(i=>i[0]==='bad').length,watches=items.length-acts;
  const level=!s?'checking':acts?'act':watches?'watch':'ok';
  $('#readiness').dataset.level=level;
  $('#readiness-word').textContent={checking:'Checking',act:'Act now',watch:'Check soon',ok:'All clear'}[level];
  $('#attention-count').textContent=!s?'Looking at supplies, messages and services…':
    level==='ok'?`Nothing below minimum or expiring in the next 30 days, no messages waiting for review${lib?', and the library is running':''}.`:
    [acts?plural(acts,'thing')+' to deal with now':'',watches?plural(watches,'thing')+' to check soon':''].filter(Boolean).join(', ')+'.';
  $('#attention-list').innerHTML=items.map(([c,title,detail,tab,label])=>
    `<li class="att ${c}"><div><b>${clean(title)}</b><small>${clean(detail)}</small></div><button class="btn slim" type="button" data-goto="${clean(tab)}">${clean(label)}</button></li>`).join('');
}
function renderRecent(){
  const notes=state.notes.slice(0,3),points=state.waypoints.slice(0,3);
  $('#recent-notes').innerHTML=notes.length?notes.map(x=>record(x.title,plain(x.body).slice(0,140)+(plain(x.body).length>140?'…':''),`<small>${clean(x.created)}</small>`)).join(''):empty('No field notes yet.');
  $('#recent-waypoints').innerHTML=points.length?points.map(p=>record(p.name,`${Number(p.latitude).toFixed(5)}, ${Number(p.longitude).toFixed(5)}`,tag(p.category))).join(''):empty('No waypoints yet.');
}
function renderChecklist(){
  $('#readiness-list').innerHTML=state.checklist.map(x=>
    `<label><input type="checkbox" data-check="${x.id}" ${x.checked?'checked':''}> ${clean(x.title)}${x.checked_at?' <small class="muted">('+clean(x.checked_at)+')</small>':''}</label>`
  ).join('')||empty('No checklist tasks.');
}
function renderSupplies(){
  const items=state.supplies;
  $('#supply-summary').textContent=items.length+' item types';
  $('#supply-list').innerHTML=items.length?items.map(x=>{
    const low=Number(x.quantity)<Number(x.minimum), ex=x.expiry ? 'Expires '+x.expiry : 'No expiry recorded';
    const control=`<label class="muted caption">Update quantity <input aria-label="Quantity for ${clean(x.name)}" data-quantity="${x.id}" type="number" min="0" step="any" value="${x.quantity}" class="qtyinput"></label>`;
    return record(x.name,`${x.quantity} ${x.unit} on hand, minimum ${x.minimum}\n${ex}${x.notes?'\n'+x.notes:''}`,
      low?tag('Below minimum','low'):tag('Stored'),
      control+button('Save quantity','save-quantity',x.id)+button('Delete','delete-supplies',x.id));
  }).join(''):empty('Nothing recorded yet. Add what you actually have on hand: water, food, fuel, batteries, medicines.');
}
function renderMessages(){
  $('#message-summary').textContent=state.messages.length+' recent messages';
  $('#message-list').innerHTML=state.messages.length?state.messages.map(x=>{
    const dest=x.direction==='incoming'?'From '+x.sender:'To '+x.recipient;
    const canRelease=x.direction==='outgoing' && ['local-only','failed','failed-transmission-uncertain','requires-manual-review','release-expired'].includes(x.status) && state.status?.radio.state==='serial-connected-not-range-tested';
    return record(dest,x.body,tag(x.status,x.status==='failed'?'low':'')+`<small>${clean(x.created)}${x.packet_id?' · Packet '+clean(x.packet_id):''}${x.error?' · '+clean(x.error):''}</small>`,
     (canRelease?button('Release to radio','release-message',x.id):'')+button('Delete','delete-messages',x.id));
  }).join(''):empty('No messages. Local messages will not be transmitted automatically.');
}
function renderKnowledge(){
  $('#knowledge-count').textContent=state.knowledge.length+' local documents';
  $('#knowledge-list').innerHTML=state.knowledge.map(x=>{
    const text=plain(String(x.summary||'').replace(/^\s*#[^\n]*\n/,''));
    return `<button class="doccard" data-doc="${clean(x.slug)}"><strong>${clean(x.title)}</strong><span>${clean(text.slice(0,110))}${text.length>110?'…':''}</span></button>`;
  }).join('')||empty('No files indexed.');
}
const FLAG_TEXT={'weak-support':'Weak match with the cited source','uncited':'No citation for this sentence','invalid-citation':'Cited a source that does not exist'};
function flagText(f){return f.startsWith('number-not-in-source:')?'Number not found in the cited source: '+f.split(':')[1]:(FLAG_TEXT[f]||f);}
function citeLinks(refs){return (refs||[]).map(r=>`<a class="cite" href="#src-${Number(r)}" data-cite="${Number(r)}" aria-label="Source ${Number(r)}">${Number(r)}</a>`).join('');}
function sourceItem(s,verbatim=false){
  const where=[s.source,s.heading&&s.heading!==s.title?s.heading:'',s.page?'page '+s.page:''].filter(Boolean).join(', ');
  const open=s.url?`<a class="btn slim" href="${clean(s.url)}" target="_blank" rel="noopener noreferrer">Open source</a>`:(s.ref&&s.ref.kind==='local'?`<button class="btn slim" type="button" data-doc="${clean(s.ref.slug)}">Read note</button>`:'');
  const text=String(s.text||''),cut=text.length>900;
  const passage=verbatim?`<pre class="verbatim-source">${clean(text)}</pre>`:`<div class="md">${md(cut?text.slice(0,900).replace(/\s+\S*$/,'')+' …':text)}</div>`;
  return `<li id="src-${Number(s.n)}" data-kind="${clean(s.kind)}"><span class="num">${Number(s.n)}</span><strong>${clean(s.title)}</strong><small>${clean(where)}</small>${passage}<div class="actions">${open}</div></li>`;
}
function showAnswer(data,opts={}){
  const heads={model:`Answer written by <span class="model">${clean(data.model||'the local model')}</span>${data.fully_cited?', every sentence cited':'; check the marked lines against their sources'}`,
    extractive:'Quoted from the library: the closest matching lines',none:'Not in the library'};
  const sentences=(data.sentences||[]).map(s=>{
    const flags=(s.flags||[]).filter(f=>f!=='verbatim');
    const marks=flags.map(f=>`<span class="flagtag">${clean(flagText(f))}</span>`).join('');
    return `<span class="sent${flags.length?' flagged':''}">${sentenceHtml(s.text)}</span>${citeLinks(s.refs)}${marks}`;
  });
  const body=data.mode==='extractive'?sentences.map(x=>`<p>${x}</p>`).join(''):`<p>${sentences.join(' ')||clean(data.answer)}</p>`;
  const r=data.retrieval||{},g=data.generation||{};
  const n=(data.sources||[]).length;
  const took=ms=>Number(ms)<1000?`${Math.max(1,Math.round(Number(ms)||0))} ms`:fmtDuration(ms);
  const meta=[`${n} source${n===1?'':'s'}`,`searched in ${took(r.ms)}`].concat(g.ms?[`written in ${took(g.ms)}`]:[]);
  const notes=(data.notes||[]).filter(n=>!/^Extractive answer/.test(n)).map(n=>`<div class="note">${clean(n)}</div>`).join('');
  const cited=new Set((data.sentences||[]).flatMap(s=>s.refs||[]).map(Number));
  const all=data.sources||[],top=all.filter(s=>cited.has(Number(s.n)));
  const primary=top.length?top:all,extra=top.length?all.filter(s=>!cited.has(Number(s.n))):[];
  const safety=data.safety_warning?`<div class="safety-warning" role="alert"><strong>Safety warning</strong><p>${clean(data.safety_warning)}</p><p>Read the complete source passages below before acting.</p></div>`:'';
  let html=safety+`<div class="answer"><h4>${heads[data.mode]||'Answer'}</h4>${body}${notes}<div class="meta">${clean(meta.join(', '))}</div></div>`;
  if(opts.progress)html+='<div id="ask-progress" class="askprogress" role="status" aria-live="polite"></div>';
  if(primary.length)html+=`<ol class="sources">${(data.safety_warning?all:primary).map(s=>sourceItem(s,!!data.safety_warning)).join('')}</ol>`;
  if(extra.length&&!data.safety_warning)html+=`<details class="moresrc"><summary>${extra.length} more passage${extra.length===1?'':'s'} searched, not cited</summary><ol class="sources">${extra.map(s=>sourceItem(s)).join('')}</ol></details>`;
  $('#knowledge-results').innerHTML=html+`<p class="muted micro">${clean(data.warning||'')}</p>`;
}
// ---- Guides: the library by topic, and every document A to Z
const guides={topics:null,open:null,docs:{q:'',source:'',offset:0,total:0,loading:false},loadedSources:false};
async function loadGuides(){
  if(!guides.topics){
    $('#guide-topics').innerHTML=empty('Loading topics…');
    try{guides.topics=await api('guides');}catch(err){$('#guide-topics').innerHTML=empty(err.message);return;}
  }
  renderTopics();
  if(!guides.docs.total&&!guides.docs.loading)loadDocs(true);
}
function renderTopics(){
  const t=guides.topics;if(!t)return;
  $('#guide-topics').innerHTML=t.topics.map(x=>`<button class="topic${guides.open===x.id?' active':''}" type="button" data-topic="${clean(x.id)}"><strong>${clean(x.title)}</strong><span>${clean(x.blurb)}</span>${t.index?`<small>${x.documents?`${Number(x.documents).toLocaleString()} document${x.documents===1?'':'s'} on this Vault`:'Nothing on this Vault yet'}</small>`:''}</button>`).join('');
}
async function openTopic(id){
  guides.open=id;renderTopics();
  const box=$('#guide-topic');box.hidden=false;box.innerHTML=empty('Finding the best sources on this Vault…');
  box.scrollIntoView({behavior:'smooth',block:'start'});
  let g;
  try{g=await api('guides/'+encodeURIComponent(id));}catch(err){box.innerHTML=empty(err.message);return;}
  if(guides.open!==id)return;
  const link=(url,title)=>url?`<a href="${clean(url)}" target="_blank" rel="noopener noreferrer">${clean(title)}</a>`:`<span>${clean(title)}</span>`;
  const articles=g.articles.length?`<ul class="reflist">${g.articles.map(a=>`<li>${link(a.url,a.title)}<small>${clean(a.source)}</small></li>`).join('')}</ul>`:'<p class="muted">None of the reference articles for this topic are on this Vault.</p>';
  const docs=g.documents.length?`<ul class="reflist">${g.documents.map(d=>`<li>${link(d.url,d.title)}<small>${clean(d.source)}${d.pages?`, ${d.pages} pages`:''}${d.also_in&&d.also_in.length?`; also in ${clean(d.also_in.join(', '))}`:''}</small></li>`).join('')}</ul>`:'<p class="muted">No manuals or books on this Vault deal with this topic.</p>';
  const cols=g.collections.length?`<h4>Whole collections</h4><ul class="reflist">${g.collections.map(c=>`<li>${link(c.url,c.title)}<small>${Number(c.articles).toLocaleString()} articles</small></li>`).join('')}</ul>`:'';
  box.innerHTML=`<div class="guidehead"><div><h3>${clean(g.title)}</h3><p>${clean(g.blurb)}</p></div><button class="btn slim" type="button" data-close-topic>Close</button></div>
    <div class="starters">${g.questions.map(q=>`<button class="btn slim" type="button" data-ask="${clean(q)}">${clean(q)}</button>`).join('')}</div>
    <div class="guidecols"><div><h4>Reference articles</h4>${articles}${cols}</div><div><h4>Manuals and books</h4>${docs}</div></div>
    ${g.notes.map(n=>`<div class="inline-note">${clean(n)}</div>`).join('')}`;
}
async function loadDocs(reset){
  const d=guides.docs;if(d.loading){if(reset)d.pending=true;return;}
  const query=d.q,source=d.source;
  if(reset){d.offset=0;$('#doc-list').innerHTML='';}
  d.loading=true;$('#doc-more').disabled=true;
  try{
    const r=await api(`documents?q=${encodeURIComponent(query)}&source=${encodeURIComponent(source)}&offset=${d.offset}`);
    if(query!==d.q||source!==d.source){d.pending=true;return;}
    if(!r.index){$('#doc-count').textContent='';$('#doc-list').innerHTML=`<li>${empty('The document index is not built on this Vault yet. On the Forge PC run: forge index <Vault>.')}</li>`;$('#doc-more').hidden=true;return;}
    if(!guides.loadedSources){
      $('#doc-source').innerHTML='<option value="">All collections</option>'+r.sources.map(s=>`<option value="${clean(s.source)}">${clean(s.title)} (${Number(s.documents).toLocaleString()})</option>`).join('');
      guides.loadedSources=true;
    }
    d.total=r.total;d.offset+=50;
    $('#doc-count').textContent=`${Number(r.total).toLocaleString()} documents${d.q||d.source?' match':''}`;
    $('#doc-list').insertAdjacentHTML('beforeend',r.items.map(x=>`<li>${x.url?`<a href="${clean(x.url)}" target="_blank" rel="noopener noreferrer">${clean(x.title)}</a>`:`<span>${clean(x.title)}</span>`}<small>${clean(x.source)}${x.pages?`, ${x.pages} pages`:''}</small></li>`).join('')||(reset?`<li>${empty('No documents match. Try fewer words.')}</li>`:''));
    $('#doc-more').hidden=d.offset>=r.total;
  }catch(err){notice(err.message);}
  finally{d.loading=false;$('#doc-more').disabled=false;if(d.pending){d.pending=false;loadDocs(true);}}
}
let docTimer=null;
$('#doc-filter').addEventListener('input',e=>{
  const f=new FormData($('#doc-filter'));guides.docs.q=String(f.get('q')||'').trim();guides.docs.source=String(f.get('source')||'');
  clearTimeout(docTimer);docTimer=setTimeout(()=>loadDocs(true),250);
});
$('#doc-filter').addEventListener('submit',e=>{e.preventDefault();loadDocs(true);});
$('#doc-more').addEventListener('click',()=>loadDocs(false));
// ---- two-phase Ask: the quoted answer at once, then (optionally) the model's answer from the same sources
const ask={seq:0,job:null,poll:null,tick:null,started:0,model:'',phase:'',tokens:0,question:''};
const PHASES={queued:'Waiting for a free answer slot',searching:'Reading the sources',loading:'Loading the model and reading the sources',thinking:'Reasoning over the sources',writing:'Writing the answer',verifying:'Checking every sentence against its source'};
function fmtElapsed(sec){sec=Math.max(0,Math.floor(sec));return Math.floor(sec/60)+':'+String(sec%60).padStart(2,'0');}
function fmtDuration(ms){const sec=Math.round(Number(ms)/1000);return sec<60?sec+' s':Math.floor(sec/60)+' min '+(sec%60)+' s';}
function lastModelMs(model){return Number((stored('blackbox_model_ms',{})||{})[model])||0;}
function paintRunning(){
  const box=$('#ask-progress');if(!box)return;
  box.className='askprogress';
  box.innerHTML=`<span class="pulse" aria-hidden="true"></span><div class="grow"><b>Writing a fuller answer with ${clean(ask.model)}</b><small id="ask-progress-detail"></small></div><button class="btn slim" id="ask-cancel" type="button">Cancel</button>`;
  updateRunning();
}
function updateRunning(){
  const el=$('#ask-progress-detail');if(!el)return;
  const last=lastModelMs(ask.model);
  el.textContent=[PHASES[ask.phase]||'Starting',fmtElapsed((Date.now()-ask.started)/1000)].concat(ask.tokens?[ask.tokens+(ask.tokens===1?' token':' tokens')]:[]).concat(last?['last answer took '+fmtDuration(last)]:[]).join(' · ');
}
function paintEnd(kind,text){
  const box=$('#ask-progress');if(!box)return;
  box.className='askprogress '+(kind==='failed'?'failed idle':'idle');
  const head=kind==='failed'?`The ${clean(ask.model)} answer could not be used`:'Model answer cancelled';
  box.innerHTML=`<span class="pulse" aria-hidden="true"></span><div class="grow"><b>${head}</b><small>${clean(text||'The quoted answer above comes straight from the library.')}</small></div><button class="btn slim" id="ask-retry" type="button">Try the model again</button>`;
}
function stopTimers(){clearInterval(ask.tick);clearTimeout(ask.poll);ask.tick=ask.poll=null;}
async function cancelAsk(){
  stopTimers();const id=ask.job;ask.job=null;
  if(id){try{await api('ask/jobs/'+encodeURIComponent(id),'DELETE');}catch{}}
}
function finishAsk(view){
  stopTimers();ask.job=null;
  const r=view.result;
  if(r&&r.safety_warning){showAnswer(r);return;}
  if(view.state==='done'&&r&&r.mode==='model'){
    if(r.generation&&r.generation.ms){const m=stored('blackbox_model_ms',{})||{};m[r.model]=r.generation.ms;store('blackbox_model_ms',m);}
    showAnswer(r);renderModelSpeed();return;
  }
  if(view.state==='cancelled'){paintEnd('cancelled','');return;}
  const why=r?(r.notes||[]).filter(n=>!/^Extractive answer/.test(n)).join(' '):view.error;
  paintEnd('failed',(why||'The local model did not produce a usable answer.')+' The quoted answer above stands.');
}
async function startModel(seq){
  ask.phase='queued';ask.tokens=0;ask.started=Date.now();
  paintRunning();ask.tick=setInterval(updateRunning,500);
  let job;
  try{job=await api('ask/jobs','POST',{question:ask.question,model:ask.model});}
  catch(err){if(seq===ask.seq)finishAsk({state:'error',error:err.message});return;}
  if(seq!==ask.seq){api('ask/jobs/'+encodeURIComponent(job.id),'DELETE').catch(()=>{});return;}
  ask.job=job.id;
  const poll=async()=>{
    if(seq!==ask.seq)return;
    let view;
    try{view=await api('ask/jobs/'+encodeURIComponent(job.id));}catch(err){view={state:'error',error:err.message};}
    if(seq!==ask.seq)return;
    ask.phase=view.phase||ask.phase;ask.tokens=view.tokens||ask.tokens;
    if(view.model&&view.model!==ask.model){ask.model=view.model;paintRunning();}
    if(view.state==='queued'||view.state==='running'){updateRunning();ask.poll=setTimeout(poll,1000);return;}
    finishAsk(view);
  };
  poll();
}
async function runAsk(question){
  const seq=++ask.seq;await cancelAsk();
  ask.question=question;ask.model=$('#ask-model').value;
  const btn=$('#ask-btn');btn.disabled=true;btn.textContent='Searching…';
  $('#knowledge-results').innerHTML=empty('Searching the library…');
  let quick;
  try{quick=await api('ask','POST',{question,use_model:false});}
  catch(err){if(seq===ask.seq){$('#knowledge-results').innerHTML=empty(err.message);notice(err.message);}}
  finally{if(seq===ask.seq){btn.disabled=false;btn.textContent='Ask';}}
  if(!quick||seq!==ask.seq)return;
  const withModel=!!ask.model&&quick.mode!=='none';
  showAnswer(quick,{progress:withModel});
  if(withModel)startModel(seq);
}
function renderModelSpeed(){
  const model=$('#ask-model').value,last=model?lastModelMs(model):0;
  $('#model-speed').textContent=!model?'':last?`Last answer with this model took ${fmtDuration(last)}.`:'The first answer can take a few minutes on a small GPU or a CPU; the quoted answer shows first.';
}
function renderLibrary(){
  const s=state.library;if(!s)return;
  const k=s.kiwix||{},d=s.documents||{},o=s.ollama||{},v=s.vault||{};
  const books=k.books||[];
  $('#library-chip').textContent=(books.length?`${books.length} ZIM files`:'No ZIM files')+(d.present?`, ${Number(d.documents).toLocaleString()} documents`:'')+(o.chat_model?', local AI ready':'');
  $('#library-chip').className='chip '+(books.length||d.present?'':'warn');
  $('#library-summary').textContent=v.present?`${v.label||'Vault'}, ${v.files||0} files`:'No Vault connected';
  const rows=[
    ['Vault',v.present?'Connected':(v.configured?'Not found':'Not set up'),v.present?'good':'warn'],
    ['Offline library (kiwix-serve)',k.reachable?`${books.length} ZIM files`:'Not running',k.reachable?'good':'bad'],
    ['Document index',d.present?`${Number(d.documents).toLocaleString()} documents, ${Number(d.passages).toLocaleString()} passages`:'Not built',d.present?'good':'warn'],
    ['Answer model',o.chat_model||'None installed',o.chat_model?'good':'warn'],
    ['Ranking model',o.embed_model||'Keywords only',o.embed_model?'good':''],
  ].map(([n,val,c])=>`<div class="statusrow"><b>${clean(n)}</b><span class="${c}">${clean(val)}</span></div>`).join('');
  const list=books.map(b=>`<div class="statusrow"><b>${clean(b.title)}</b><span>${Number(b.articles).toLocaleString()} articles, <a href="${clean(b.url)}" target="_blank" rel="noopener noreferrer">browse</a></span></div>`).join('');
  $('#library-list').innerHTML=rows+list;
  const sel=$('#ask-model'),models=(o.models||[]).filter(m=>(m.capabilities||[]).includes('completion')&&!(m.capabilities||[]).includes('embedding'));
  const pref=stored('blackbox_answer_model',null),current=sel.value;
  sel.innerHTML='<option value="">Quoted lines only (instant)</option>'+models.map(m=>`<option value="${clean(m.name)}">Quotes, then an answer from ${clean(m.name)}${m.name===o.chat_model?' (recommended)':''}</option>`).join('');
  const want=sel.dataset.touched?current:(pref!==null?pref:(o.chat_model||''));
  sel.value=want===''||models.some(m=>m.name===want)?want:(o.chat_model||'');
  renderModelSpeed();
  renderAttention();
  renderQuickNote();
}
function renderQuickNote(){
  const s=state.library;if(!s)return;
  const books=(s.kiwix||{}).books||[],d=s.documents||{},o=s.ollama||{},model=$('#ask-model').value;
  const lib=[books.length?`${books.length} ZIM file${books.length===1?'':'s'}`:'',d.present?`${d.documents} documents`:''].filter(Boolean).join(' and ');
  $('#quick-ask-note').textContent=(lib?`Searches ${lib} on the Vault, plus your local notes. `:'Searches your local notes (no Vault library is running). ')+
    (model?`A quoted answer comes back in seconds, then ${model} writes a fuller one from the same sources.`:
      o.chat_model?'A quoted answer comes back in seconds. Written answers are off (choose a model on the Ask page).':'A quoted answer comes back in seconds, with its sources.')+' Requests go to the configured library and model services, which may be on another local-network device.';
}
async function refreshLibrary(){
  try{state.library=await api('library/status');renderLibrary();}catch(err){$('#library-chip').textContent='Library not answering';$('#library-chip').className='chip error';}
}
let armoryFilter='all',customPart=null;
function minutes(s){const m=Math.round(Number(s)/60);return m>=60?`${Math.floor(m/60)} h ${m%60} min`:`${m} min`;}
function renderArmory(){
  const a=state.armory;if(!a)return;
  const printers=a.printers||{};
  $('#armory-chip').textContent=`${a.parts.length} parts`+(a.published?'':', not built yet')+(a.tools.openscad?', custom builds on':'');
  $('#armory-chip').className='chip '+(a.published?'':'warn');
  const cats=['all',...new Set(a.parts.map(p=>p.category))];
  $('#armory-filter').innerHTML=cats.map(c=>`<button class="btn slim${c===armoryFilter?' active':''}" data-armory-cat="${clean(c)}">${clean(c==='all'?'All parts':c)}</button>`).join('');
  const shown=a.parts.filter(p=>armoryFilter==='all'||p.category===armoryFilter);
  $('#armory-grid').innerHTML=shown.map(p=>{
    const out=(p.outputs||[])[0]||{};
    const img=out.preview?`<img src="${clean(out.preview)}" alt="Preview of ${clean(p.title)}" loading="lazy">`:'<div class="noimg">Preview not built yet</div>';
    const stats=(p.outputs||[]).flatMap(o=>(o.gcode||[]).map(g=>`${clean((printers[g.printer]||{}).title||g.printer)}${o.variant?' ('+clean(o.variant)+')':''}: ${minutes(g.time_s)} · ${Number(g.weight_g).toFixed(0)} g ${clean(String(g.material).toUpperCase())}`)).join('<br>');
    const links=(p.outputs||[]).flatMap(o=>[o.stl?`<a class="btn slim" href="${clean(o.stl)}" download>STL${o.variant?' '+clean(o.variant):''}</a>`:''].concat((o.gcode||[]).filter(g=>g.url).map(g=>`<a class="btn slim" href="${clean(g.url)}" download>G-code ${clean(g.printer)}${o.variant?' '+clean(o.variant):''}</a>`))).join('');
    const custom=p.customisable&&a.tools.openscad?`<button class="btn slim" data-customise="${clean(p.id)}">Customise</button>`:'';
    return `<article class="partcard" data-part="${clean(p.id)}">${img}<h4>${clean(p.title)}</h4>${tag(p.category)}<p>${clean(p.description)}</p><div class="stats">${stats||'Not pre-sliced'}</div><small class="muted">${clean((p.print||{}).notes||'')}</small><div class="actions">${links}${custom}</div></article>`;
  }).join('')||empty('No parts.');
  renderArmoryBuild();
  const user=a.user_files||[];
  $('#user-prints-count').textContent=user.length+' file(s)';
  $('#user-prints').innerHTML=user.length?user.map(f=>record(f.name,`${(Number(f.size)/1024).toFixed(0)} KiB`,'',`<a class="btn slim" href="${clean(f.url)}" download>Download</a>`)).join(''):empty('No print files of your own in the Vault yet.');
}
async function refreshArmory(){
  try{state.armory=await api('armory');renderArmory();}catch(err){$('#armory-chip').textContent='ARMORY: ERROR';notice(err.message);}
}
let armoryPoll=null;
function renderArmoryBuild(){
  const a=state.armory;if(!a)return;
  const b=a.build||{state:'idle'},box=$('#armory-build'),btn=$('#armory-build-btn'),bar=$('#armory-build-bar'),log=$('#armory-build-log');
  const running=b.state==='running',failed=b.state==='error';
  box.hidden=!(running||failed||!a.published);
  if(box.hidden)return;
  const n=a.parts.length,slice=a.tools.orcaslicer;
  bar.hidden=!running;log.hidden=!(running||failed)||!(b.log||[]).length;
  log.textContent=(b.log||[]).join('\n');
  if(running){
    $('#armory-build-title').textContent='Building the part library…';
    const step=Math.min(Number(b.done)+1,Number(b.total)||n);
    $('#armory-build-text').textContent=(b.title?`Part ${step} of ${b.total}: ${b.title}. `:'Preparing… ')+(b.slicing?'Rendering with OpenSCAD and slicing G-code for each printer.':'Rendering STL files and previews with OpenSCAD.')+(b.elapsed_s?` ${fmtElapsed(b.elapsed_s)} so far. You can keep using BLACKBOX.`:'');
    bar.firstElementChild.style.width=Math.round(100*Number(b.done||0)/Math.max(1,Number(b.total)||n))+'%';
    btn.hidden=false;btn.disabled=true;btn.textContent='Building…';
    clearTimeout(armoryPoll);armoryPoll=setTimeout(pollArmoryBuild,2000);
    return;
  }
  btn.disabled=false;
  if(a.build_blocker){
    $('#armory-build-title').textContent=failed?'The build stopped':'Part library not built yet';
    $('#armory-build-text').textContent=(failed?b.error+' ':'')+a.build_blocker;
    btn.hidden=true;return;
  }
  btn.hidden=false;btn.textContent=failed?'Try again':'Build parts now';
  $('#armory-build-title').textContent=failed?'The build stopped':'Part library not built yet';
  $('#armory-build-text').textContent=failed?b.error:`BLACKBOX can build all ${n} parts on this computer with OpenSCAD${slice?' and pre-slice G-code for your printers with OrcaSlicer':' (OrcaSlicer is not installed, so G-code is skipped; STL files work in any slicer)'}, and save them to the Vault. It takes several minutes; you can keep using BLACKBOX meanwhile.`;
}
async function pollArmoryBuild(){
  try{
    const b=await api('armory/build');
    if(!state.armory)return;
    state.armory.build=b;
    if(b.state==='running'){renderArmoryBuild();return;}
    clearTimeout(armoryPoll);
    await refreshArmory();
    notice(b.state==='done'?'Part library built and saved to the Vault.':'Part library build stopped: '+(b.error||'unknown error'));
  }catch(err){clearTimeout(armoryPoll);armoryPoll=setTimeout(pollArmoryBuild,5000);}
}
function openCustomise(id){
  const p=(state.armory?.parts||[]).find(x=>x.id===id);if(!p)return;
  customPart=p;
  $('#custom-title').textContent='Customise: '+p.title;
  const fields=Object.entries(p.params||{}).map(([k,v])=>`<label>${clean(v.label)}${v.unit?' ('+clean(v.unit)+')':''}<input name="p_${clean(k)}" type="number" required min="${Number(v.min)}" max="${Number(v.max)}" step="${Number(v.step)||'any'}" value="${Number(v.default)}"></label>`);
  if((p.variants||[]).filter(Boolean).length)fields.push(`<label>Piece<select name="variant">${p.variants.map(v=>`<option value="${clean(v)}">${clean(v)}</option>`).join('')}</select></label>`);
  $('#custom-fields').innerHTML=fields.join('')||'<p class="muted">This part has no adjustable parameters.</p>';
  const printers=state.armory.printers||{};
  $('#custom-printer').innerHTML='<option value="">STL (any slicer)</option>'+(state.armory.tools.orcaslicer?Object.entries(printers).map(([k,v])=>`<option value="${clean(k)}">G-code for ${clean(v.title)}</option>`).join(''):'');
  $('#custom-material').value=String((p.print||{}).material||'petg').toLowerCase();
  $('#custom-note').textContent=state.armory.tools.orcaslicer?'G-code uses the vendored OrcaSlicer profiles for your printers.':'OrcaSlicer is not installed on this machine: custom parts download as STL.';
  $('#armory-custom').hidden=false;$('#armory-custom').scrollIntoView({behavior:'smooth'});
}
async function downloadPost(path,payload){
  const response=await fetch('/api/'+path,{method:'POST',headers:authenticatedHeaders({'Content-Type':'application/json'}),body:JSON.stringify(payload)});
  if(response.status===401){try{await response.text();}catch{}$('#auth-gate').hidden=false;throw Error('Access token required');}
  if(!response.ok){let msg=`HTTP ${response.status}`;try{msg=(await response.json()).error||msg;}catch{}throw Error(msg);}
  const name=(response.headers.get('Content-Disposition')||'').match(/filename="([^"]+)"/)?.[1]||'part';
  const blob=await response.blob(),url=URL.createObjectURL(blob),a=document.createElement('a');
  a.href=url;a.download=name;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
  return name;
}
function renderNotes(){
  $('#note-list').innerHTML=state.notes.length?state.notes.map(x=>record(x.title,x.body,`<small>${clean(x.created)}</small>`,button('Delete','delete-notes',x.id))).join(''):empty('No field notes yet.');
}
function renderWaypoints(){
  const points=state.waypoints;
  if(mapModule)mapModule.setWaypoints(points);
  $('#waypoint-list').innerHTML=points.length?points.map(p=>record(p.name,`${Number(p.latitude).toFixed(6)}, ${Number(p.longitude).toFixed(6)}${p.notes?'\n'+p.notes:''}`,tag(p.category),button('Delete','delete-waypoints',p.id))).join(''):empty('No waypoints recorded.');
  if(!points.length){$('#point-plot').innerHTML='<div class="muted">No coordinates to plot.</div>';$('#tile-map-section').hidden=true;return;}
  const lat=points.map(p=>Number(p.latitude)), lon=points.map(p=>Number(p.longitude));
  const minLat=Math.min(...lat),maxLat=Math.max(...lat),minLon=Math.min(...lon),maxLon=Math.max(...lon);
  // True linear geographic coordinate plot, NOT an offline map.
  const lonRange=Math.max(maxLon-minLon,.002),latRange=Math.max(maxLat-minLat,.002);
  const markers=points.map(p=>{
    const x=30+(Number(p.longitude)-minLon)/lonRange*440;
    const y=230-(Number(p.latitude)-minLat)/latRange*190;
    return `<circle cx="${x}" cy="${y}" r="6" fill="#9ce1af" stroke="#133b31" stroke-width="2"><title>${clean(p.name)}</title></circle><text x="${Math.min(x+9,430)}" y="${Math.max(y-10,18)}" fill="#e4f4de" font-size="11">${clean(p.name.slice(0,18))}</text>`;
  }).join('');
  $('#point-plot').innerHTML=`<svg viewBox="0 0 510 260" role="img" aria-label="Relative coordinate plot of stored waypoints"><rect width="510" height="260" fill="transparent"/><path d="M30 20V230H480" fill="none" stroke="#53706c"/><text x="34" y="250" fill="#96b4ab" font-size="11">West ${minLon.toFixed(3)}°</text><text x="389" y="250" fill="#96b4ab" font-size="11">East ${maxLon.toFixed(3)}°</text><text x="31" y="15" fill="#96b4ab" font-size="11">N ${maxLat.toFixed(3)}°</text>${markers}</svg>`;
  $('#tile-map-section').hidden=!(state.status?.maps?.mbtiles_raster_usable);
  if(state.status?.maps?.mbtiles_raster_usable){
    if(tileZoom===null)tileZoom=Math.min(Math.max(12,state.status.maps.min_zoom),state.status.maps.max_zoom);
    // Runs after this tab becomes visible (hidden maps have no width).
    if($('#navigation').classList.contains('active'))renderOfflineTiles();
  }
}
function project(lat,lon,z){
  const zoom=2**z;
  const safeLat=Math.max(-85.0511,Math.min(85.0511,lat));
  const rad=safeLat*Math.PI/180;
  return {x:(lon+180)/360*zoom*256,
          y:(1-Math.log(Math.tan(rad)+1/Math.cos(rad))/Math.PI)/2*zoom*256};
}
let mapModule=null,mapsCatalog=null;
async function refreshMaps(){
  try{
    mapsCatalog=await api('maps');
    const maps=(mapsCatalog.maps||[]).filter(m=>!m.error);
    $('#vector-map-section').hidden=!maps.length;
    $('#map-empty').hidden=!!maps.length;
    if(!maps.length){renderMapEmpty();return;}
    const sel=$('#map-select'),keep=sel.value;
    sel.innerHTML=maps.map(m=>`<option value="${clean(m.file)}">${clean(m.title)} · z${Number(m.minzoom)}-${Number(m.maxzoom)}</option>`).join('');
    if(maps.some(m=>m.file===keep))sel.value=keep;
    await showSelectedMap();
  }catch(err){$('#map-status').textContent='Map error: '+err.message;}
}
function renderMapEmpty(){
  const avail=mapsCatalog?.available||[],vault=state.library?.vault||{};
  const size=gb=>gb==null?'':Number(gb)<0.1?` · about ${Math.max(1,Math.round(Number(gb)*1000))} MB`:` · about ${Number(gb).toFixed(1)} GB`;
  $('#map-empty-list').innerHTML=avail.map(m=>`<li><b>${clean(m.title)}</b>${clean(size(m.approx_gb))} <code>${clean(m.id)}</code></li>`).join('')||'<li>No maps are listed in this copy of the Forge catalogue.</li>';
  const scout=avail.filter(m=>m.profile==='scout').map(m=>m.id),target=vault.path||'E:\\BLACKBOX';
  $('#map-empty-cmd').textContent=scout.length?`forge\\forge.cmd fetch "${target}" --profile scout --only ${scout.join(' ')}\n\nOn Linux:  python3 forge/forge.py fetch "${target}" --profile scout --only ${scout.join(' ')}`:'';
  $('#map-empty-cmd').hidden=!scout.length;
}
async function showSelectedMap(){
  const info=(mapsCatalog?.maps||[]).find(m=>m.file===$('#map-select').value);if(!info)return;
  $('#map-status').textContent='Loading…';
  mapModule=mapModule||await import('/map.js');
  const m=await mapModule.show($('#vector-map'),info,mapsCatalog,state.waypoints);
  mapModule.onPick((lat,lon)=>{const f=$('#waypoint-form');f.latitude.value=lat.toFixed(6);f.longitude.value=lon.toFixed(6);f.name.focus();notice(`Picked ${lat.toFixed(5)}, ${lon.toFixed(5)}: name it and save`);});
  m.once('idle',()=>{$('#map-status').textContent=`${(info.size/1048576).toFixed(1)} MB · ${info.name||'vector map'}`;});
}
async function renderOfflineTiles(){
  const box=$('#tile-map'),points=state.waypoints,info=state.status?.maps;
  if(!box || !points.length || !info?.mbtiles_raster_usable)return;
  const generation=++tileRequestGeneration;
  tileObjectURLs.forEach(url=>URL.revokeObjectURL(url));tileObjectURLs=[];
  box.innerHTML='';
  tileZoom=Math.max(info.min_zoom,Math.min(info.max_zoom,tileZoom ?? info.max_zoom));
  $('#map-zoom-label').textContent='Z'+tileZoom;
  const center=project(Number(points[0].latitude),Number(points[0].longitude),tileZoom);
  const width=box.clientWidth || 500, height=box.clientHeight || 310, max=2**tileZoom;
  const x0=Math.floor((center.x-width/2)/256),x1=Math.floor((center.x+width/2)/256);
  const y0=Math.floor((center.y-height/2)/256),y1=Math.floor((center.y+height/2)/256);
  const tasks=[];
  for(let xt=x0;xt<=x1;xt++)for(let yt=y0;yt<=y1;yt++){
    if(yt<0||yt>=max)continue;
    const x=((xt%max)+max)%max;
    const left=xt*256-center.x+width/2,top=yt*256-center.y+height/2;
    tasks.push((async()=>{
      try{
        const res=await fetch(`/api/tiles/${tileZoom}/${x}/${yt}.png`,{headers:authenticatedHeaders()});
        if(!res.ok || tileRequestGeneration!==generation)return;
        const blob=await res.blob();
        if(tileRequestGeneration!==generation)return;
        const uri=URL.createObjectURL(blob);tileObjectURLs.push(uri);
        const img=document.createElement('img');img.src=uri;img.alt='Offline map tile';
        img.style.left=left+'px';img.style.top=top+'px';box.appendChild(img);
      }catch{}
    })());
  }
  await Promise.all(tasks);
  if(tileRequestGeneration!==generation)return;
  points.forEach(p=>{
    const q=project(Number(p.latitude),Number(p.longitude),tileZoom);
    const pin=document.createElement('span');pin.className='map-pin';pin.textContent=p.name;
    pin.style.left=(q.x-center.x+width/2)+'px';pin.style.top=(q.y-center.y+height/2)+'px';
    box.appendChild(pin);
  });
}
function renderTelemetry(){
  const rows=state.telemetry;
  $('#telemetry-list').innerHTML=rows.length?rows.map(n=>record(n.node_id,Object.entries(n.values).map(([k,v])=>`${k}: ${v}`).join('\n'),`<small>Received: ${clean(n.captured)}</small>`)).join(''):empty('No sensor devices have reported data. Firmware must be deployed and configured separately.');
}
function renderEvents(){
  $('#event-list').innerHTML=state.events.length?state.events.map(e=>record(e.source,e.detail,`<small>${clean(e.created)}</small>`)).join(''):empty('No system events recorded.');
}
const freshness={last:null,seq:0,controller:null,state:'checking'};
const FRESHNESS_TTL_MS=60000,REFRESH_INTERVAL_MS=30000,REFRESH_TIMEOUT_MS=12000;
function paintFreshness(status){
  freshness.state=status;
  const el=$('#freshness');el.dataset.state=status;
  const when=freshness.last?new Date(freshness.last).toLocaleString():'never';
  el.textContent=(status==='fresh'?'Current':status==='checking'?'Checking':status==='stale'?'Stale':'Unavailable')+' · last updated: '+when;
}
function clearSnapshot(status){
  state.status=null;state.library=null;
  for(const key of ['supplies','messages','knowledge','notes','waypoints','telemetry','events','checklist'])state[key]=[];
  if(mapModule)mapModule.setWaypoints([]);
  tileRequestGeneration++;
  tileObjectURLs.forEach(url=>URL.revokeObjectURL(url));tileObjectURLs=[];
  $('#tile-map').innerHTML='';$('#tile-map-section').hidden=true;
  for(const id of ['supply-list','message-list','knowledge-list','note-list','waypoint-list','telemetry-list','event-list','readiness-list','recent-notes','recent-waypoints','components','library-list'])
    $('#'+id).innerHTML=empty('Unavailable: refresh to retrieve current data.');
  $('#point-plot').innerHTML=empty('Waypoints unavailable.');
  for(const id of ['m-service','m-radio','m-supplies','m-low','m-queued','m-review'])$('#'+id).textContent='—';
  $('#m-radio-caption').textContent='Status unavailable';
  $('#radio-mini').textContent='Radio unknown';$('#radio-state').textContent='Radio unknown';
  $('#radio-state').className='chip error';$('#api-state').textContent='Data unavailable';$('#api-state').className='chip error';
  $('#library-chip').textContent='Library status unavailable';$('#library-chip').className='chip error';
  $('#system-status').textContent='Status unavailable';
  $('#readiness').dataset.level='checking';$('#readiness-word').textContent='Unknown';
  $('#attention-count').textContent='Current records and service status are unavailable.';
  $('#attention-list').innerHTML='';
  paintFreshness(status);
}
async function refresh(){
  const seq=++freshness.seq;
  if(freshness.controller)freshness.controller.abort();
  const controller=new AbortController();freshness.controller=controller;
  const timer=setTimeout(()=>controller.abort(),REFRESH_TIMEOUT_MS);
  paintFreshness('checking');
  try{
    const keys=['supplies','messages','knowledge','notes','waypoints','telemetry','events','checklist'];
    const results=await Promise.all(['status',...keys,'library/status'].map(k=>api(k,'GET',null,controller.signal)));
    if(seq!==freshness.seq)return false;
    state.status=results[0];keys.forEach((k,i)=>state[k]=results[i+1]);state.library=results[results.length-1];
    renderStatus();renderSupplies();renderMessages();renderKnowledge();renderNotes();renderWaypoints();renderTelemetry();renderEvents();renderChecklist();
    renderLibrary();renderAttention();renderRecent();
    freshness.last=Date.now();paintFreshness('fresh');return true;
  }catch(err){
    controller.abort();
    if(seq!==freshness.seq)return false;
    clearSnapshot('error');notice('Refresh failed; displayed records were cleared. '+err.message);return false;
  }finally{clearTimeout(timer);if(seq===freshness.seq)freshness.controller=null;}
}
setInterval(()=>{if(freshness.last&&Date.now()-freshness.last>FRESHNESS_TTL_MS&&freshness.state!=='stale'){
  ++freshness.seq;if(freshness.controller)freshness.controller.abort();freshness.controller=null;clearSnapshot('stale');
}},5000);
setInterval(()=>{if($('#auth-gate').hidden)refresh();},REFRESH_INTERVAL_MS);
async function action(path,method='POST',payload=null){
  const res=await api(path,method,payload);await refresh();return res;
}
function submit(formId,path,format,success){
  $(formId).addEventListener('submit',async e=>{
    e.preventDefault();
    const data=Object.fromEntries(new FormData(e.target));
    try{await action(path,'POST',format?format(data):data);e.target.reset();notice(success);}catch(error){notice(error.message);}
  });
}
submit('#supply-form','supplies',x=>({...x,quantity:Number(x.quantity),minimum:Number(x.minimum||0)}),'Inventory saved locally.');
submit('#note-form','notes',null,'Field note saved locally.');
submit('#waypoint-form','waypoints',x=>({...x,latitude:Number(x.latitude),longitude:Number(x.longitude)}),'Waypoint stored locally.');
submit('#message-form','messages',x=>({recipient:$('#direct-node').value.trim() || x.recipient,body:x.body}),'Saved in the outbox on this machine. Nothing was sent.');
$('#power-form').addEventListener('submit',async e=>{
  e.preventDefault();const v=Object.fromEntries(new FormData(e.target));
  try{
    const data=await api('power/estimate','POST',{
      capacity_wh:Number(v.capacity_wh),efficiency_percent:Number(v.efficiency_percent),
      reserve_percent:Number(v.reserve_percent),loads_w:{computer:Number(v.computer_w),radios:Number(v.radio_w),sensors:Number(v.sensor_w),other:Number(v.other_w)}
    });
    $('#power-results').innerHTML=`<div class="metric-grid pair2"><div class="metric"><span>Runtime, in theory</span><strong>${data.estimated_hours===null?'No load':clean(data.estimated_hours)+' h'}</strong></div><div class="metric"><span>Usable energy</span><strong>${clean(data.usable_wh)} Wh</strong></div><div class="metric"><span>Continuous load</span><strong>${clean(data.total_load_w)} W</strong></div><div class="metric"><span>Needed per day</span><strong>${clean((data.total_load_w*24).toFixed(1))} Wh</strong></div></div><div class="inline-note">${clean(data.warning)}</div>`;
  }catch(err){notice(err.message);}
});
$('#readiness-list').addEventListener('change',async e=>{
  if(!e.target.matches('[data-check]'))return;
  try{await api('checklist/'+Number(e.target.dataset.check),'PATCH',{checked:e.target.checked});await refresh();notice('Readiness check recorded locally.');}
  catch(err){notice(err.message);await refresh();}
});
$('#message-form textarea[name="body"]').addEventListener('input',e=>{
  const length=new TextEncoder().encode(e.target.value).length;
  $('#message-bytes').textContent=length+' / 180 bytes';
  $('#message-bytes').className=length>180?'bad':'muted';
});
$('#ask-model').addEventListener('change',e=>{e.target.dataset.touched='1';store('blackbox_answer_model',e.target.value);renderModelSpeed();renderQuickNote();});
$('#knowledge-form').addEventListener('submit',e=>{
  e.preventDefault();const q=String(new FormData(e.target).get('question')||'').trim();
  if(q)runAsk(q);
});
$('#quick-ask').addEventListener('submit',e=>{
  e.preventDefault();const field=e.target.question,q=field.value.trim();if(!q)return;
  goTab('knowledge');$('#knowledge-form input[name="question"]').value=q;field.value='';runAsk(q);
});
$('#armory-build-btn').addEventListener('click',async()=>{
  const btn=$('#armory-build-btn');btn.disabled=true;
  try{const b=await api('armory/build','POST',{});if(state.armory){state.armory.build=b;renderArmoryBuild();}}
  catch(err){notice(err.message);btn.disabled=false;refreshArmory();}
});
function openReader(doc){
  const body=String(doc.body||'').replace(/^\s*#{1,2}\s+([^\n]*)\n/,(m,t)=>t.trim().toLowerCase()===String(doc.title).trim().toLowerCase()?'':m);
  $('#reader-title').textContent=doc.title;$('#reader-body').innerHTML=md(body,{headings:true});
  $('#reader-meta').textContent='Local note · '+doc.slug;$('#reader').hidden=false;$('#reader-close').focus();
}
function closeReader(){$('#reader').hidden=true;}
$('#reader-close').addEventListener('click',closeReader);
$('#reader').addEventListener('click',e=>{if(e.target.id==='reader')closeReader();});
document.addEventListener('keydown',e=>{if(e.key!=='Escape')return;if(!$('#reader').hidden)closeReader();else if(document.body.classList.contains('more-open'))setMore(false);});
$('main').addEventListener('click',()=>{if(document.body.classList.contains('more-open'))setMore(false);});
$('#auth-form').addEventListener('submit',async e=>{
  e.preventDefault();token=$('#token-field').value.trim();
  try{await api('status');try { sessionStorage.setItem('blackbox_access_token',token); } catch {}$('#auth-gate').hidden=true;await refresh();notice('Access token accepted.');}
  catch(err){notice(err.message);}
});
function goTab(name){const b=$$('.navitem[data-tab]').find(x=>x.dataset.tab===name)||$$('[data-tab]').find(x=>x.dataset.tab===name);if(b){b.click();window.scrollTo({top:0});}}
function setMore(open){document.body.classList.toggle('more-open',open);$('#more-btn').setAttribute('aria-expanded',String(open));$('#more-btn').classList.toggle('active',open);}
$('#more-btn').addEventListener('click',()=>setMore(!document.body.classList.contains('more-open')));
$$('[data-tab]').forEach(btn=>btn.addEventListener('click',()=>{
  const tab=btn.dataset.tab;
  $$('[data-tab]').forEach(x=>x.classList.toggle('active',x.dataset.tab===tab));
  setMore(false);
  $$('.page').forEach(x=>x.classList.toggle('active',x.id===tab));
  const named=$$('.navitem[data-tab]').find(x=>x.dataset.tab===tab)||btn;
  $('#page-title').textContent=[...named.childNodes].filter(n=>!(n.classList&&n.classList.contains('glyph'))).map(n=>n.textContent).join('').trim();
  if(tab==='system' || tab==='sensors')refresh();
  if(tab==='navigation'){renderOfflineTiles();refreshMaps();}
  if(tab==='knowledge')refreshLibrary();
  if(tab==='armory')refreshArmory();
  if(tab==='guides')loadGuides();
}));
document.addEventListener('click',async e=>{
  const cite=e.target.closest('[data-cite]');
  if(cite){
    e.preventDefault();
    $$('.sources li.hit').forEach(x=>x.classList.remove('hit'));
    const target=$('#src-'+Number(cite.dataset.cite));
    if(target){const fold=target.closest('details');if(fold)fold.open=true;target.classList.add('hit');target.scrollIntoView({behavior:'smooth',block:'center'});}
    return;
  }
  if(e.target.closest('#ask-cancel')){ask.seq++;await cancelAsk();paintEnd('cancelled','');return;}
  if(e.target.closest('#ask-retry')){const seq=++ask.seq;await cancelAsk();ask.model=$('#ask-model').value||ask.model;startModel(seq);return;}
  const go=e.target.closest('[data-goto]');
  if(go){goTab(go.dataset.goto);return;}
  const topicBtn=e.target.closest('[data-topic]');
  if(topicBtn){openTopic(topicBtn.dataset.topic);return;}
  if(e.target.closest('[data-close-topic]')){guides.open=null;$('#guide-topic').hidden=true;renderTopics();return;}
  const starter=e.target.closest('[data-ask]');
  if(starter){goTab('knowledge');$('#knowledge-form input[name="question"]').value=starter.dataset.ask;runAsk(starter.dataset.ask);return;}
  const cat=e.target.closest('[data-armory-cat]');
  if(cat){armoryFilter=cat.dataset.armoryCat;renderArmory();return;}
  const cust=e.target.closest('[data-customise]');
  if(cust){openCustomise(cust.dataset.customise);return;}
  const btn=e.target.closest('[data-action], [data-doc]');if(!btn)return;
  if(btn.dataset.doc){
    try{openReader(await api('knowledge/'+encodeURIComponent(btn.dataset.doc)));}catch(err){notice(err.message);}
    return;
  }
  const act=btn.dataset.action, id=Number(btn.dataset.id);
  try{
    if(act.startsWith('delete-')){
      if(!confirm('Permanently delete this local record?'))return;
      await action(act.slice(7)+'/'+id,'DELETE');notice('Record removed.');
    }else if(act==='save-quantity'){
      const field=$(`[data-quantity="${id}"]`),num=Number(field?.value);
      if(!field || !Number.isFinite(num) || num<0)throw Error('Enter a valid non-negative quantity');
      await action('supplies/'+id,'PATCH',{quantity:num});notice('Quantity updated.');
    }else if(act==='release-message'){
      const record=state.messages.find(m=>m.id===id);
      const uncertain=record && ['failed-transmission-uncertain','requires-manual-review','release-expired'].includes(record.status);
      const warning=uncertain?'Previous transmission outcome is UNKNOWN; resending could create a duplicate. Release again anyway?':'Release this message to the connected radio? Transmission cannot be recalled.';
      if(!confirm(warning))return;
      const result=await action('messages/'+id+'/release','POST',{});
      notice(result.queued_for_radio?'Released for radio bridge submission (delivery not confirmed).':'No eligible message to release.');
    }
  }catch(err){notice(err.message);}
});
$('#custom-close').addEventListener('click',()=>{$('#armory-custom').hidden=true;});
$('#custom-form').addEventListener('submit',async e=>{
  e.preventDefault();if(!customPart)return;
  const f=Object.fromEntries(new FormData(e.target));
  const params=Object.fromEntries(Object.entries(f).filter(([k])=>k.startsWith('p_')).map(([k,v])=>[k.slice(2),Number(v)]));
  const btn=$('#custom-btn');btn.disabled=true;btn.textContent=f.printer?'Building and slicing…':'Building…';
  try{const name=await downloadPost('armory/render',{part:customPart.id,params,variant:f.variant||'',printer:f.printer||'',material:f.material});notice('Built '+name);}
  catch(err){notice(err.message);}
  finally{btn.disabled=false;btn.textContent='Build and download';}
});
$('#refresh-btn').addEventListener('click',refresh);
$('#map-select').addEventListener('change',()=>showSelectedMap().catch(err=>notice(err.message)));
$('#map-zoom-in').addEventListener('click',()=>{tileZoom=(tileZoom??12)+1;renderOfflineTiles();});
$('#map-zoom-out').addEventListener('click',()=>{tileZoom=(tileZoom??12)-1;renderOfflineTiles();});
$('#backup-btn').addEventListener('click',()=>fetchFile('backup','blackbox-backup.sqlite3').catch(e=>notice(e.message)));
$('#report-btn').addEventListener('click',()=>fetchFile('field-report','blackbox-field-report.html').catch(e=>notice(e.message)));
$('#lock-btn').addEventListener('click',()=>{token='';try{sessionStorage.removeItem('blackbox_access_token');}catch{}$('#token-field').value='';$('#auth-gate').hidden=false;});
$('#ha-refresh').addEventListener('click',async()=>{
  try{
    const r=await api('homeassistant');
    $('#ha-status').innerHTML=!r.configured?empty(r.message):r.entities.length?r.entities.map(e=>record(e.name,e.entity_id,tag(e.state))).join(''):empty('Connected but no permitted entities returned.');
  }catch(error){$('#ha-status').innerHTML=empty(error.message);}
});
$('#geojson-link').addEventListener('click',e=>{e.preventDefault();fetchFile('waypoints.geojson','blackbox-waypoints.geojson').catch(err=>notice(err.message));});
$('#gpx-link').addEventListener('click',e=>{e.preventDefault();fetchFile('waypoints.gpx','blackbox-waypoints.gpx').catch(err=>notice(err.message));});
refresh();
