'use strict';
// Version 3 view helpers. API transport, escaping and action handling live in app.js.
let liveSocket=null, reconnectTimer=null, mapCleanup=null, preferredHospital=null;
let lastNotice=null, googlePromise=null;
let notifyGeneration=0, notificationStarting=false, pollTimer=null, polling=false;

function empty(text){return '<div class="empty">'+escapeHtml(text)+'</div>';}
function statusPill(value){return '<span class="pill '+escapeHtml(value)+'">'+escapeHtml(value)+'</span>';}
function dataTable(head,rows){return '<div class="table-wrap"><table><thead><tr>'+head.map(h=>'<th>'+escapeHtml(h)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(cell=>'<td>'+cell+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';}
function buttonFor(name,id,label,extra=''){return '<button data-action="'+name+'" data-id="'+Number(id)+'" '+extra+'>'+escapeHtml(label)+'</button>';}

function displayNotificationCounts(data){
  const badge=$('#notification-count');
  if(badge){badge.textContent=data.unread;badge.hidden=!data.unread;}
  if(lastNotice!==null&&data.latest>lastNotice){
    if(tab==='notifications')render();
    else {
      const host=$('#live-toast');if(host){host.hidden=false;host.textContent='New notification — open Notifications to view.';}
    }
  }
  lastNotice=data.latest;
}

function pollNotifications(generation){
  if(generation!==notifyGeneration||!token)return;
  polling=true;
  const dot=$('#live-status');
  async function tick(){
    if(generation!==notifyGeneration||!token)return;
    try{
      const data=await api('/notifications/pulse');
      if(generation!==notifyGeneration||!token)return;
      displayNotificationCounts(data);
      if(dot)dot.textContent='Notifications update automatically (~15 seconds)';
    }catch{
      if(dot)dot.textContent='Live updates unavailable · retrying';
    }
    if(generation===notifyGeneration&&token)pollTimer=setTimeout(tick,15000);
  }
  tick();
}

async function startNotifications(){
  if(liveSocket||polling||notificationStarting||!token)return;
  notificationStarting=true;
  const generation=notifyGeneration;
  let health;
  try{health=await api('/health');}catch{}
  if(generation!==notifyGeneration||!token)return;
  notificationStarting=false;
  // Hosted functions are request-driven. Polling keeps updates automatic
  // without maintaining a billable long-lived function invocation.
  if(health?.notification_transport==='poll'){pollNotifications(generation);return;}
  const dot=$('#live-status');
  const socket=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/ws/notifications');
  liveSocket=socket;
  socket.onopen=()=>{socket.send(JSON.stringify({token}));if(dot)dot.textContent='Live updates connected';};
  socket.onmessage=event=>{
    let data;try{data=JSON.parse(event.data);}catch{return;}
    if(data.type==='notifications')displayNotificationCounts(data);
  };
  socket.onclose=event=>{
    if(liveSocket!==socket)return;
    liveSocket=null;if(dot)dot.textContent='Live updates offline · Refresh available';
    if(event.code!==1008&&token)reconnectTimer=setTimeout(startNotifications,5000);
  };
  socket.onerror=()=>{if(dot)dot.textContent='Live updates reconnecting…';};
}
function stopNotifications(){
  notifyGeneration++;notificationStarting=false;polling=false;
  clearTimeout(reconnectTimer);clearTimeout(pollTimer);pollTimer=null;
  const socket=liveSocket;liveSocket=null;if(socket)socket.close();
}
function closeMapView(){if(mapCleanup){mapCleanup();mapCleanup=null;}}
function openTab(name){tab=name;$('#message').className='';$('#message').textContent='';if($('#live-toast'))$('#live-toast').hidden=true;render();}

function loadGoogleMaps(key){
  if(window.google?.maps?.importLibrary)return Promise.resolve();
  if(googlePromise)return googlePromise;
  googlePromise=new Promise((resolve,reject)=>{
    const timeout=setTimeout(()=>{reject(new Error('Google Maps load timed out'));},12000);
    window.bbGoogleReady=()=>{clearTimeout(timeout);resolve();};
    window.gm_authFailure=()=>{clearTimeout(timeout);reject(new Error('Google Maps authorization failed'));};
    const script=document.createElement('script');
    script.src='https://maps.googleapis.com/maps/api/js?key='+encodeURIComponent(key)+'&callback=bbGoogleReady&loading=async&v=weekly';
    script.async=true;script.onerror=()=>{clearTimeout(timeout);reject(new Error('Google Maps unavailable'));};
    document.head.appendChild(script);
  });
  return googlePromise;
}
function straightDistance(a,b){
  const rad=x=>x*Math.PI/180;
  const h=Math.sin(rad(b.lat-a.lat)/2)**2+Math.cos(rad(a.lat))*Math.cos(rad(b.lat))*Math.sin(rad(b.lng-a.lng)/2)**2;
  return 6371*2*Math.asin(Math.sqrt(Math.min(1,Math.max(0,h))));
}

async function setupHospitalMap(host){
  const list=host.querySelector('#hospital-map-list'), canvas=host.querySelector('#hospital-map-canvas');
  const search=host.querySelector('#hospital-search'), locationText=host.querySelector('#map-location-status');
  const hospitals=await api('/hospitals');
  if(!host.isConnected||tab!=='explore')return;
  const cfg=await api('/map-config');
  if(tab!=='explore')return;
  let selected=hospitals[0]||null, currentLocation=null, watchId=null, alive=true, map=null, markers=[], myMarker=null, lastShare=0;
  const routeBox=host.querySelector('#route-result'), share=host.querySelector('#share-live'), live=host.querySelector('#start-live');
  mapCleanup=()=>{alive=false;if(watchId!==null)navigator.geolocation.clearWatch(watchId);watchId=null;markers.forEach(m=>m.map=null);if(myMarker)myMarker.map=null;};
  function osm(){
    canvas.replaceChildren();
    if(!selected){canvas.textContent='No participating hospitals to map.';return;}
    const frame=document.createElement('iframe');frame.className='map-frame map-large';frame.title='Selected hospital OpenStreetMap';frame.referrerPolicy='no-referrer';
    const lat=selected.latitude,lon=selected.longitude;
    frame.src='https://www.openstreetmap.org/export/embed.html?bbox='+encodeURIComponent([lon-.025,lat-.015,lon+.025,lat+.015].join(','))+'&layer=mapnik&marker='+encodeURIComponent([lat,lon].join(','));
    canvas.append(frame);
  }
  function showSelected(){
    routeBox.textContent=cfg.routes_enabled?'':'Road estimates require a configured Routes API key. External directions remain available.';
    if(!selected){host.querySelector('#selected-hospital').textContent='No participating hospitals';host.querySelector('#choose-hospital').disabled=true;osm();return;}
    host.querySelector('#selected-hospital').textContent=selected.name+' · '+selected.city;
    host.querySelector('#route-button').disabled=!currentLocation||!cfg.routes_enabled;
    const directions=host.querySelector('#directions-link');directions.hidden=false;
    directions.href='https://www.google.com/maps/dir/?api=1&destination='+encodeURIComponent(selected.latitude+','+selected.longitude);
    if(map){map.panTo({lat:selected.latitude,lng:selected.longitude});map.setZoom(15);}
    else osm();
  }
  function updateList(){
    const q=search.value.toLowerCase().trim();
    const shown=hospitals.filter(h=>(h.name+' '+h.city).toLowerCase().includes(q));
    if(currentLocation)shown.sort((a,b)=>straightDistance(currentLocation,{lat:a.latitude,lng:a.longitude})-straightDistance(currentLocation,{lat:b.latitude,lng:b.longitude}));
    list.innerHTML=shown.map(h=>'<article class="hospital-result '+(h.id===selected?.id?'selected':'')+'"><button class="hospital-name" data-pick="'+h.id+'">'+escapeHtml(h.name)+'</button><p>'+escapeHtml(h.city)+' · '+escapeHtml(h.contact)+'</p>'+(currentLocation?'<small>'+straightDistance(currentLocation,{lat:h.latitude,lng:h.longitude}).toFixed(1)+' km straight-line</small>':'')+'</article>').join('')||empty('No hospitals match your search.');
  }
  list.onclick=e=>{const b=e.target.closest('[data-pick]');if(b){selected=hospitals.find(h=>h.id===Number(b.dataset.pick));showSelected();updateList();}};
  search.oninput=updateList;
  host.querySelector('#choose-hospital').hidden=user.role!=='requester';
  host.querySelector('#choose-hospital').onclick=()=>{if(selected){preferredHospital=selected.id;openTab('create');}};
  host.querySelector('#route-button').onclick=async e=>{
    if(!selected||!currentLocation)return;
    const button=e.currentTarget;button.disabled=true;routeBox.textContent='Requesting road distance from Google…';
    try {const r=await api('/route','POST',{hospital_id:selected.id,latitude:currentLocation.lat,longitude:currentLocation.lng});
      routeBox.textContent=r.distance_km+' km by road · about '+r.minutes+' min (traffic not included). Google Routes estimate.';
    }catch(error){routeBox.textContent=error.message;}finally{button.disabled=false;}
  };
  if(share)share.hidden=user.role!=='donor';
  live.onclick=()=>{
    if(watchId!==null){navigator.geolocation.clearWatch(watchId);watchId=null;live.textContent='Start live location';locationText.textContent='Tracking paused. Last position stays in this view.';return;}
    if(!navigator.geolocation){locationText.textContent='Geolocation unavailable; search by city instead.';return;}
    live.textContent='Stop live location';
    locationText.textContent='Waiting for location permission…';
    watchId=navigator.geolocation.watchPosition(async p=>{
      if(!alive)return;
      currentLocation={lat:p.coords.latitude,lng:p.coords.longitude};
      locationText.textContent='Location active · '+new Date().toLocaleTimeString()+' · exact position is not stored in BloodBridge. Explicit route requests send your position to Google.';
      if(myMarker)myMarker.position=currentLocation;
      else if(map&&window.bbAdvancedMarker)myMarker=new window.bbAdvancedMarker({map,position:currentLocation,title:'Your current location'});
      host.querySelector('#route-button').disabled=!selected||!cfg.routes_enabled;
      updateList();
      if(user.role==='donor'&&share?.querySelector('input').checked&&Date.now()-lastShare>=30000){
        lastShare=Date.now();
        try{await api('/me/location','PATCH',{latitude:Number(currentLocation.lat.toFixed(2)),longitude:Number(currentLocation.lng.toFixed(2))});if(alive)locationText.textContent+=' Approximate matching location saved.';}
        catch(error){if(alive)locationText.textContent+=' '+error.message;}
      }
    },err=>{if(!alive)return;locationText.textContent='Location was denied or unavailable. You may still search hospitals.';if(err.code===1&&watchId!==null){navigator.geolocation.clearWatch(watchId);watchId=null;live.textContent='Start live location';}},{enableHighAccuracy:false,maximumAge:10000,timeout:15000});
  };
  host.querySelector('#forget-location').onclick=async()=>{
    if(watchId!==null)navigator.geolocation.clearWatch(watchId);watchId=null;currentLocation=null;if(myMarker){myMarker.map=null;myMarker=null;}
    live.textContent='Start live location';if(share)share.querySelector('input').checked=false;
    if(user.role==='donor'){try{await api('/me/location','PATCH',{latitude:null,longitude:null});}catch(error){message(error.message,true);}}
    locationText.textContent='Location cleared.';host.querySelector('#route-button').disabled=true;updateList();
  };
  if(share)share.querySelector('input').onchange=()=>{lastShare=0;};
  updateList();showSelected();
  if(cfg.browser_key&&hospitals.length){
    host.querySelector('#map-provider').textContent='Connecting to Google Maps…';
    try{
      await loadGoogleMaps(cfg.browser_key);
      const {Map}=await google.maps.importLibrary('maps');const {AdvancedMarkerElement}=await google.maps.importLibrary('marker');
      if(!alive)return;
      window.bbAdvancedMarker=AdvancedMarkerElement;
      canvas.replaceChildren();map=new Map(canvas,{center:{lat:selected.latitude,lng:selected.longitude},zoom:12,mapId:cfg.map_id});
      markers=hospitals.map(h=>{const marker=new AdvancedMarkerElement({map,position:{lat:h.latitude,lng:h.longitude},title:h.name});marker.addListener('click',()=>{selected=h;showSelected();updateList();});return marker;});
      window.gm_authFailure=()=>{if(alive){map=null;host.querySelector('#map-provider').textContent='Google authorization failed · OpenStreetMap fallback';osm();}};
      if(currentLocation)myMarker=new AdvancedMarkerElement({map,position:currentLocation,title:'Your current location'});
      host.querySelector('#map-provider').textContent='Google Maps · hospital markers';
    }catch(err){if(alive){map=null;host.querySelector('#map-provider').textContent='Google Maps unavailable · OpenStreetMap fallback';osm();}}
  }
  if(!cfg.routes_enabled)routeBox.textContent='Road estimates require a configured Routes API key. External directions and straight-line distance remain available.';
}

function exploreView(){
  return '<div class="section-title"><h2>Find participating hospitals</h2></div><div class="panel map-toolbar"><div><strong>Location tools</strong><p id="map-location-status" class="small muted">Share location only when you choose.</p></div><div class="actions"><button id="start-live" class="primary">Start live location</button><button id="forget-location">Stop and clear location</button></div><label id="share-live" class="check-line"><input type="checkbox"> Save approximate donor location every 30 seconds while tracking</label></div><div class="map-layout"><section class="panel map-sidebar"><label>Search hospitals<input id="hospital-search" placeholder="Name or city"></label><div id="hospital-map-list" class="hospital-results"></div></section><section class="panel map-panel"><div class="map-panel-head"><strong id="selected-hospital">Select a hospital</strong><span class="small muted" id="map-provider">OpenStreetMap · selected hospital</span></div><div id="hospital-map-canvas" class="hospital-map-canvas"></div><div class="actions"><button class="primary" id="choose-hospital">Request blood here</button><button id="route-button" disabled>Estimate road distance</button><a class="button secondary" id="directions-link" target="_blank" rel="noopener" hidden>Open directions ↗</a></div><p id="route-result" class="muted small" role="status"></p></section></div>';
}

async function inventoryView(){
  const summary=await api('/inventory');
  let html='<div class="section-title"><h2>Blood bank inventory</h2></div><p class="muted small">Hospital-reported, unexpired stock only. Contact the facility to confirm availability; this is not a reservation or clinical match.</p>';
  html+='<div class="request-grid">'+(summary.map(r=>'<article class="panel stock-card"><span class="blood">'+escapeHtml(r.blood_group)+'</span><div><h3>'+escapeHtml(r.hospital)+'</h3><p class="muted small">'+escapeHtml(r.city)+'</p><strong class="stock-number">'+Number(r.units)+'</strong> <span class="muted">reported units</span><p class="small muted">Updated '+escapeHtml(timeLabel(r.last_updated))+'</p></div></article>').join('')||empty('No unexpired positive stock has been reported.'))+'</div>';
  if(user.role==='hospital'){
    const batches=await api('/inventory/batches');
    html+='<div class="panel form-panel section-space"><h2>Add hospital stock batch</h2><form id="stock-form"><div class="two-col"><label>Blood group<select name="blood_group">'+groupOptions('O+')+'</select></label><label>Batch reference<input name="batch_ref" required maxlength="60"></label></div><div class="two-col"><label>Reported units<input name="units" type="number" min="0" max="500" value="1" required></label><label>Hospital-assigned expiry date<input name="expires_on" type="date" required></label></div><button class="primary">Add stock batch</button></form></div><section class="panel section-space"><h2>Manage my batches</h2>'+dataTable(['Reference','Group','Units','Expiry','Action'],batches.map(r=>[escapeHtml(r.batch_ref),escapeHtml(r.blood_group),Number(r.units),escapeHtml(r.expires_on),buttonFor('stock-update',r.id,'Update units','data-units="'+Number(r.units)+'"')]))+'</section>';
  }
  return html;
}

async function appointmentsView(){
  const appointments=await api('/appointments');
  const cards=appointments.map(a=>{
    let buttons='';
    if(a.status==='pending'&&user.role==='hospital')buttons+=buttonFor('appointment-approve',a.id,'Approve')+buttonFor('appointment-reject',a.id,'Reject');
    if(['pending','approved'].includes(a.status))buttons+=buttonFor('appointment-cancel',a.id,'Cancel');
    if(user.role==='hospital'&&a.status==='approved')buttons+=buttonFor('appointment-complete',a.id,'Confirm collection');
    buttons+=buttonFor('appointment-chat',a.id,'Messages','data-open="'+(['pending','approved'].includes(a.status))+'"');
    return '<article class="panel request-card"><div class="request-top"><span class="blood">'+escapeHtml(a.blood_group)+'</span>'+statusPill(a.status)+'</div><h3>'+escapeHtml(a.hospital)+'</h3><p class="small muted">Request #'+a.request_id+' · Appointment #'+a.id+'</p><p><strong>'+escapeHtml(timeLabel(a.scheduled_at))+'</strong></p>'+(user.role==='hospital'?'<p>Volunteer: '+escapeHtml(a.donor_name)+'</p>':'')+'<div class="actions">'+buttons+'</div></article>';
  });
  return '<div class="section-title"><h2>Donation appointments</h2></div><p class="muted">Schedule and review appointments. A completed donation is recorded only after actual collection and screening by authorized hospital staff.</p><div class="request-grid">'+(cards.join('')||empty('No appointments yet. Donors can book from an active pledged request.'))+'</div><section id="chat-panel"></section>';
}
async function donationView(){
  const rows=await api('/donations');
  return '<div class="stat-grid">'+stat(rows.length,'Confirmed collections')+stat(rows.reduce((s,r)=>s+r.units,0),'Recorded units')+'</div><section class="panel"><h2>Hospital-confirmed donation history</h2><p class="muted small">These records are separate from pledges and are created only by hospital staff.</p>'+dataTable(['Hospital','Group','Units','Confirmed date','Request'],rows.map(r=>[escapeHtml(r.hospital),escapeHtml(r.blood_group),Number(r.units),escapeHtml(timeLabel(r.confirmed_at)),'#'+r.request_id]))+(rows.length?'':empty('No confirmed donations yet.'))+'</section>';
}
async function analyticsView(){
  const a=await api('/admin/analytics');
  function bars(rows,key){return rows.map(r=>'<div class="bar-row"><strong>'+escapeHtml(r[key])+'</strong><div class="bar-track"><i style="width:'+100*r.total/Math.max(1,...rows.map(x=>x.total))+'%"></i></div><span>'+Number(r.total)+'</span></div>').join('')||empty('No requests yet.');}
  return '<div class="stat-grid analytics-stats">'+stat(a.donors,'Active donors')+stat(a.available,'Available donors')+stat(a.hospitals,'Hospitals')+stat(a.requests,'Total requests')+stat(a.fulfilled,'Fulfilled requests')+stat(a.donations,'Confirmed collections')+'</div><div class="analytics-grid"><section class="panel"><h2>Demand by blood group</h2>'+bars(a.by_group,'blood_group')+'</section><section class="panel"><h2>Request status</h2>'+bars(a.by_status,'status')+'</section></div><section class="panel section-space"><h2>Review queue</h2><p>'+a.open_reports+' open report(s)</p><button data-action="go-reports">Review reports</button></section>';
}
async function reportsView(){
  const rows=await api('/admin/reports');
  return '<section class="panel"><h2>Reported requests</h2><p class="muted">Reports require manual review; they do not automatically invalidate a request.</p>'+dataTable(['Request','Reason','Status','Date','Action'],rows.map(r=>['#'+r.request_id,escapeHtml(r.reason),statusPill(r.status),escapeHtml(timeLabel(r.created_at)),r.status==='open'?buttonFor('report-resolve',r.id,'Mark reviewed'):'—']))+'</section>';
}
function settingsView(){return '<section class="panel form-panel"><h2>Account security</h2><p>Changing your password revokes all active sessions.</p><form id="password-form"><label>Current password<input name="current_password" type="password" autocomplete="current-password" required></label><label>New password<input name="new_password" type="password" autocomplete="new-password" minlength="12" required></label><button class="primary">Change password and sign out</button></form></section>'+(['donor','requester'].includes(user.role)?'<section class="panel form-panel section-space"><h2>Deactivate my account</h2><p class="muted">Close open requests and withdraw active pledges first. Deactivation clears your location and signs you out; existing transaction records are retained.</p><form id="deactivate-form"><label>Password<input name="password" type="password" required autocomplete="current-password"></label><label class="check-line"><input name="confirmed" type="checkbox" required> I understand and want to deactivate this account.</label><button class="danger">Deactivate account</button></form></section>':'');}

function formDialog(title,fields,onSubmit){
  const dialog=document.createElement('dialog');dialog.className='edit-dialog';
  dialog.innerHTML='<form><div class="dialog-head"><h2>'+escapeHtml(title)+'</h2><button type="button" data-close aria-label="Close">×</button></div>'+fields+'<div class="dialog-error" role="alert"></div><div class="dialog-actions"><button type="button" data-close>Cancel</button><button class="primary" type="submit">Confirm</button></div></form>';
  document.body.append(dialog);dialog.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>dialog.close());
  dialog.onclose=()=>dialog.remove();
  dialog.querySelector('form').onsubmit=async e=>{e.preventDefault();e.submitter.disabled=true;try{const r=await onSubmit(formData(e.target));dialog.close();if(r?.message)message(r.message);await render();}catch(error){dialog.querySelector('.dialog-error').textContent=error.message;e.submitter.disabled=false;}};
  dialog.showModal();
}
async function openChat(id,open){
  const host=$('#chat-panel');if(!host)return;
  const rows=await api('/appointments/'+id+'/messages');
  if(!host.isConnected)return;
  host.innerHTML='<section class="panel section-space"><div class="section-title"><h2>Appointment #'+id+' messages</h2><button data-action="appointment-chat" data-id="'+id+'" data-open="'+open+'">Refresh conversation</button></div><div class="chat-list">'+(rows.map(r=>'<div class="chat-bubble '+(r.sender_id===user.id?'own':'')+'"><strong>'+escapeHtml(r.sender)+'</strong><p>'+escapeHtml(r.body)+'</p><small>'+escapeHtml(timeLabel(r.created_at))+'</small></div>').join('')||empty('No messages yet.'))+'</div>'+(open?'<form id="chat-form" data-id="'+id+'"><label>Message<textarea name="body" maxlength="700" required placeholder="Coordinate the appointment. Do not include medical or patient information."></textarea></label><button class="primary">Send message</button></form>':'<p class="muted">This conversation is closed.</p>')+'</section>';
  host.scrollIntoView({behavior:'smooth',block:'nearest'});
}
function extraForm(event,data){
  const id=event.target.id;
  if(id==='stock-form'){data.units=Number(data.units);action(event.submitter,()=>api('/inventory/batches','POST',data));return true;}
  if(id==='deactivate-form'){data.confirmed=data.confirmed==='on';action(event.submitter,async()=>{await api('/me/deactivate','POST',data);stopNotifications();sessionStorage.removeItem('bloodbridge-v3-token');location.reload();},false);return true;}
  if(id==='password-form'){action(event.submitter,async()=>{await api('/password/change','POST',data);stopNotifications();sessionStorage.removeItem('bloodbridge-v3-token');location.reload();},false);return true;}
  if(id==='chat-form'){const appointment=Number(event.target.dataset.id);action(event.submitter,async()=>{const r=await api('/appointments/'+appointment+'/messages','POST',data);await openChat(appointment,true);return r;},false);return true;}
  return false;
}
function extraAction(button){
  const name=button.dataset.action,id=Number(button.dataset.id);
  if(name==='go-reports'){openTab('reports');return true;}
  if(name==='book-appointment'){formDialog('Request donation appointment','<label>Preferred date and time<input type="datetime-local" name="scheduled_at" required></label><p class="small muted">Choose a future time before the blood request expires. The hospital must confirm.</p>',d=>api('/appointments','POST',{request_id:id,scheduled_at:new Date(d.scheduled_at).toISOString()}));return true;}
  if(name==='stock-update'){formDialog('Update reported stock','<label>Remaining units<input type="number" name="units" min="0" max="500" value="'+Number(button.dataset.units)+'" required></label>',d=>api('/inventory/batches/'+id,'PATCH',{units:Number(d.units)}));return true;}
  if(['appointment-approve','appointment-reject','appointment-cancel'].includes(name)){action(button,()=>api('/appointments/'+id+'/review','POST',{decision:name.split('-')[1]}));return true;}
  if(name==='appointment-complete'){formDialog('Confirm actual collection','<label>Units actually collected<input type="number" name="units" min="1" max="10" value="1" required></label><label class="check-line"><input type="checkbox" name="screened" required> Authorized staff have completed screening and confirmed actual collection.</label><p class="small muted">Do not also enter these same units as other receipts.</p>',d=>api('/appointments/'+id+'/complete','POST',{units:Number(d.units),screened_and_collected:d.screened==='on'}));return true;}
  if(name==='appointment-chat'){action(button,()=>openChat(id,button.dataset.open==='true'),false);return true;}
  if(name==='report-request'){formDialog('Report request #'+id,'<label>Reason<textarea name="reason" minlength="5" maxlength="300" required></textarea></label>',d=>api('/reports','POST',{request_id:id,reason:d.reason}));return true;}
  if(name==='report-resolve'){action(button,()=>api('/admin/reports/'+id+'/resolve','POST'));return true;}
  return false;
}
