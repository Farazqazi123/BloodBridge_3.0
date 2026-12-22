'use strict';
const $ = selector => document.querySelector(selector);
const root = $('#root');
const groups = ['A+','A-','B+','B-','AB+','AB-','O+','O-'];

const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const groupOptions = selected => groups.map(g => `<option ${g===selected?'selected':''}>${g}</option>`).join('');
const timeLabel = date => new Date(date).toLocaleString();
const formData = form => Object.fromEntries(new FormData(form));
let token = sessionStorage.getItem('bloodbridge-v3-token');
let user = null, tab = 'requests', revision = 0;

async function api(path, method='GET', body) {
  const headers = {'Content-Type':'application/json'};
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch('/api'+path, {method,headers,body:body===undefined?undefined:JSON.stringify(body)});
  const data = await response.json();
  if (!response.ok) {
    if (response.status===401 && user) {sessionStorage.removeItem('bloodbridge-v3-token'); location.reload();}
    throw new Error(Array.isArray(data.detail)?data.detail.map(x=>{const field=x.loc?.slice(1).join('.');return field?field+': '+x.msg:x.msg;}).join('; '):data.detail||'Request failed.');
  }
  return data;
}
function message(text, error=false) {
  const host = $('#message') || $('#auth-message');
  if (host) {host.className = `alert${error?' error':''}`;host.textContent=text;}
}
async function action(button, operation, refresh=true) {
  if (button) button.disabled=true;
  try {const result=await operation(); if(result?.message) message(result.message); if(refresh && user) await render();}
  catch(error) {message(error.message||'Network error.',true);}
  finally {if(button) button.disabled=false;}
}
async function signIn(email,password) {
  const result=await api('/login','POST',{email,password});
  token=result.token; sessionStorage.setItem('bloodbridge-v3-token',token); user=result.user; dashboard();
}
function setupLogin() {
  const registration=$('#registration'), login=$('#login-section'), reset=$('#reset-section');
  const regForm=$('#register-form');
  $('#register-group').innerHTML=groupOptions('O+');
  function selectMode(mode,role){
    registration.hidden=mode!=='register';login.hidden=mode!=='login';reset.hidden=mode!=='reset';
    $('#show-login').classList.toggle('active',mode==='login');$('#show-register').classList.toggle('active',mode==='register');
    if(role)regForm.elements.role.value=role;
    $('#register-group-label').hidden=regForm.elements.role.value!=='donor';
    $('#auth-message').textContent='';$('#auth-message').className='';
  }
  $('#show-login').onclick=()=>selectMode('login');$('#show-register').onclick=()=>selectMode('register');
  regForm.elements.role.onchange=()=>{$('#register-group-label').hidden=regForm.elements.role.value!=='donor';};
  document.querySelectorAll('[data-register-role]').forEach(b=>b.onclick=()=>selectMode('register',b.dataset.registerRole));
  $('#login-form').onsubmit=e=>{e.preventDefault();const d=formData(e.target);action(e.submitter,()=>signIn(d.email,d.password),false);};
  regForm.onsubmit=e=>{e.preventDefault();const d=formData(e.target);if(d.role==='requester')delete d.blood_group;action(e.submitter,async()=>{const result=await api('/register','POST',d);regForm.reset();selectMode('login');$('#login-form').elements.email.value=d.email;return result;},false);};
  function emailAction(path,button){const email=$('#login-form').elements.email.value.trim()||prompt('Enter your account email:');if(email)action(button,()=>api(path,'POST',{email}),false);}
  $('#forgot-password').onclick=e=>emailAction('/password/forgot',e.currentTarget);
  $('#resend-verification').onclick=e=>emailAction('/email/resend',e.currentTarget);
  api('/health').then(h=>{
    const status=$('#auth-status');
    if(status)status.textContent=h.email_enabled?'Email delivery is configured.':'Email verification and password reset are not configured.';
    const banner=$('#cloud-demo-notice');if(banner)banner.hidden=!h.serverless;
  }).catch(()=>{});
  const hash=new URLSearchParams(location.hash.slice(1));
  if(hash.has('verify')){const code=hash.get('verify');history.replaceState(null,'','/#auth');document.getElementById('auth').scrollIntoView();action(null,()=>api('/email/verify','POST',{token:code}),false);}
  if(hash.has('reset')){const code=hash.get('reset');history.replaceState(null,'','/#auth');selectMode('reset');document.getElementById('auth').scrollIntoView();$('#reset-form').onsubmit=e=>{e.preventDefault();action(e.submitter,async()=>{const r=await api('/password/reset','POST',{token:code,password:e.target.elements.password.value});selectMode('login');return r;},false);};}
  loadDirectory();
  $('#public-resource-load').onclick=async e=>{const button=e.currentTarget,host=$('#public-resource-results');button.disabled=true;host.textContent='Fetching permitted public pages…';try{host.innerHTML=resourceCards(await api('/resources'));}catch(error){host.textContent=error.message;}finally{button.disabled=false;}};
}
function mapButton(lat,lon){return `<button type="button" class="map-action secondary" data-map-lat="${Number(lat)}" data-map-lon="${Number(lon)}">View hospital map ↗</button>`;}
function showMap(button){const lat=Number(button.dataset.mapLat),lon=Number(button.dataset.mapLon);if(!Number.isFinite(lat)||!Number.isFinite(lon))return;const iframe=document.createElement('iframe');iframe.className='map-frame';iframe.title='Hospital location map';iframe.loading='lazy';iframe.referrerPolicy='no-referrer';iframe.src='https://www.openstreetmap.org/export/embed.html?bbox='+encodeURIComponent([lon-.025,lat-.015,lon+.025,lat+.015].join(','))+'&layer=mapnik&marker='+encodeURIComponent([lat,lon].join(','));button.replaceWith(iframe);}
function hospitalCard(h){return `<article class="panel request-card"><span class="pill verified">Onboarded hospital</span><h3>${escapeHtml(h.name)}</h3><p class="muted">${escapeHtml(h.city)}</p><p class="small">Public contact: ${escapeHtml(h.contact)}</p>${mapButton(h.latitude,h.longitude)}</article>`;}
async function loadDirectory(){const host=$('#directory-results');try{const hospitals=await api('/hospitals');if(!host.isConnected)return;host.innerHTML=hospitals.map(hospitalCard).join('')||'<div class="empty">No hospitals have been onboarded yet. An administrator must add an authorized hospital before blood requests can be submitted.</div>';host.onclick=e=>{const button=e.target.closest('[data-map-lat]');if(button)showMap(button);};}catch(error){host.textContent=error.message;}}
const roleTitles={requester:'Requester dashboard',donor:'Donor dashboard',hospital:'Hospital review desk',admin:'Administration'};
const roleSubtitles={requester:'Create and track hospital-reviewed blood requests.',donor:'Find matching requests and manage your voluntary availability.',hospital:'Review requests and record received units.',admin:'Monitor requests, accounts and system activity.'};
function dashboard() {
  root.replaceChildren($('#dashboard').content.cloneNode(true));
  document.querySelector('.public-nav').hidden=true;document.querySelector('.header-cta').hidden=true;
  $('#profile-mini').innerHTML=`<span class="avatar">${escapeHtml(user.name.slice(0,1).toUpperCase())}</span><div><strong>${escapeHtml(user.name)}</strong><span>${escapeHtml(user.role)} • ${escapeHtml(user.city)}</span></div>`;
  $('#role-label').textContent=roleTitles[user.role];$('#welcome').textContent=`Hello, ${user.name}`;$('#subtitle').textContent=roleSubtitles[user.role];
  const nav=[['requests','Overview'],['explore','Find hospitals'],['inventory','Blood inventory'],...(user.role==='requester'?[['create','New request']]:[]),...(user.role==='donor'?[['profile','My donor profile'],['activity','My activity']]:[]),...(['donor','hospital'].includes(user.role)?[['appointments','Appointments'],['donations','Confirmed donations']]:[]),['notifications','Notifications'],['resources','Blood donation resources'],['settings','Account security'],...(user.role==='admin'?[['analytics','Analytics'],['hospitals','Hospital onboarding'],['reports','Reports'],['users','Manage accounts'],['audit','Audit log']]:[])];
  $('#nav').innerHTML=nav.map(([id,label])=>`<button data-tab="${id}"><span>${label}</span>${id==="notifications"?'<span id="notification-count" class="nav-count" hidden></span>':""}</button>`).join('');
  $('#nav').onclick=e=>{const b=e.target.closest('[data-tab]');if(b)openTab(b.dataset.tab);};
  $('#refresh').onclick=()=>render();$('#logout').onclick=async()=>{try{await api('/logout','POST');}finally{stopNotifications();closeMapView();sessionStorage.removeItem('bloodbridge-v3-token');location.reload();}};
  render();startNotifications();
}
function stat(value,label){return `<div class="stat"><strong>${value}</strong><span>${label}</span></div>`;}
function requestCard(r){
  const open=['pending','verified'].includes(r.status), hospital=user.role==='hospital', donor=user.role==='donor';
  let controls='';
  if(user.role==='requester'&&open)controls+=`<button class="danger" data-action="cancel" data-id="${r.id}">Cancel request</button>`;
  if(hospital&&r.status==='pending')controls+=`<button class="primary" data-action="approve" data-id="${r.id}">Approve</button><button class="danger" data-action="reject" data-id="${r.id}">Reject</button>`;
  if(hospital&&r.status==='verified')controls+=`<button class="primary" data-action="receive" data-id="${r.id}">Record other units received</button>`;
  if(donor&&r.status==='verified'){if(r.my_response==='pledged')controls+=`<button class="primary" data-action="book-appointment" data-id="${r.id}">Book appointment</button><button data-action="withdrawn" data-id="${r.id}">Withdraw pledge</button>`;else if(user.available)controls+=`<button class="primary" data-action="pledged" data-id="${r.id}">Volunteer to donate</button>`;else controls+='<span class="muted small">Set your availability to respond.</span>';}
  if(user.role==="donor"||user.role==="requester")controls+=buttonFor("report-request",r.id,"Report");
  return `<article class="panel request-card" data-request-card data-status="${escapeHtml(r.status)}" data-group="${escapeHtml(r.blood_group)}"><div class="request-top"><span class="blood">${escapeHtml(r.blood_group)}</span><span class="pill ${escapeHtml(r.status)}">${escapeHtml(r.status)}</span></div><h3>${escapeHtml(r.hospital)}</h3><p class="small muted">${escapeHtml(r.city)} · Request #${r.id} · ${escapeHtml(r.urgency)}</p><div class="metrics"><span>${r.received} / ${r.units} units received</span><span>${r.pledges} pledge(s)</span></div><div class="progress" role="progressbar" aria-label="Received units" aria-valuenow="${r.received}" aria-valuemax="${r.units}"><div style="width:${100*r.received/r.units}%"></div></div>${r.match_count!==undefined&&r.status==='verified'?`<p class="small muted">${r.match_count} potential available donor(s)</p>`:''}${r.hospital_reference?`<p class="small">Hospital reference: ${escapeHtml(r.hospital_reference)}</p>`:''}${r.verification_note?`<p class="small">Review: ${escapeHtml(r.verification_note)}</p>`:''}<p class="small muted">Expires: ${escapeHtml(timeLabel(r.expires_at))}</p>${r.distance_km!=null?`<p class="small">Approximately ${r.distance_km} km away (straight-line)</p>`:''}${r.contact?`<p class="small">Hospital contact: ${escapeHtml(r.contact)}</p>`:''}${donor&&r.hospital_latitude!=null?mapButton(r.hospital_latitude,r.hospital_longitude):''}<div class="actions">${controls}</div></article>`;
}
async function render(){
  closeMapView();
  const current=++revision, activeTab=tab, host=$('#content');
  if(!host)return;
  document.querySelectorAll('[data-tab]').forEach(b=>b.classList.toggle('active',b.dataset.tab===tab));
  host.innerHTML='<div class="empty">Loading…</div>';
  try{
    let html='';
    if(tab==='requests'){
      const requests=await api('/requests');if(user.role==='donor')requests.sort((a,b)=>(a.distance_km??Infinity)-(b.distance_km??Infinity));
      html=`<div class="stat-grid">${stat(requests.length,'Visible requests')}${stat(requests.filter(r=>r.status==='verified').length,'Verified / open')}${stat(requests.filter(r=>r.status==='fulfilled').length,'Fulfilled')}</div><div class="section-title"><h2>Blood requests</h2></div>${user.role==='donor'?'<p class="muted small">Exact blood group and approximate distance within 30 km, or city matching when location is not shared. Hospital screening is always required.</p>':''}<div class="filter-row"><input id="request-search" placeholder="Search hospital or request" aria-label="Search requests"><select id="request-status" aria-label="Request status"><option value="">All statuses</option>${["pending","verified","fulfilled","rejected","cancelled","expired"].map(s=>`<option>${s}</option>`).join("")}</select><select id="request-group" aria-label="Blood group"><option value="">All blood groups</option>${groupOptions("")}</select></div><div class="request-grid">${requests.map(requestCard).join('')||'<div class="empty"><strong>No requests to display yet.</strong><br>New requests will appear here as the network grows.</div>'}</div>`;
    }else if(tab==='explore'){html=exploreView();
    }else if(tab==='inventory'){html=await inventoryView();
    }else if(tab==='appointments'){html=await appointmentsView();
    }else if(tab==='donations'){html=await donationView();
    }else if(tab==='analytics'){html=await analyticsView();
    }else if(tab==='reports'){html=await reportsView();
    }else if(tab==='settings'){html=settingsView();
    }else if(tab==='create'){
      const hospitals=await api('/hospitals');if(!hospitals.length){html='<div class="empty"><strong>No participating hospitals yet.</strong><br>Ask an administrator to onboard an authorized hospital before submitting a request.</div>';}else html=`<div class="panel form-panel"><h2>Submit a request</h2><p class="muted">The hospital must verify the request and confirm urgency before donors are notified.</p><form id="create-form"><label>Hospital<select name="hospital_id">${hospitals.map(h=>`<option value="${h.id}" ${h.id===preferredHospital?"selected":""}>${escapeHtml(h.name)} — ${escapeHtml(h.city)}</option>`).join('')}</select></label><div class="two-col"><label>Blood group<select name="blood_group">${groupOptions('O+')}</select></label><label>Units requested<input name="units" type="number" min="1" max="10" value="1" required></label></div><label>Hospital reference<input name="hospital_reference" minlength="3" maxlength="100" placeholder="Reference provided by hospital" required><small>Do not enter patient names, identification numbers or medical details.</small></label><label>Reported urgency<select name="urgency"><option>routine</option><option>urgent</option><option>critical</option></select></label><button class="primary">Submit for verification</button></form></div>`;
    }else if(tab==='profile'){
      user=await api('/me');html=`<div class="panel form-panel"><h2>Donor profile</h2><p class="muted">Availability is voluntary and does not establish medical eligibility.</p><form id="profile-form"><label>City<input name="city" value="${escapeHtml(user.city)}" required maxlength="60"></label><label>Blood group<select name="blood_group">${groupOptions(user.blood_group)}</select></label><label>Last donation (optional)<input name="last_donation" type="date" value="${escapeHtml(user.last_donation)}"></label><label>Availability<select name="available"><option value="true" ${user.available?'selected':''}>Available</option><option value="false" ${!user.available?'selected':''}>Unavailable</option></select></label><div class="two-col"><label>Approximate latitude (optional)<input name="latitude" type="number" step="any" min="-90" max="90" value="${escapeHtml(user.latitude)}"></label><label>Approximate longitude (optional)<input name="longitude" type="number" step="any" min="-180" max="180" value="${escapeHtml(user.longitude)}"></label></div><p class="muted small">Location is optional and rounded to two decimal places for privacy. Without coordinates we match by city. Donor coordinates are not shared with other users.</p><div class="actions"><button type="button" data-action="locate">Use my approximate location</button><button type="button" data-action="clear-location">Clear location</button></div><button class="primary">Save profile</button></form></div>`;
     }else if(tab==='activity'){
      const activity=await api('/me/activity');html=`<div class="panel table-wrap"><h2>My pledge activity</h2><p class="muted">Pledges are not proof of completed donations. Hospital records are authoritative.</p><table><thead><tr><th>Hospital</th><th>Blood group</th><th>My pledge</th><th>Request status</th><th>Updated</th><th>Action</th></tr></thead><tbody>${activity.map(r=>`<tr><td>${escapeHtml(r.hospital)}</td><td>${escapeHtml(r.blood_group)}</td><td>${escapeHtml(r.pledge_status)}</td><td>${escapeHtml(r.request_status)}</td><td>${escapeHtml(timeLabel(r.created_at))}</td><td>${r.request_status==='verified'&&r.pledge_status==='pledged'?`<button data-action="withdrawn" data-id="${r.id}">Withdraw</button>`:'—'}</td></tr>`).join('')}</tbody></table>${activity.length?'':'<p class="muted">No pledge activity yet.</p>'}</div>`;
    }else if(tab==='notifications'){
      const notes=await api('/notifications');html=`<div class="section-title"><h2>Notifications</h2><button data-action="read">Mark all read</button></div><div class="stack">${notes.map(n=>`<article class="panel notification ${n.is_read?'read':''}"><div class="dot"></div><div>${escapeHtml(n.message)}<div class="muted small">${escapeHtml(timeLabel(n.created_at))}</div></div></article>`).join('')||'<div class="empty">No notifications yet.</div>'}</div>`;
    }else if(tab==='resources'){
      const result=await api('/resources');html=`<div class="section-title"><h2>Public blood-donation resources</h2><button data-action="reload-resources">Refresh sources</button></div><div id="resource-results">${resourceCards(result)}</div>`;
     }else if(tab==='hospitals'){
      const hospitals=await api('/hospitals');html=`<div class="panel form-panel"><h2>Onboard a hospital</h2><p class="muted">Only add a hospital after verifying its authorization and the staff member's identity outside BloodBridge. This does not automatically verify a real institution.</p><form id="hospital-form"><label>Hospital name<input name="name" maxlength="120" required></label><div class="two-col"><label>City<input name="city" required></label><label>Public contact<input name="contact" required placeholder="Hospital phone or public email"></label></div><div class="two-col"><label>Hospital latitude<input name="latitude" type="number" min="-90" max="90" step="any" required></label><label>Hospital longitude<input name="longitude" type="number" min="-180" max="180" step="any" required></label></div><label>Authorization reference<input name="authorization_reference" minlength="3" maxlength="160" required placeholder="Internal authorization reference, not patient data"></label><label>Authorized staff name<input name="staff_name" required></label><label>Staff email<input name="email" type="email" required></label><label>Initial staff password<input name="password" type="password" minlength="12" required autocomplete="new-password"></label><label style="display:flex;align-items:center;gap:10px"><input name="confirmed" type="checkbox" required style="width:18px;min-height:18px"> I have independently confirmed the hospital and staff authorization.</label><button class="primary">Add participating hospital</button></form></div><div class="section-title"><h2>Participating hospitals</h2></div><div class="request-grid">${hospitals.map(hospitalCard).join('')||'<div class="empty">No hospitals onboarded.</div>'}</div>`;
    }else if(tab==='users'){
      const users=await api('/admin/users');html=`<div class="panel table-wrap"><h2>Account moderation</h2><table><thead><tr><th>Name</th><th>Role</th><th>City</th><th>Status</th><th>Action</th></tr></thead><tbody>${users.map(u=>`<tr><td>${escapeHtml(u.name)}</td><td>${escapeHtml(u.role)}</td><td>${escapeHtml(u.city)}</td><td>${u.active?'Active':'Disabled'}</td><td>${['donor','requester'].includes(u.role)?`<button data-action="moderate" data-id="${u.id}" data-active="${!u.active}">${u.active?'Disable':'Enable'}</button>`:'—'}</td></tr>`).join('')}</tbody></table></div>`;
    }else if(tab==='audit'){
      const events=await api('/admin/audit');html=`<div class="panel table-wrap"><h2>Audit log</h2><table><thead><tr><th>User</th><th>Action</th><th>Time</th></tr></thead><tbody>${events.map(e=>`<tr><td>${escapeHtml(e.name)}</td><td>${escapeHtml(e.action)}</td><td>${escapeHtml(timeLabel(e.created_at))}</td></tr>`).join('')}</tbody></table>${events.length?'':'<p class="muted">No activity yet.</p>'}</div>`;
    }
    if(current!==revision||activeTab!==tab)return;
    host.innerHTML=html;bindContent(host);
    if(activeTab==='explore')await setupHospitalMap(host);
    if(activeTab==='requests'){
      const filter=()=>{const term=$('#request-search').value.toLowerCase(),status=$('#request-status').value,group=$('#request-group').value;
        document.querySelectorAll('[data-request-card]').forEach(card=>{card.hidden=!(card.textContent.toLowerCase().includes(term)&&(!status||card.dataset.status===status)&&(!group||card.dataset.group===group));});
      };
      $('#request-search').oninput=filter;$('#request-status').onchange=filter;$('#request-group').onchange=filter;
    }
  }catch(error){if(current===revision){host.innerHTML='<div class="empty">Unable to load this section. Try Refresh.</div>';message(error.message,true);}}
}
function resourceCards(result){
  return `<p class="muted">Asynchronous web scraping · ${result.live_count} live page(s) · ${result.elapsed_seconds}s ${result.cached?'(cached original fetch)':''}. Official links are retained if scraping is unavailable.</p><div class="stack">${result.resources.map(r=>`<article class="panel resource"><span class="pill ${r.status==='live'?'verified':''}">${r.status==='live'?'Live scraped metadata':'Reference only'}</span><h3>${escapeHtml(r.title)}</h3><p class="small muted">${escapeHtml(r.note)}</p>${r.headings.length?`<ul>${r.headings.map(h=>`<li>${escapeHtml(h)}</li>`).join('')}</ul>`:''}<a href="${escapeHtml(r.url)}" target="_blank" rel="noopener noreferrer">Read on WHO website ↗</a></article>`).join('')}</div>`;
}
function bindContent(host){
  host.onsubmit=e=>{e.preventDefault();const data=formData(e.target);if(extraForm(e,data))return;if(e.target.id==='create-form'){data.hospital_id=Number(data.hospital_id);data.units=Number(data.units);action(e.submitter,async()=>{const r=await api('/requests','POST',data);tab='requests';return r;});}else if(e.target.id==='profile-form'){data.available=data.available==='true';data.last_donation=data.last_donation||null;for(const key of ['latitude','longitude'])data[key]=data[key]===''?null:Number(data[key]);action(e.submitter,()=>api('/me','PATCH',data));}else if(e.target.id==='hospital-form'){data.latitude=Number(data.latitude);data.longitude=Number(data.longitude);data.confirmed=data.confirmed==='on';action(e.submitter,()=>api('/admin/hospitals','POST',data));}};
  host.onclick=e=>{const map=e.target.closest('[data-map-lat]');if(map){showMap(map);return;}const button=e.target.closest('[data-action]');if(!button)return;if(extraAction(button))return;const id=button.dataset.id, name=button.dataset.action;
    if(name==='approve'||name==='reject'){
      formDialog(name==='approve'?'Approve blood request':'Reject blood request','<label>Hospital review note<textarea name="note" minlength="3" maxlength="300" required></textarea></label><label>Confirmed urgency<select name="urgency"><option>routine</option><option selected>urgent</option><option>critical</option></select></label>',d=>api(`/requests/${id}/verify`,'POST',{...d,decision:name}));
    }else if(name==='receive'){
      formDialog('Record other received units','<label>Units actually received<input name="units" type="number" min="1" max="10" required value="1"></label><p class="small muted">Record only units not already confirmed through a donation appointment.</p>',d=>api(`/requests/${id}/receive`,'POST',{units:Number(d.units)}));
    }else if(name==='cancel'){
      if(confirm('Cancel this request?'))action(button,()=>api(`/requests/${id}/cancel`,'POST'));
    }else if(name==='pledged'||name==='withdrawn')action(button,()=>api(`/requests/${id}/respond`,'POST',{decision:name}));
    else if(name==='reload-resources')render();
    else if(name==='clear-location'){const f=$('#profile-form');f.elements.latitude.value='';f.elements.longitude.value='';message('Location cleared. Save your profile to apply the change.');}
    else if(name==='locate'){if(!navigator.geolocation){message('Browser location is unavailable.',true);return;}button.disabled=true;navigator.geolocation.getCurrentPosition(position=>{button.disabled=false;const f=$('#profile-form');if(!f)return;f.elements.latitude.value=position.coords.latitude.toFixed(2);f.elements.longitude.value=position.coords.longitude.toFixed(2);message('Approximate location selected. Save your profile to apply it.');},()=>{button.disabled=false;message('Location unavailable or permission denied. You can use city matching instead.',true);},{enableHighAccuracy:false,timeout:10000,maximumAge:60000});}
    else if(name==='read')action(button,()=>api('/notifications/read','POST'));
    else if(name==='moderate')action(button,()=>api(`/admin/users/${id}`,'PATCH',{active:button.dataset.active==='true'}));
  };
}
setupLogin();
if(token)api('/me').then(result=>{user=result;dashboard();}).catch(()=>{token=null;sessionStorage.removeItem('bloodbridge-v3-token');});
