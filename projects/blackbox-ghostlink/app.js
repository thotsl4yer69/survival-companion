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
async function api(path, method='GET', payload=null) {
  const options = {method, headers:authenticatedHeaders(payload===null ? {} : {'Content-Type':'application/json'})};
  if(payload!==null) options.body = JSON.stringify(payload);
  let response;
  try { response = await fetch('/api/' + path, options); }
  catch (error) { $('#api-state').textContent='DISCONNECTED'; throw Error('Local service unreachable: ' + error.message); }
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
  $('#m-service').textContent='ONLINE';
  $('#m-radio').textContent=s.radio.state.replace(/-/g,' ').toUpperCase();
  $('#m-radio-caption').textContent=s.radio.enabled ? 'Physical link and delivery unverified' : 'Optional serial bridge disabled';
  $('#m-supplies').textContent=s.inventory.items;
  $('#m-low').textContent=s.inventory.below_minimum+' below minimum';
  $('#m-queued').textContent=s.pending_radio_messages;
  $('#m-review').textContent=s.messages_needing_manual_review+' need manual review';
  $('#radio-mini').textContent='RADIO: '+s.radio.state.toUpperCase();
  $('#radio-state').textContent='RADIO: '+s.radio.state.toUpperCase();
  $('#radio-state').className='chip '+(s.radio.state==='serial-connected-not-range-tested'?'warn':'error');
  $('#api-state').textContent='LOCAL ONLINE';
  $('#version-label').textContent='v'+s.version;
  $('#footerclock').textContent='Uptime: '+Math.floor(s.uptime_seconds/60)+' min';
  $('#components').innerHTML=[
    ['Inventory database',s.database==='online'?'LOCAL ONLINE':'ERROR',s.database==='online'?'good':'bad'],
    ['Knowledge search',s.assistant.search_available?'AVAILABLE':'UNAVAILABLE',s.assistant.search_available?'good':'bad'],
    ['LoRa / Meshtastic',s.radio.state.replace(/-/g,' '),s.radio.state==='serial-connected-not-range-tested'?'warn':'bad'],
    ['Home Assistant',s.home_assistant.configured?'CONFIGURED; NOT TESTED':'NOT CONFIGURED',s.home_assistant.configured?'warn':''],
    ['Offline library',s.library&&s.library.zims?s.library.zims+' ZIM · '+s.library.documents+' DOCS':'NO ZIM SERVED',s.library&&s.library.zims?'good':'warn'],
    ['Offline local AI',s.library&&s.library.chat_model?s.library.chat_model.toUpperCase():(s.assistant.local_model_configured?'MODEL CONFIGURED; NOT TESTED':'SEARCH ONLY'),s.library&&s.library.chat_model?'good':''],
    ['Geographical basemap',s.maps.mbtiles_configured?'LOCAL FILE CONFIGURED':'NOT LOADED',''],
    ['GPS receiver',s.maps.gps_receiver_connected?'CONNECTED':'NOT CONNECTED',''],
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
    if(Number(x.quantity)<Number(x.minimum))items.push(['warn',`${x.name} is below its minimum`,`${x.quantity} ${x.unit} on hand, minimum ${x.minimum}`,'supplies','Stockpile']);
    const d=x.expiry?daysUntil(x.expiry):null;
    if(d!==null&&d<0)items.push(['bad',`${x.name} has expired`,`Expiry ${x.expiry}, ${plural(-d,'day')} ago`,'supplies','Stockpile']);
    else if(d!==null&&d<=30)items.push(['warn',`${x.name} expires ${d===0?'today':'in '+plural(d,'day')}`,`Expiry ${x.expiry}`,'supplies','Stockpile']);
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
  $('#attention-count').textContent=items.length?plural(items.length,'item'):(s?'All clear':'Checking…');
  $('#attention-list').innerHTML=items.length?items.map(([c,title,detail,tab,label])=>
    `<li class="att ${c}"><div><b>${clean(title)}</b><small>${clean(detail)}</small></div><button class="btn slim" type="button" data-goto="${clean(tab)}">${clean(label)}</button></li>`).join(''):
    `<li class="att good"><div><b>All clear</b><small>Nothing below minimum or expiring in the next 30 days, no messages waiting for review${lib?', library services running':''}.</small></div></li>`;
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
    return record(x.name,`${x.quantity} ${x.unit} · minimum ${x.minimum}\n${ex}${x.notes?'\n'+x.notes:''}`,
      low?tag('BELOW MINIMUM','low'):tag('Stored'),
      control+button('Save quantity','save-quantity',x.id)+button('Delete','delete-supplies',x.id));
  }).join(''):empty('No inventory recorded. Add verified actual supplies.');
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
function sourceItem(s){
  const where=[s.source,s.heading&&s.heading!==s.title?s.heading:'',s.page?'page '+s.page:''].filter(Boolean).join(' · ');
  const open=s.url?`<a class="btn slim" href="${clean(s.url)}" target="_blank" rel="noopener noreferrer">Open source</a>`:(s.ref&&s.ref.kind==='local'?`<button class="btn slim" type="button" data-doc="${clean(s.ref.slug)}">Read note</button>`:'');
  const text=String(s.text||''),cut=text.length>900;
  return `<li id="src-${Number(s.n)}" data-kind="${clean(s.kind)}"><span class="num">${Number(s.n)}</span><strong>${clean(s.title)}</strong><small>${clean(where)}</small><div class="md">${md(cut?text.slice(0,900).replace(/\s+\S*$/,'')+' …':text)}</div><div class="actions">${open}</div></li>`;
}
function showAnswer(data,opts={}){
  const heads={model:'ANSWER · LOCAL MODEL'+(data.model?' ('+data.model+')':'')+(data.fully_cited?' · EVERY SENTENCE CITED':' · PARTLY CITED: CHECK MARKED LINES'),extractive:'QUOTED FROM THE LIBRARY · BEST MATCHING PASSAGES',none:'NOT IN THE LIBRARY'};
  const sentences=(data.sentences||[]).map(s=>{
    const flags=(s.flags||[]).filter(f=>f!=='verbatim');
    const marks=flags.map(f=>`<span class="flagtag">${clean(flagText(f))}</span>`).join('');
    return `<span class="sent${flags.length?' flagged':''}">${sentenceHtml(s.text)}</span>${citeLinks(s.refs)}${marks}`;
  });
  const body=data.mode==='extractive'?sentences.map(x=>`<p>${x}</p>`).join(''):`<p>${sentences.join(' ')||clean(data.answer)}</p>`;
  const r=data.retrieval||{},g=data.generation||{};
  const meta=[`${(data.sources||[]).length} source(s)`,`search ${r.ms??'—'} ms`].concat(g.ms?[`model ${fmtDuration(g.ms)}`]:[]).concat(r.embedding?['ranked with '+r.embedding]:[]);
  const notes=(data.notes||[]).filter(n=>!/^Extractive answer/.test(n)).map(n=>`<div class="note">${clean(n)}</div>`).join('');
  const cited=new Set((data.sentences||[]).flatMap(s=>s.refs||[]).map(Number));
  const all=data.sources||[],top=all.filter(s=>cited.has(Number(s.n)));
  const primary=top.length?top:all,extra=top.length?all.filter(s=>!cited.has(Number(s.n))):[];
  let html=`<div class="answer"><h4>${clean(heads[data.mode]||'ANSWER')}</h4>${body}${notes}<div class="meta">${clean(meta.join(' · '))}</div></div>`;
  if(opts.progress)html+='<div id="ask-progress" class="askprogress" role="status" aria-live="polite"></div>';
  if(primary.length)html+=`<ol class="sources">${primary.map(sourceItem).join('')}</ol>`;
  if(extra.length)html+=`<details class="moresrc"><summary>${extra.length} more passage${extra.length===1?'':'s'} searched, not cited</summary><ol class="sources">${extra.map(sourceItem).join('')}</ol></details>`;
  $('#knowledge-results').innerHTML=html+`<p class="muted micro">${clean(data.warning||'')}</p>`;
}
// ---- two-phase Ask: the quoted answer at once, then (optionally) the model's answer from the same sources
const ask={seq:0,job:null,poll:null,tick:null,started:0,model:'',phase:'',tokens:0,question:''};
const PHASES={queued:'Waiting for a free answer slot',searching:'Reading the sources',loading:'Loading the model and reading the sources',thinking:'Reasoning over the sources',writing:'Writing the answer'};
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
    ask.phase=view.phase||ask.phase;ask.tokens=view.tokens||0;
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
  $('#library-chip').textContent='LIBRARY: '+(books.length?books.length+' ZIM':'NO ZIM')+(d.present?' · '+d.documents+' DOCS':'')+(o.chat_model?' · AI':'');
  $('#library-chip').className='chip '+(books.length||d.present?'':'warn');
  $('#library-summary').textContent=v.present?(v.label||'Vault')+' · '+(v.files||0)+' files':'No Vault configured';
  const rows=[
    ['Vault',v.present?'MOUNTED':(v.configured?'NOT FOUND':'NOT CONFIGURED'),v.present?'good':'warn'],
    ['Offline library (kiwix-serve)',k.reachable?books.length+' ZIM file(s)':'NOT RUNNING',k.reachable?'good':'bad'],
    ['Document index',d.present?`${d.documents} documents · ${d.passages} passages`:'NOT BUILT',d.present?'good':'warn'],
    ['Answer model',o.chat_model||'NONE INSTALLED',o.chat_model?'good':'warn'],
    ['Ranking model',o.embed_model||'KEYWORDS ONLY',o.embed_model?'good':''],
  ].map(([n,val,c])=>`<div class="statusrow"><b>${clean(n)}</b><span class="${c}">${clean(val)}</span></div>`).join('');
  const list=books.map(b=>`<div class="statusrow"><b>${clean(b.title)}</b><span>${Number(b.articles).toLocaleString()} articles · <a href="${clean(b.url)}" target="_blank" rel="noopener noreferrer">browse</a></span></div>`).join('');
  $('#library-list').innerHTML=rows+list;
  const sel=$('#ask-model'),models=(o.models||[]).filter(m=>(m.capabilities||[]).includes('completion')&&!(m.capabilities||[]).includes('embedding'));
  const pref=stored('blackbox_answer_model',null),current=sel.value;
  sel.innerHTML='<option value="">Quoted passages only (instant)</option>'+models.map(m=>`<option value="${clean(m.name)}">Quotes, then ${clean(m.name)}${m.parameters?' · '+clean(m.parameters):''}${m.name===o.chat_model?' (recommended)':''}</option>`).join('');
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
      o.chat_model?'A quoted answer comes back in seconds. Writing answers with the local model is off (choose a model on the Knowledge page).':'A quoted answer comes back in seconds, with its sources.')+' Nothing leaves this machine.';
}
async function refreshLibrary(){
  try{state.library=await api('library/status');renderLibrary();}catch(err){$('#library-chip').textContent='LIBRARY: ERROR';}
}
let armoryFilter='all',customPart=null;
function minutes(s){const m=Math.round(Number(s)/60);return m>=60?`${Math.floor(m/60)} h ${m%60} min`:`${m} min`;}
function renderArmory(){
  const a=state.armory;if(!a)return;
  const printers=a.printers||{};
  $('#armory-chip').textContent=`ARMORY: ${a.parts.length} PARTS`+(a.published?'':' · NOT PUBLISHED')+(a.tools.openscad?' · CUSTOM ON':'');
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
    if(mapModule)mapModule.setWaypoints(state.waypoints);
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
async function refresh(){
  try{
    state.status=await api('status'); renderStatus();
    const keys=['supplies','messages','knowledge','notes','waypoints','telemetry','events','checklist'];
    const results=await Promise.all(keys.map(k=>api(k)));
    keys.forEach((k,i)=>state[k]=results[i]);
    renderSupplies();renderMessages();renderKnowledge();renderNotes();renderWaypoints();renderTelemetry();renderEvents();renderChecklist();
    renderAttention();renderRecent();
    refreshLibrary();
  }catch(err){notice(err.message);}
}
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
submit('#message-form','messages',x=>({recipient:$('#direct-node').value.trim() || x.recipient,body:x.body}),'Message stored LOCAL ONLY. No transmission occurred.');
$('#power-form').addEventListener('submit',async e=>{
  e.preventDefault();const v=Object.fromEntries(new FormData(e.target));
  try{
    const data=await api('power/estimate','POST',{
      capacity_wh:Number(v.capacity_wh),efficiency_percent:Number(v.efficiency_percent),
      reserve_percent:Number(v.reserve_percent),loads_w:{computer:Number(v.computer_w),radios:Number(v.radio_w),sensors:Number(v.sensor_w),other:Number(v.other_w)}
    });
    $('#power-results').innerHTML=`<div class="metric-grid pair2"><div class="metric"><span>THEORETICAL RUNTIME</span><strong>${data.estimated_hours===null?'No load':clean(data.estimated_hours)+' h'}</strong></div><div class="metric"><span>USABLE ENERGY</span><strong>${clean(data.usable_wh)} Wh</strong></div><div class="metric"><span>CONTINUOUS LOAD</span><strong>${clean(data.total_load_w)} W</strong></div><div class="metric"><span>REQUIRED PER DAY</span><strong>${clean((data.total_load_w*24).toFixed(1))} Wh</strong></div></div><div class="inline-note">${clean(data.warning)}</div>`;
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
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!$('#reader').hidden)closeReader();});
$('#auth-form').addEventListener('submit',async e=>{
  e.preventDefault();token=$('#token-field').value.trim();
  try{await api('status');try { sessionStorage.setItem('blackbox_access_token',token); } catch {}$('#auth-gate').hidden=true;await refresh();notice('Access token accepted.');}
  catch(err){notice(err.message);}
});
function goTab(name){const b=$$('[data-tab]').find(x=>x.dataset.tab===name);if(b){b.click();window.scrollTo({top:0});}}
$$('[data-tab]').forEach(btn=>btn.addEventListener('click',()=>{
  $$('[data-tab]').forEach(x=>x.classList.toggle('active',x===btn));
  btn.scrollIntoView({block:'nearest',inline:'center'});
  $$('.page').forEach(x=>x.classList.toggle('active',x.id===btn.dataset.tab));
  $('#page-title').textContent=[...btn.childNodes].filter(n=>!(n.classList&&n.classList.contains('glyph'))).map(n=>n.textContent).join('').trim();
  if(btn.dataset.tab==='system' || btn.dataset.tab==='sensors')refresh();
  if(btn.dataset.tab==='navigation'){renderOfflineTiles();refreshMaps();}
  if(btn.dataset.tab==='knowledge')refreshLibrary();
  if(btn.dataset.tab==='armory')refreshArmory();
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
