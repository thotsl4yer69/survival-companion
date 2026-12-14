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
  if(s&&!state.supplies.length)items.push(['warn','Nothing in the stockpile yet','Add water, food, medicine and batteries with a minimum and an expiry date, and this page warns you before they run low or go off','supplies','Stockpile']);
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
  const clash=s.contradicts?`<div class="clash" role="note">Contains advice that contradicts Australian first aid (${clean(s.contradicts.title)}). Follow the card above.</div>`:'';
  return `<li id="src-${Number(s.n)}" data-kind="${clean(s.kind)}"${s.contradicts?' class="contradicts"':''}><span class="num">${Number(s.n)}</span><strong>${clean(s.title)}</strong><small>${clean(where)}</small>${clash}${passage}<div class="actions">${open}</div></li>`;
}
// ---- First aid cards: fixed Australian steps shown above any search or model text, kept on this device
const fa={cards:stored('blackbox_fa_cards',null)};
function faCardHtml(c,{full=true}={}){
  const list=(xs,tag)=>xs&&xs.length?`<${tag}>${xs.map(x=>`<li>${clean(x)}</li>`).join('')}</${tag}>`:'';
  return `<article class="facard${c.urgent?' urgent':''}" data-fa-id="${clean(c.id)}"><header><h4>${clean(c.title)}</h4>${c.urgent?'<a class="callnow" href="tel:000">Call 000</a>':''}<button class="btn slim" type="button" data-fa-print="${clean(c.id)}">Print</button></header>
    ${c.recognise&&c.recognise.length?`<div class="farec"><b>Recognise</b>${list(c.recognise,'ul')}</div>`:''}
    <b>Do this</b>${list(c.steps,'ol')}
    ${c.dont&&c.dont.length?`<div class="fadont"><b>Do not</b>${list(c.dont,'ul')}</div>`:''}
    ${full?`<small class="fabasis">${clean(c.basis)}${c.verify&&c.verify.length?' · Unchecked: '+clean(c.verify.join(' ')):''}</small>`:''}</article>`;
}
function faCardsHtml(cards){
  if(!cards||!cards.length)return '';
  return `<div class="faset"><p class="faintro">Australian first aid card${cards.length>1?'s':''}. Follow ${cards.length>1?'these':'this'} first; the library passages below are background only.</p>${cards.map(c=>faCardHtml(c)).join('')}</div>`;
}
function renderFaChips(){
  const box=$('#fa-cards');if(!box||!fa.cards)return;
  box.innerHTML=fa.cards.cards.map(c=>`<button class="btn slim${c.urgent?' urgent':''}" type="button" data-fa="${clean(c.id)}">${clean(c.title)}</button>`).join('');
}
async function loadFaCards(){
  renderFaChips();
  try{fa.cards=await api('protocols');store('blackbox_fa_cards',fa.cards);renderFaChips();}catch{}
}
function showFaCard(id){
  const c=fa.cards&&fa.cards.cards.find(x=>x.id===id);if(!c)return;
  $('#knowledge-results').innerHTML=faCardsHtml([c])+`<p class="muted micro">${clean(fa.cards.notice)}</p>`;
  $('#knowledge-results').scrollIntoView({behavior:'smooth',block:'start'});
}
function printFaCard(id){
  const el=document.querySelector(`.facard[data-fa-id="${CSS.escape(id)}"]`);if(!el)return;
  el.classList.add('printing');document.body.classList.add('print-card');
  const done=()=>{el.classList.remove('printing');document.body.classList.remove('print-card');window.removeEventListener('afterprint',done);};
  window.addEventListener('afterprint',done);window.print();setTimeout(done,60000);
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
  let html=faCardsHtml(data.protocols)+safety+`<div class="answer"><h4>${heads[data.mode]||'Answer'}</h4>${body}${notes}<div class="meta">${clean(meta.join(', '))}</div></div>`;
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
  const cols=g.collections.length?`<h4>Whole collections</h4><ul class="reflist">${g.collections.map(c=>`<li>${link(c.url,c.title)}<small>${c.articles>20?`${Number(c.articles).toLocaleString()} articles`:'PDF collection'}</small></li>`).join('')}</ul>`:'';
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
    const pics=p.pictures||[],pic=pics[0];
    const src=out.preview||(pic&&pic.url);
    const img=src?`<img src="${clean(src)}" alt="Preview of ${clean(p.title)}" loading="lazy" data-part-img="${clean(p.id)}">`:'<div class="noimg">No preview</div>';
    const bb=(out.mesh&&out.mesh.bbox_mm)||(pic&&pic.bbox_mm);
    const size=bb?`<div class="size" data-part-size="${clean(p.id)}">${bb.map(v=>Math.round(Number(v))).join(' × ')} mm${pic&&pic.volume_cm3?` · ${Number(pic.volume_cm3)} cm³`:''}</div>`:'';
    const pieces=pics.length>1?`<div class="pieces">${pics.map((x,i)=>`<button type="button" class="${i?'':'on'}" data-piece="${clean(p.id)}" data-piece-src="${clean(x.url)}" data-piece-size="${clean((x.bbox_mm||[]).map(v=>Math.round(Number(v))).join(' × '))}">${clean(x.variant)}</button>`).join('')}</div>`:'';
    const stats=(p.outputs||[]).flatMap(o=>(o.gcode||[]).map(g=>`${clean((printers[g.printer]||{}).title||g.printer)}${o.variant?' ('+clean(o.variant)+')':''}: ${minutes(g.time_s)} · ${Number(g.weight_g).toFixed(0)} g ${clean(String(g.material).toUpperCase())}`)).join('<br>');
    const links=(p.outputs||[]).flatMap(o=>[o.stl?`<a class="btn slim" href="${clean(o.stl)}" download>STL${o.variant?' '+clean(o.variant):''}</a>`:''].concat((o.gcode||[]).filter(g=>g.url).map(g=>`<a class="btn slim" href="${clean(g.url)}" download>G-code ${clean(g.printer)}${o.variant?' '+clean(o.variant):''}</a>`))).join('');
    const custom=p.customisable&&a.tools.openscad?`<button class="btn slim" data-customise="${clean(p.id)}">Customise</button>`:'';
    return `<article class="partcard" data-part="${clean(p.id)}">${img}${pieces}<h4>${clean(p.title)}</h4>${tag(p.category)}${size}<p>${clean(p.description)}</p><div class="stats">${stats||'Not pre-sliced'}</div><small class="muted">${clean((p.print||{}).notes||'')}</small><div class="actions">${links}${custom}</div></article>`;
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
  const first=(p.pictures||[])[0];
  $('#custom-img').src=first?first.url:'';$('#custom-img').hidden=!first;
  $('#custom-size').textContent=first&&first.bbox_mm?`Default size: ${first.bbox_mm.map(v=>Math.round(Number(v))).join(' × ')} mm`:'';
  $('#armory-custom').hidden=false;$('#armory-custom').scrollIntoView({behavior:'smooth'});
}
let customTimer=null,customSeq=0,customUrl=null;
async function customPreview(){
  if(!customPart||!state.armory?.tools?.openscad)return;
  const f=Object.fromEntries(new FormData($('#custom-form')));
  const params=Object.fromEntries(Object.entries(f).filter(([k])=>k.startsWith('p_')).map(([k,v])=>[k.slice(2),Number(v)]));
  const seq=++customSeq,img=$('#custom-img');
  img.dataset.busy='1';$('#custom-size').textContent='Rendering a preview…';
  try{
    const res=await fetch('/api/armory/preview',{method:'POST',headers:authenticatedHeaders({'Content-Type':'application/json'}),body:JSON.stringify({part:customPart.id,params,variant:f.variant||''})});
    if(seq!==customSeq)return;
    if(!res.ok){let msg=`HTTP ${res.status}`;try{msg=(await res.json()).error||msg;}catch{}throw Error(msg);}
    const info=JSON.parse(res.headers.get('X-Part-Size')||'{}');
    const blob=await res.blob();if(seq!==customSeq)return;
    if(customUrl)URL.revokeObjectURL(customUrl);customUrl=URL.createObjectURL(blob);img.src=customUrl;img.hidden=false;
    const printers=state.armory.printers||{},misfit=Object.entries(info.fits||{}).filter(([,ok])=>!ok).map(([k])=>(printers[k]||{}).title||k);
    $('#custom-size').innerHTML=`${clean((info.bbox_mm||[]).map(v=>Math.round(Number(v))).join(' × '))} mm · ${clean(String(info.volume_cm3))} cm³`+(misfit.length?` · <span class="warn">too big for ${clean(misfit.join(' and '))}</span>`:'');
  }catch(err){if(seq===customSeq)$('#custom-size').textContent='Preview failed: '+err.message;}
  finally{if(seq===customSeq)img.dataset.busy='';}
}
$('#custom-form').addEventListener('input',()=>{clearTimeout(customTimer);customTimer=setTimeout(customPreview,800);});
$('#custom-form').addEventListener('change',()=>{clearTimeout(customTimer);customTimer=setTimeout(customPreview,300);});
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
// ---- Map: every Vault map as one map, place search, nearest help, my position, measuring
const geo={
  km(a,b,c,d){const r=Math.PI/180,x=Math.sin((c-a)*r/2)**2+Math.cos(a*r)*Math.cos(c*r)*Math.sin((d-b)*r/2)**2;return 6371.0088*2*Math.asin(Math.min(1,Math.sqrt(x)));},
  deg(a,b,c,d){const r=Math.PI/180,y=Math.sin((d-b)*r)*Math.cos(c*r),x=Math.cos(a*r)*Math.sin(c*r)-Math.sin(a*r)*Math.cos(c*r)*Math.cos((d-b)*r);return (Math.atan2(y,x)/r+360)%360;},
  point(deg){return ['N','NNE','NE','ENE','E','ESE','SE','SSE','S','SSW','SW','WSW','W','WNW','NW','NNW'][Math.round(deg/22.5)%16];},
  dist(km){return km<1?`${Math.round(km*1000)} m`:km<20?`${km.toFixed(1)} km`:`${Math.round(km)} km`;},
  away(from,lat,lon){return from?`${geo.dist(geo.km(from.lat,from.lon,lat,lon))} ${geo.point(geo.deg(from.lat,from.lon,lat,lon))}`:'';},
};
const mapUI={me:stored('blackbox_my_position',null),wired:false,results:[],essentials:{},index:null,poll:null,pin:null};
function myPosition(){const m=mapUI.me;return m&&Number.isFinite(m.lat)&&Number.isFinite(m.lon)?m:null;}
function setMyPosition(pos){
  mapUI.me=pos?{lat:pos.lat,lon:pos.lon,accuracy:Math.round(pos.accuracy||0),source:pos.source,at:Date.now()}:null;
  store('blackbox_my_position',mapUI.me);
  if(mapModule)mapModule.setPosition(mapUI.me);
  paintPosition();renderWaypoints();
}
function paintPosition(){
  const me=myPosition();
  $('#map-position').textContent=me?`You: ${me.lat.toFixed(5)}, ${me.lon.toFixed(5)}${me.source==='gps'?` (±${me.accuracy} m, located ${new Date(me.at).toLocaleTimeString()})`:' (set by hand)'}`:'Your position is not set';
}
function renderWaypoints(){
  const points=state.waypoints,vector=!!(mapsCatalog&&(mapsCatalog.maps||[]).some(m=>!m.error));
  if(mapModule)mapModule.setWaypoints(points);
  $('#waypoint-count').textContent=points.length?`${points.length} saved`:'';
  const me=myPosition();
  $('#waypoint-list').innerHTML=points.length?points.map(p=>{
    const lat=Number(p.latitude),lon=Number(p.longitude),away=geo.away(me,lat,lon);
    return record(p.name,`${lat.toFixed(5)}, ${lon.toFixed(5)}${away?' · '+away+' from you':''}${p.notes?'\n'+p.notes:''}`,tag(p.category),
      (vector?`<button class="btn slim" type="button" data-show-wp="${Number(p.id)}">Show on map</button>`:'')+button('Delete','delete-waypoints',p.id));
  }).join(''):empty('No waypoints yet. Click the map or search for a place, then save it.');
  $('#plot-fallback').hidden=vector;
  if(vector)return;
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
    renderWaypoints();
    if(!maps.length){renderMapEmpty();return;}
    await showMap({...mapsCatalog,maps});
    loadPlaceStatus();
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
async function showMap(cat){
  $('#map-status').textContent='Loading…';
  mapModule=mapModule||await import('/map.js');
  const m=await mapModule.show($('#vector-map'),cat,state.waypoints);
  if(!mapUI.wired){
    mapUI.wired=true;
    mapModule.onPick((lat,lon)=>{
      const f=$('#waypoint-form');f.latitude.value=lat.toFixed(6);f.longitude.value=lon.toFixed(6);
      mapUI.pin={name:'Dropped pin',label:'Clicked on the map',lat,lon,kind:'pin'};mapModule.setPin(mapUI.pin);
    });
    mapModule.onMove((lat,lon,kind)=>{$('#map-readout').textContent=`${kind==='pointer'?'Pointer':'Centre'}: ${mapModule.latLonText(lat,lon)} · ${mapModule.gridText(lat,lon)}`;});
    mapModule.onMeasure((km,n)=>{$('#measure-total').textContent=n<2?(n?'Click the next point':'Click the map to start measuring'):`${geo.dist(km)} · ${n} points`;});
  }
  mapModule.setPosition(myPosition());
  paintPosition();
  $('#flavor-btn').textContent=mapModule.getFlavor()==='dark'?'Light map':'Dark map';
  const total=cat.maps.reduce((a,x)=>a+(Number(x.size)||0),0);
  const best=cat.maps[0];
  const mb=total/1048576;
  const done=()=>{$('#map-status').textContent=`${cat.maps.length} map${cat.maps.length===1?'':'s'} · ${mb<10?mb.toFixed(1):mb.toFixed(0)} MB · detail to zoom ${Number(best.maxzoom)}`;};
  if(m.loaded())done();else m.once('idle',done);
}
// Where "nearest" and search distances are measured from: your position, else the middle of the map.
function reference(){const me=myPosition();if(me)return {...me,what:'your position'};const c=mapModule&&mapModule.centre();return c?{...c,what:'the map centre'}:null;}
async function loadPlaceStatus(){
  try{
    const st=await api('places/status');mapUI.index=st;mapUI.essentials=st.essentials||{};
    if(!$('#nearby').dataset.ready){
      const chips=['hospital','pharmacy','police','fire','water','fuel','shelter','food','toilets'].filter(k=>mapUI.essentials[k]);
      $('#nearby').insertAdjacentHTML('beforeend',chips.map(k=>`<button type="button" data-near="${clean(k)}">${clean(mapUI.essentials[k])}</button>`).join(''));
      $('#nearby').dataset.ready='1';
    }
    clearTimeout(mapUI.poll);
    if(st.state==='building'&&$('#navigation').classList.contains('active'))mapUI.poll=setTimeout(loadPlaceStatus,4000);
    if(!$('#map-side').hidden&&$('#map-side').dataset.waiting)$('#map-side-note').textContent=indexNote(st);
  }catch(err){/* search reports the error when used */}
}
function indexNote(st){
  if(!st)return '';
  if(st.state==='building')return `Building the place index from the maps: ${Math.round(st.percent||0)} % (${clean(st.map||'')}). This happens once per set of maps and takes a few minutes.`;
  if(st.state==='error')return 'The place index could not be built: '+(st.error||'unknown error');
  if(!st.ready)return 'The place index has not been built yet.';
  return '';
}
function showResults(title,note,list,{fit=true}={}){
  mapUI.results=list;
  mapModule.closePopup();
  $('#map-side').hidden=false;$('#map-side-title').textContent=title;$('#map-side-note').textContent=note||'';
  $('#map-side').dataset.waiting=list.length?'':'1';
  $('#map-results').innerHTML=list.map((r,i)=>`<li><button type="button" data-place-idx="${i}"><strong>${clean(r.name)}</strong><small>${clean([r.label,r.near,r.area].filter(Boolean).join(', '))}</small>${r.distance_km!=null?`<span class="dist">${clean(geo.dist(r.distance_km))}<small>${clean(r.bearing||'')}</small></span>`:''}</button></li>`).join('');
  mapModule.setResults(list);
  const ref=reference();
  if(fit&&list.length)mapModule.fitTo(list.slice(0,6).map(r=>({lat:r.lat,lon:r.lon})).concat(ref&&list[0].distance_km!=null&&list[0].distance_km<60?[{lat:ref.lat,lon:ref.lon}]:[]));
}
const ZOOM_FOR={city:11,town:12,village:13,suburb:13,quarter:14,hamlet:14,neighbourhood:15,locality:14,road:16,track:16,country:4,region:6,state:6};
function goPlace(r){mapUI.pin=r;mapModule.setPin(r);mapModule.flyTo(r.lat,r.lon,ZOOM_FOR[r.kind]||16);}
async function searchPlaces(q){
  q=q.trim();if(!q||!mapModule)return;
  const ref=reference(),at=ref?`&lat=${ref.lat.toFixed(6)}&lon=${ref.lon.toFixed(6)}`:'';
  try{
    const r=await api(`places?q=${encodeURIComponent(q)}${at}`);
    if(r.coordinates){$('#map-side').hidden=true;goPlace({name:q,label:'Coordinates',lat:r.coordinates.lat,lon:r.coordinates.lon,kind:'pin'});return;}
    if(!r.results.length){showResults(`No match for “${q}”`,indexNote(r.index)||'Try fewer words, a street or town name, or coordinates such as -36.757, 144.279.',[]);return;}
    showResults(`${r.results.length} result${r.results.length===1?'':'s'} for “${q}”`,(indexNote(r.index)||'')+(ref?` Distances from ${ref.what}.`:''),r.results,{fit:false});
    goPlace(r.results[0]);
  }catch(err){notice(err.message);}
}
async function nearest(kind,btn){
  const ref=reference();if(!ref||!mapModule)return;
  $$('#nearby button').forEach(b=>b.classList.toggle('active',b===btn));
  try{
    const r=await api(`places?near=${encodeURIComponent(kind)}&lat=${ref.lat.toFixed(6)}&lon=${ref.lon.toFixed(6)}`);
    const note=(indexNote(r.index)||'')+` From ${ref.what}${ref.what==='the map centre'?' (set your position with My position, or click the map and choose I am here)':''}. Straight-line distances, not road distances.`;
    showResults(r.results.length?`Nearest: ${r.label}`:`No ${r.label.toLowerCase()} found nearby`,note.trim(),r.results);
  }catch(err){notice(err.message);}
}
function locateMe(){
  const fail=msg=>notice((msg?msg+'. ':'')+'Click the map where you are and choose “I am here” to set your position by hand.');
  if(!navigator.geolocation)return fail('This browser has no location service here');
  $('#locate-btn').disabled=true;$('#locate-btn').textContent='Locating…';
  navigator.geolocation.getCurrentPosition(p=>{
    $('#locate-btn').disabled=false;$('#locate-btn').textContent='My position';
    setMyPosition({lat:p.coords.latitude,lon:p.coords.longitude,accuracy:p.coords.accuracy,source:'gps'});
    if(mapModule)mapModule.flyTo(p.coords.latitude,p.coords.longitude,15);
  },err=>{
    $('#locate-btn').disabled=false;$('#locate-btn').textContent='My position';
    const me=myPosition();if(me&&mapModule){mapModule.flyTo(me.lat,me.lon,15);}
    fail(err.code===1?'Location permission was refused':'This computer could not report its position (no GPS or location service)');
  },{enableHighAccuracy:true,timeout:15000,maximumAge:60000});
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
  if(tab==='navigation'){renderOfflineTiles();refreshMaps().then(mapAircraft);}else{clearTimeout(mapUI.poll);clearTimeout(rx.mapAirTimer);}
  if(tab==='receiver')rxOpen();
  if(tab==='knowledge'){refreshLibrary();loadFaCards();}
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
  const faBtn=e.target.closest('[data-fa]');
  if(faBtn){showFaCard(faBtn.dataset.fa);return;}
  const faPrint=e.target.closest('[data-fa-print]');
  if(faPrint){printFaCard(faPrint.dataset.faPrint);return;}
  const starter=e.target.closest('[data-ask]');
  if(starter){goTab('knowledge');$('#knowledge-form input[name="question"]').value=starter.dataset.ask;runAsk(starter.dataset.ask);return;}
  const rxChan=e.target.closest('[data-rx-hz]');
  if(rxChan){rx.modeTouched=true;rxListen(Number(rxChan.dataset.rxHz),rxChan.dataset.rxMode);return;}
  const unfav=e.target.closest('[data-rx-unfav]');
  if(unfav){try{await api('sdr/favourites/'+Number(unfav.dataset.rxUnfav),'DELETE');await rxRefresh();}catch(err){notice(err.message);}return;}
  const dl=e.target.closest('[data-rx-download]');
  if(dl){fetchFile('sdr/recordings/'+encodeURIComponent(dl.dataset.rxDownload),dl.dataset.rxDownload).catch(err=>notice(err.message));return;}
  const delrec=e.target.closest('[data-rx-delrec]');
  if(delrec){if(!confirm('Delete this recording?'))return;try{await api('sdr/recordings/'+encodeURIComponent(delrec.dataset.rxDelrec),'DELETE');rxLoadRecordings();}catch(err){notice(err.message);}return;}
  const near=e.target.closest('[data-near]');
  if(near){nearest(near.dataset.near,near);return;}
  const placeBtn=e.target.closest('[data-place-idx]');
  if(placeBtn){const r=mapUI.results[Number(placeBtn.dataset.placeIdx)];if(r)goPlace(r);return;}
  const showWp=e.target.closest('[data-show-wp]');
  if(showWp){const w=state.waypoints.find(x=>x.id===Number(showWp.dataset.showWp));if(w&&mapModule){window.scrollTo({top:$('#vector-map-section').offsetTop-20,behavior:'smooth'});mapModule.flyTo(Number(w.latitude),Number(w.longitude),15);}return;}
  const savePlace=e.target.closest('[data-save-place]');
  if(savePlace){
    let pl={};try{pl=JSON.parse(savePlace.dataset.savePlace);}catch{}
    const f=$('#waypoint-form');f.latitude.value=Number(pl.lat).toFixed(6);f.longitude.value=Number(pl.lon).toFixed(6);
    f.name.value=pl.name&&pl.name!=='Dropped pin'?pl.name:'';
    const cat={drinking_water:'water',water_point:'water',spring:'water',shelter:'shelter',camp_site:'shelter',alpine_hut:'shelter',wilderness_hut:'shelter',supermarket:'supply',convenience:'supply',fuel:'supply',hardware:'supply'}[pl.kind];
    if(cat)f.category.value=cat;
    if(mapModule)mapModule.closePopup();
    f.scrollIntoView({behavior:'smooth',block:'center'});f.name.focus();return;
  }
  const setMe=e.target.closest('[data-set-me]');
  if(setMe){let pl={};try{pl=JSON.parse(setMe.dataset.setMe);}catch{}if(Number.isFinite(pl.lat)){setMyPosition({lat:pl.lat,lon:pl.lon,accuracy:0,source:'hand'});if(mapModule)mapModule.closePopup();notice('Position set. Nearest help and distances are measured from here.');}return;}
  const wpDel=e.target.closest('[data-wp-delete]');
  if(wpDel){if(!confirm('Permanently delete this waypoint?'))return;try{await action('waypoints/'+Number(wpDel.dataset.wpDelete),'DELETE');if(mapModule)mapModule.closePopup();notice('Waypoint removed.');}catch(err){notice(err.message);}return;}
  const cat=e.target.closest('[data-armory-cat]');
  if(cat){armoryFilter=cat.dataset.armoryCat;renderArmory();return;}
  const piece=e.target.closest('[data-piece]');
  if(piece){const card=piece.closest('.partcard');card.querySelectorAll('[data-piece]').forEach(b=>b.classList.toggle('on',b===piece));
    const im=card.querySelector('[data-part-img]');if(im)im.src=piece.dataset.pieceSrc;
    const sz=card.querySelector('[data-part-size]');if(sz&&piece.dataset.pieceSize)sz.textContent=piece.dataset.pieceSize+' mm';return;}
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
// ---- Receiver: a USB RTL-SDR, receive only. One activity at a time: listen, scan, aircraft or 433 MHz sensors.
const rx={st:null,presets:null,timer:null,scanTimer:null,airTimer:null,mapAirTimer:null,modeTouched:false,
  audio:{ctx:null,gain:null,abort:null,next:0}};
const MHZ=hz=>(hz/1e6).toFixed(hz%1000?4:3).replace(/0+$/,'').replace(/\.$/,'.0');
function rxGuessMode(mhz){return mhz>=87.5&&mhz<=108?'wfm':(mhz>=108&&mhz<137)||mhz<28.8?'am':'nfm';}
async function rxLoadPresets(){
  if(rx.presets)return;
  rx.presets=await api('sdr/presets');
  $('#rx-modesel').innerHTML=Object.entries(rx.presets.modes).map(([k,v])=>`<option value="${clean(k)}">${clean(v)}</option>`).join('');
  $('#rx-modesel').value='nfm';                      // matches the placeholder channel (UHF CB 5)
  $('#rx-presets').innerHTML=rx.presets.groups.map(g=>`<div><h4>${clean(g.group)}</h4><div class="row">${g.items.map(i=>
    `<button type="button" class="chan" data-rx-hz="${Number(i.hz)}" data-rx-mode="${clean(i.mode)}" title="${clean(MHZ(i.hz))} MHz"><b>${clean(i.name)}</b><small>${clean(i.note)}</small></button>`).join('')}</div></div>`).join('');
  $('#rx-cb').innerHTML=rx.presets.cb.map(c=>`<option value="${Number(c.hz)}"${c.channel===5?' selected':''}>Channel ${Number(c.channel)} · ${clean(MHZ(c.hz))}${c.note?' · '+clean(c.note):''}</option>`).join('');
  $('#rx-band').innerHTML=Object.entries(rx.presets.bands).map(([k,b])=>`<option value="${clean(k)}">${clean(b.label)}</option>`).join('');
}
function rxPaint(st){
  rx.st=st;
  const box=$('#rx-state');box.dataset.state=st.state;
  $('#rx-headline').textContent=st.headline;
  const usb=(st.usb||[])[0];
  $('#rx-sub').textContent=st.error?st.error:st.state==='ready'||st.state==='busy-here'?
    [usb?`USB ${usb.vid}:${usb.pid}`:'',usb&&usb.driver?`driver ${usb.driver}`:'',st.probe&&st.probe.gains&&st.probe.gains.length?`${st.probe.gains.length} gain steps`:''].filter(Boolean).join(' · '):
    st.state==='no-tools'?'BLACKBOX drives the dongle with the rtl-sdr command-line tools.':'';
  $('#rx-steps').hidden=!st.steps.length;
  $('#rx-steps').innerHTML=st.steps.map(x=>`<li>${clean(x).replace(/(echo .+?rtlsdr\.conf|sudo [a-z0-9 _.\-]+|FORGE\.cmd fetch [^,.]+)/g,'<code>$1</code>')}</li>`).join('');
  const listening=st.mode==='listen',busy=st.mode!=='idle';
  $('#rx-mode-chip').textContent={idle:'Idle',listen:'Listening',scan:'Scanning',aircraft:'Tracking aircraft',sensors:'433 MHz sensors'}[st.mode]||st.mode;
  $('#rx-mode-chip').className='chip'+(busy?'':' muted');
  $('#rx-stop').disabled=!busy;
  $('#rx-record').disabled=!listening;
  $('#rx-record').setAttribute('aria-pressed',String(!!st.recording));
  $('#rx-record').textContent=st.recording?`Stop recording (${Math.round(st.recording.seconds)} s)`:'Record';
  $('#rx-now').hidden=!listening;
  if(listening){
    $('#rx-now-freq').textContent=MHZ(st.detail.hz)+' MHz';
    $('#rx-now-mode').textContent=st.detail.mode_label;
    const lvl=Math.max(-60,Math.min(0,st.level_db??-60));
    $('#rx-meter').style.width=`${Math.round((lvl+60)/60*100)}%`;
    $('#rx-meter-box').setAttribute('aria-valuenow',String(Math.round(lvl)));
    $('#rx-now-note').textContent=rx.audio.abort?`Playing here · signal ${Math.round(lvl)} dBFS`:'Not playing in this browser: press Listen to hear it';
    $$('.chan').forEach(b=>b.classList.toggle('on',Number(b.dataset.rxHz)===st.detail.hz));
  }else $$('.chan').forEach(b=>b.classList.remove('on'));
  $('#rx-air-btn').textContent=st.mode==='aircraft'?'Tracking…':'Track aircraft';
  $('#rx-433-btn').textContent=st.mode==='sensors'?'Listening…':'Listen';
  $('#rx-433-btn').disabled=!st.tools.rtl_433&&st.mode!=='sensors';
  if(!st.tools.rtl_433)$('#rx-433-note').textContent='Needs rtl_433: on the Orin, sudo apt install rtl-433; on Windows, put rtl_433.exe with the receiver tools.';
  const s=st.settings||{};
  if(document.activeElement!==$('#rx-squelch')){$('#rx-squelch').value=s.squelch||0;$('#rx-squelch-out').textContent=s.squelch?s.squelch:'off';}
  if(document.activeElement!==$('#rx-gain')){$('#rx-gain').value=s.gain==null?-1:s.gain;$('#rx-gain-out').textContent=s.gain==null?'auto':s.gain+' dB';}
  if(document.activeElement!==$('#rx-ppm'))$('#rx-ppm').value=s.ppm||0;
  if(!$('#rx-mhz').value&&s.last){$('#rx-mhz').value=MHZ(s.last.hz);$('#rx-modesel').value=s.last.mode;}
  $('#rx-favs').innerHTML=(s.favourites||[]).map((f,i)=>`<li><button type="button" class="linkish" data-rx-hz="${Number(f.hz)}" data-rx-mode="${clean(f.mode)}">${clean(f.name)}<small>${clean(MHZ(f.hz))} MHz · ${clean((rx.presets&&rx.presets.modes[f.mode])||f.mode)}</small></button><button class="btn slim" type="button" data-rx-unfav="${i}">Remove</button></li>`).join('')||'<li class="muted">None yet. Tune a channel, then Save this channel.</li>';
  if(!listening&&rx.audio.abort)rxStopAudio();
}
async function rxRefresh(check=false){
  try{rxPaint(check?await api('sdr/check','POST',{}):await api('sdr/status'));}
  catch(err){$('#rx-headline').textContent='Receiver status unavailable';$('#rx-sub').textContent=err.message;}
  clearTimeout(rx.timer);
  const here=$('#receiver').classList.contains('active');
  if(here||(rx.st&&rx.st.mode==='listen'))rx.timer=setTimeout(rxRefresh,rx.st&&rx.st.mode==='listen'?1000:here?6000:5000);
}
function rxStopAudio(){if(rx.audio.abort){rx.audio.abort.abort();rx.audio.abort=null;}}
async function rxPlay(){
  rxStopAudio();
  const A=rx.audio;
  if(!A.ctx){const C=window.AudioContext||window.webkitAudioContext;if(!C)throw Error('This browser cannot play live audio');A.ctx=new C();A.gain=A.ctx.createGain();A.gain.connect(A.ctx.destination);}
  await A.ctx.resume();
  A.gain.gain.value=(Number($('#rx-volume').value)/100)**2;
  const ctl=new AbortController();A.abort=ctl;A.next=0;
  let res;
  try{res=await fetch('/api/sdr/audio',{headers:authenticatedHeaders(),signal:ctl.signal});}catch(err){if(A.abort===ctl)A.abort=null;return;}
  if(!res.ok){if(A.abort===ctl)A.abort=null;return;}
  const rate=Number(res.headers.get('X-Sample-Rate'))||24000,reader=res.body.getReader();
  let carry=null;
  try{
    for(;;){
      const {value,done}=await reader.read();if(done)break;
      let bytes=value;
      if(carry){const m=new Uint8Array(carry.length+bytes.length);m.set(carry);m.set(bytes,carry.length);bytes=m;carry=null;}
      if(bytes.length%2){carry=bytes.slice(bytes.length-1);bytes=bytes.slice(0,bytes.length-1);}
      const n=bytes.length/2;if(!n)continue;
      const dv=new DataView(bytes.buffer,bytes.byteOffset,bytes.length),buf=A.ctx.createBuffer(1,n,rate),ch=buf.getChannelData(0);
      for(let i=0;i<n;i++)ch[i]=dv.getInt16(2*i,true)/32768;
      const src=A.ctx.createBufferSource();src.buffer=buf;src.connect(A.gain);
      const now=A.ctx.currentTime;
      if(A.next<now+0.03||A.next>now+1.5)A.next=now+0.3;   // keep a short cushion; drop latency that built up
      src.start(A.next);A.next+=buf.duration;
    }
  }catch(err){/* aborted: retuned or stopped */}
  finally{if(A.abort===ctl)A.abort=null;}
}
async function rxListen(hz,mode){
  try{
    const mhz=hz/1e6;
    $('#rx-mhz').value=MHZ(hz);if(mode)$('#rx-modesel').value=mode;
    await api('sdr/listen','POST',{mhz,mode:$('#rx-modesel').value});
    rxPlay().catch(err=>notice(err.message));
    await rxRefresh();
  }catch(err){notice(err.message);rxRefresh();}
}
async function rxApplySettings(patch){
  try{
    const s=await api('sdr/settings','PATCH',patch);
    if(rx.st){rx.st.settings=s;}
    if(rx.st&&rx.st.mode==='listen')rxListen(rx.st.detail.hz,rx.st.detail.mode);   // the tools take these at start-up
  }catch(err){notice(err.message);}
}
function rxDrawSpectrum(result){
  const c=$('#rx-spectrum'),g=c.getContext('2d'),w=c.width=Math.max(320,Math.round(c.clientWidth*(window.devicePixelRatio||1))),h=c.height=Math.round(220*(window.devicePixelRatio||1));
  g.clearRect(0,0,w,h);
  const pts=(result&&result.spectrum)||[];
  if(pts.length<2){g.fillStyle='#86958c';g.font=`${14*(window.devicePixelRatio||1)}px sans-serif`;g.fillText(result?'No readings':'Choose a band and press Scan',16,30);return;}
  const f0=result.start_hz,f1=result.stop_hz,dbs=pts.map(p=>p[1]),lo=Math.min(...dbs)-3,hi=Math.max(...dbs)+3,pad=8;
  const X=f=>pad+(f-f0)/(f1-f0)*(w-2*pad),Y=d=>h-pad-(d-lo)/(hi-lo)*(h-2*pad-18);
  if(result.floor_db!=null){g.strokeStyle='#44544b';g.setLineDash([6,6]);g.beginPath();g.moveTo(pad,Y(result.floor_db));g.lineTo(w-pad,Y(result.floor_db));g.stroke();g.setLineDash([]);}
  g.beginPath();g.moveTo(X(pts[0][0]),h-pad);pts.forEach(p=>g.lineTo(X(p[0]),Y(p[1])));g.lineTo(X(pts[pts.length-1][0]),h-pad);g.closePath();
  g.fillStyle='rgba(244,182,63,0.18)';g.fill();
  g.beginPath();pts.forEach((p,i)=>i?g.lineTo(X(p[0]),Y(p[1])):g.moveTo(X(p[0]),Y(p[1])));g.strokeStyle='#f4b63f';g.lineWidth=1.5*(window.devicePixelRatio||1);g.stroke();
  g.fillStyle='#eef1ea';g.font=`${12*(window.devicePixelRatio||1)}px sans-serif`;
  (result.peaks||[]).slice(0,8).forEach(pk=>{const x=X(pk.hz),y=Y(pk.db);g.fillRect(x-1,y-6,2,6);g.fillText(MHZ(pk.hz),Math.min(x+3,w-70),Math.max(y-8,14));});
  g.fillStyle='#86958c';g.fillText(MHZ(f0)+' MHz',pad,h-pad-2);const t=MHZ(f1)+' MHz';g.fillText(t,w-pad-g.measureText(t).width,h-pad-2);
}
function rxPaintScan(view){
  const r=view.result;
  $('#rx-scan-btn').disabled=view.running;$('#rx-scan-btn').textContent=view.running?`Scanning ${view.progress||0} %`:'Scan';
  if(!r){if(!view.running)rxDrawSpectrum(null);return;}
  rxDrawSpectrum(r);
  $('#rx-scan-note').textContent=`${r.label}, swept at ${r.when}. Noise floor ${r.floor_db} dB. ${r.peaks.length?'Strongest channels below: press one to listen.':'Nothing stood clear of the noise; try another band or a better antenna.'}`;
  $('#rx-peaks').innerHTML=r.peaks.map(p=>`<li><button type="button" data-rx-hz="${Number(p.hz)}" data-rx-mode="${clean(r.listen_mode)}"><b>${clean(MHZ(p.hz))}</b><small>${clean(String(p.above_floor_db))} dB above the noise</small></button></li>`).join('');
}
async function rxPollScan(){
  clearTimeout(rx.scanTimer);
  try{const v=await api('sdr/scan');rxPaintScan(v);if(v.running)rx.scanTimer=setTimeout(rxPollScan,700);else rxRefresh();}catch(err){notice(err.message);}
}
function rxPaintAir(v){
  const list=v.aircraft||[];
  $('#rx-air').innerHTML=list.length?list.map(a=>`<tr><td><b>${clean(a.callsign||a.icao)}</b>${a.callsign?` <small>${clean(a.icao)}</small>`:''}</td><td>${a.altitude_ft!=null?clean(Math.round(a.altitude_ft).toLocaleString()+' ft'):'—'}</td><td>${a.speed_kt!=null?clean(Math.round(a.speed_kt)+' kt'):'—'}</td><td>${a.track!=null?clean(Math.round(a.track)+'°'):'—'}</td><td>${clean(Math.round(a.age_s)+' s ago')}${a.lat!=null?'':' <small>no position yet</small>'}</td></tr>`).join(''):
    `<tr><td colspan="5" class="muted">${v.running?'Listening on 1090 MHz. Aircraft appear as their broadcasts are heard.':'Press Track aircraft.'}</td></tr>`;
  if(v.running)$('#rx-air-note').textContent=`${list.length} aircraft · ${v.frames} messages decoded${v.bad_frames?`, ${v.bad_frames} damaged ones skipped`:''}.`;
}
async function rxPollAir(){
  clearTimeout(rx.airTimer);
  try{const v=await api('sdr/aircraft');rxPaintAir(v);if(v.running&&$('#receiver').classList.contains('active'))rx.airTimer=setTimeout(rxPollAir,2000);}catch(err){/* shown on next refresh */}
}
async function rxPoll433(){
  try{
    const v=await api('sdr/sensors');
    $('#rx-433').innerHTML=v.devices.length?v.devices.map(d=>{
      const vals=Object.entries(d).filter(([k])=>!['time','model','id','channel','mic','mod','freq','freq1','freq2','rssi','snr','noise'].includes(k)).map(([k,x])=>`${k.replace(/_/g,' ')} ${typeof x==='number'?Math.round(x*10)/10:x}`).join(' · ');
      return record(`${d.model}${d.id!=null?' '+d.id:''}${d.channel!=null?' ch '+d.channel:''}`,vals,`<small>${clean(String(d.time||''))}</small>`);}).join(''):
      empty(v.running?'Listening on 433.92 MHz. Sensors appear when they next transmit (most do every 30 to 60 seconds).':'Press Listen to hear 433 MHz sensors.');
    if(v.running&&$('#receiver').classList.contains('active'))setTimeout(rxPoll433,3000);
  }catch(err){/* ignore */}
}
async function rxLoadRecordings(){
  try{
    const r=await api('sdr/recordings');
    $('#rx-recs-count').textContent=r.recordings.length?`${r.recordings.length} saved`:'';
    $('#rx-recs').innerHTML=r.recordings.length?r.recordings.map(x=>record(x.name,`${x.when} · ${Math.round(x.seconds)} s · ${(x.bytes/1048576).toFixed(1)} MB`,'',
      `<button class="btn slim" type="button" data-rx-download="${clean(x.name)}">Download</button><button class="btn slim" type="button" data-rx-delrec="${clean(x.name)}">Delete</button>`)).join(''):empty('Recordings of what you listen to are kept here, as WAV files.');
  }catch(err){/* ignore */}
}
async function rxOpen(){
  try{await rxLoadPresets();}catch(err){notice(err.message);}
  await rxRefresh();
  rxLoadRecordings();
  if(rx.st&&rx.st.mode==='scan')rxPollScan();else api('sdr/scan').then(rxPaintScan).catch(()=>{});
  if(rx.st&&rx.st.mode==='aircraft')rxPollAir();else if(!$('#rx-air tr'))rxPaintAir({aircraft:[],running:false});
  if(rx.st&&rx.st.mode==='sensors')rxPoll433();else if(!$('#rx-433').children.length)$('#rx-433').innerHTML=empty('Press Listen to hear 433 MHz sensors.');
}
$('#rx-check').addEventListener('click',()=>rxRefresh(true));
$('#rx-form').addEventListener('submit',e=>{e.preventDefault();const mhz=Number($('#rx-mhz').value);if(!(mhz>0))return notice('Enter a frequency in MHz, for example 476.525');rxListen(Math.round(mhz*1e6),$('#rx-modesel').value);});
$('#rx-mhz').addEventListener('input',()=>{const mhz=Number($('#rx-mhz').value);if(mhz>0&&!rx.modeTouched)$('#rx-modesel').value=rxGuessMode(mhz);});
$('#rx-modesel').addEventListener('change',()=>{rx.modeTouched=true;});
$('#rx-stop').addEventListener('click',async()=>{rxStopAudio();try{rxPaint(await api('sdr/stop','POST',{}));}catch(err){notice(err.message);}rxLoadRecordings();});
$('#rx-record').addEventListener('click',async()=>{try{const on=$('#rx-record').getAttribute('aria-pressed')!=='true';await api('sdr/record','POST',{on});if(!on)rxLoadRecordings();await rxRefresh();}catch(err){notice(err.message);}});
$('#rx-volume').addEventListener('input',()=>{const v=Number($('#rx-volume').value);if(rx.audio.gain)rx.audio.gain.gain.value=(v/100)**2;store('blackbox_rx_volume',v);});
$('#rx-volume').value=stored('blackbox_rx_volume',70)??70;
$('#rx-squelch').addEventListener('input',()=>{const v=Number($('#rx-squelch').value);$('#rx-squelch-out').textContent=v?String(v):'off';});
$('#rx-squelch').addEventListener('change',()=>rxApplySettings({squelch:Number($('#rx-squelch').value)}));
$('#rx-gain').addEventListener('input',()=>{const v=Number($('#rx-gain').value);$('#rx-gain-out').textContent=v<0?'auto':v.toFixed(1)+' dB';});
$('#rx-gain').addEventListener('change',()=>{const v=Number($('#rx-gain').value);rxApplySettings({gain:v<0?'auto':v});});
$('#rx-ppm').addEventListener('change',()=>rxApplySettings({ppm:Math.round(Number($('#rx-ppm').value)||0)}));
$('#rx-cb-go').addEventListener('click',()=>rxListen(Number($('#rx-cb').value),'nfm'));
$('#rx-save-fav').addEventListener('click',async()=>{
  const mhz=Number($('#rx-mhz').value);if(!(mhz>0))return notice('Tune a channel first.');
  const name=prompt('Name for this channel',`${MHZ(Math.round(mhz*1e6))} MHz`);if(!name)return;
  try{await api('sdr/favourites','POST',{name,mhz,mode:$('#rx-modesel').value});await rxRefresh();}catch(err){notice(err.message);}
});
$('#rx-scan-btn').addEventListener('click',async()=>{rxStopAudio();try{await api('sdr/scan','POST',{band:$('#rx-band').value});$('#rx-peaks').innerHTML='';rxPollScan();rxRefresh();}catch(err){notice(err.message);}});
$('#rx-air-btn').addEventListener('click',async()=>{
  rxStopAudio();
  const me=myPosition(),body=me?{lat:me.lat,lon:me.lon}:{};
  try{await api('sdr/aircraft','POST',body);await rxRefresh();rxPollAir();}catch(err){notice(err.message);}
});
$('#rx-433-btn').addEventListener('click',async()=>{rxStopAudio();try{await api('sdr/sensors','POST',{});await rxRefresh();rxPoll433();}catch(err){notice(err.message);}});
// aircraft on the Map while tracking
async function mapAircraft(){
  clearTimeout(rx.mapAirTimer);
  if(!$('#navigation').classList.contains('active')||!mapModule)return;
  try{
    const v=await api('sdr/aircraft');
    mapModule.setAircraft(v.aircraft||[]);
    if(v.running)rx.mapAirTimer=setTimeout(mapAircraft,2500);
  }catch(err){/* the map works without the receiver */}
}
$('#custom-close').addEventListener('click',()=>{$('#armory-custom').hidden=true;});
$('#custom-form').addEventListener('submit',async e=>{
  e.preventDefault();if(!customPart)return;
  const f=Object.fromEntries(new FormData(e.target));
  const params=Object.fromEntries(Object.entries(f).filter(([k])=>k.startsWith('p_')).map(([k,v])=>[k.slice(2),Number(v)]));
  clearTimeout(customTimer);
  const btn=$('#custom-btn');btn.disabled=true;btn.textContent=f.printer?'Building and slicing…':'Building…';
  try{const name=await downloadPost('armory/render',{part:customPart.id,params,variant:f.variant||'',printer:f.printer||'',material:f.material});notice('Built '+name);}
  catch(err){notice(err.message);}
  finally{btn.disabled=false;btn.textContent='Build and download';}
});
$('#refresh-btn').addEventListener('click',refresh);
$('#place-form').addEventListener('submit',e=>{e.preventDefault();searchPlaces($('#place-q').value);});
$('#map-side-close').addEventListener('click',()=>{$('#map-side').hidden=true;$$('#nearby button').forEach(b=>b.classList.remove('active'));if(mapModule)mapModule.setResults([]);});
$('#locate-btn').addEventListener('click',locateMe);
$('#measure-btn').addEventListener('click',()=>{if(!mapModule)return;const on=mapModule.setMeasuring($('#measure-btn').getAttribute('aria-pressed')!=='true');$('#measure-btn').setAttribute('aria-pressed',String(on));$('#measure-bar').hidden=!on;if(on)mapModule.closePopup();});
$('#measure-undo').addEventListener('click',()=>mapModule&&mapModule.undoMeasure());
$('#measure-done').addEventListener('click',()=>{if(!mapModule)return;mapModule.setMeasuring(false);$('#measure-btn').setAttribute('aria-pressed','false');$('#measure-bar').hidden=true;});
$('#flavor-btn').addEventListener('click',()=>{if(!mapModule)return;const f=mapModule.setFlavor(mapModule.getFlavor()==='dark'?'light':'dark');$('#flavor-btn').textContent=f==='dark'?'Light map':'Dark map';});
$('#wp-from-centre').addEventListener('click',()=>{const c=mapModule&&mapModule.centre();if(!c)return notice('Open the map first.');const f=$('#waypoint-form');f.latitude.value=c.lat.toFixed(6);f.longitude.value=c.lon.toFixed(6);f.name.focus();});
$('#wp-from-me').addEventListener('click',()=>{const me=myPosition();if(!me)return notice('Your position is not set yet: use My position on the map.');const f=$('#waypoint-form');f.latitude.value=me.lat.toFixed(6);f.longitude.value=me.lon.toFixed(6);f.name.focus();});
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
