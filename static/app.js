const $=id=>document.getElementById(id);let user=null,restaurant=null;
function notice(message){$('notice').textContent=message;}
async function api(path,data){const response=await fetch('/api/'+path,{method:data?'POST':'GET',headers:data?{'Content-Type':'application/json','X-Requested-With':'TableWise'}:{},body:data?JSON.stringify(data):undefined});const result=await response.json();if(!response.ok)throw Error(result.error);return result;}
function action(fn){return async event=>{event?.preventDefault();try{await fn(event);}catch(error){notice(error.message);}};}
function element(tag,text,cls){const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;}
function button(text,fn){const b=element('button',text);b.onclick=action(fn);return b;}
function localTime(value){return new Date(value+'Z').toLocaleString();}
async function render(){
  const manager=user?.role==='manager';
  $('login').hidden=!!user;$('workspace').hidden=!user||manager;$('managerView').hidden=!user||!manager;$('hero').hidden=!!user&&manager;
  $('account').replaceChildren();
  if(!user){$('tableModal').hidden=true;return;}
  const identity=manager&&user.restaurant_name?`${user.name} · ${user.restaurant_name}`:`${user.name} · ${user.role}`;
  $('account').append(element('span',identity),button('Sign out',async()=>{await api('logout',{});user=null;notice('Signed out');render();}));
  if(manager)await loadManager();else await loadRestaurants();
}
async function loadManager(){
  const d=await api('dashboard');
  $('managerTitle').textContent=d.restaurant.name;
  const seats=d.tables.reduce((sum,table)=>sum+table.capacity,0);
  $('managerMeta').textContent=`${d.tables.length} dining tables · ${seats} seats · Managers: ${d.managers.join(', ')}`;
  $('tableModalSub').textContent=`New table for ${d.restaurant.name}.`;
  $('metrics').replaceChildren();
  for(const [label,value]of [['Upcoming bookings',d.bookings],['Expected guests (booked)',d.guests],['Flagged customers',d.flagged_customers],['Flagged proportion',`${Math.round(d.flagged_ratio*100)}%`]]){const box=element('div',undefined,'metric');box.append(element('span',label),element('strong',String(value)));$('metrics').append(box);}
  const select=$('filterTable'),selected=select.value;
  select.replaceChildren();const all=element('option','All tables');all.value='';select.append(all);
  for(const table of d.tables){const option=element('option',`${table.label} · ${table.capacity} seats`);option.value=table.id;select.append(option);}
  select.value=d.tables.some(table=>String(table.id)===selected)?selected:'';
  await loadManagerBookings();
}
async function loadManagerBookings(){
  const params=new URLSearchParams({scope:$('filterScope').value||'all',status:$('filterStatus').value,table_id:$('filterTable').value});
  const d=await api('reservations?'+params.toString());
  $('managerRows').replaceChildren();
  for(const r of d.reservations){
    const tr=element('tr');
    tr.append(element('td',localTime(r.start_at)),element('td',`${r.label} · ${r.capacity} seats`),element('td',String(r.party_size)));
    const status=element('td');status.append(element('span',r.status,'badge '+r.status));tr.append(status);
    const actions=element('td');
    if(r.status==='booked'){
      if(new Date(r.start_at+'Z')>new Date())actions.append(button('Cancel',()=>updateStatus(r.id,'cancelled')));
      if(new Date(r.start_at+'Z')<=new Date())actions.append(button('Attended',()=>updateStatus(r.id,'attended')));
      if(new Date(r.end_at+'Z')<=new Date())actions.append(button('No-show',()=>updateStatus(r.id,'no_show')));
    }
    tr.append(actions);$('managerRows').append(tr);
  }
  if(!d.reservations.length){const tr=element('tr');const td=element('td','No bookings match these filters.');td.colSpan=5;tr.append(td);$('managerRows').append(tr);}
  $('managerCount').textContent=`${d.reservations.length} booking${d.reservations.length===1?'':'s'}`;
}
async function updateStatus(id,status){
  try{await api('status',{id,status});notice('Reservation updated.');await loadManager();}
  catch(error){notice(error.message);await loadManagerBookings();}
}
$('managerFilters').onsubmit=event=>event.preventDefault();
for(const id of ['filterScope','filterStatus','filterTable'])$(id).onchange=action(loadManagerBookings);
$('filterReset').onclick=action(async()=>{$('filterScope').value='all';$('filterStatus').value='';$('filterTable').value='';await loadManagerBookings();});
let tableModalFocus=null;
function openTableModal(){$('tableLabel').value='';$('capacity').value=4;$('tableError').textContent='';tableModalFocus=document.activeElement;$('tableModal').hidden=false;$('tableLabel').focus();}
function closeTableModal(){$('tableModal').hidden=true;if(tableModalFocus)tableModalFocus.focus();}
$('addTableButton').onclick=openTableModal;$('cancelTable').onclick=closeTableModal;
$('tableModal').onclick=event=>{if(event.target===$('tableModal'))closeTableModal();};
document.addEventListener('keydown',event=>{if(event.key==='Escape'&&!$('tableModal').hidden)closeTableModal();});
$('tableForm').onsubmit=action(async()=>{
  const submit=$('submitTable');submit.disabled=true;
  try{await api('tables',{label:$('tableLabel').value.trim(),capacity:Number($('capacity').value)});notice('Dining table added.');closeTableModal();await loadManager();}
  catch(error){$('tableError').textContent=error.message;}
  finally{submit.disabled=false;}
});
async function loadRestaurants(){const d=await api('restaurants?q='+encodeURIComponent($('search').value));$('restaurants').replaceChildren();for(const r of d.restaurants){const card=element('article',undefined,'card');card.append(element('div','◈','art'));const body=element('div',undefined,'cardbody');body.append(element('span',r.cuisine,'tag'),element('h2',r.name),element('p',r.location));body.append(button('Explore availability →',async()=>{restaurant=r;$('bookingTitle').textContent=r.name+' · choose a table';$('booking').hidden=false;$('tables').replaceChildren();$('booking').scrollIntoView({behavior:'smooth'});}));card.append(body);$('restaurants').append(card);}if(!d.restaurants.length)$('restaurants').append(element('p','No matching restaurants.'));}
function details(){return {restaurant_id:restaurant.id,start_at:new Date($('time').value).toISOString(),party_size:Number($('party').value),duration:Number($('duration').value)};}
$('loginForm').onsubmit=action(async()=>{user=(await api('login',{email:$('email').value,password:$('password').value})).user;notice('Welcome, '+user.name);await render();});
$('availabilityForm').onsubmit=action(async()=>{const data=details();const d=await api('availability?'+new URLSearchParams(data));$('tables').replaceChildren();if(!d.tables.length)$('tables').append(element('p','No tables available. Try another time or restaurant.'));for(const t of d.tables){const b=button(`${t.label} · ${t.capacity} seats${user.role==='customer'?' · Reserve':''}`,async()=>{b.disabled=true;try{await api('reservations',{...data,table_id:t.id});notice('Reservation confirmed. See your reservation ledger.');$('tables').replaceChildren();}finally{b.disabled=false;}});if(user.role!=='customer')b.disabled=true;$('tables').append(b);}});
$('bookingsTab').onclick=action(async()=>{$('discover').hidden=true;$('bookings').hidden=false;await bookings();});$('discoverTab').onclick=()=>{$('discover').hidden=false;$('bookings').hidden=true;};
async function bookings(){const d=await api('reservations');$('reservationRows').replaceChildren();for(const r of d.reservations){const tr=element('tr');for(const value of [`${r.restaurant} / ${r.label}`,localTime(r.start_at),String(r.party_size)])tr.append(element('td',value));const status=element('td');status.append(element('span',r.status,'badge '+r.status));tr.append(status);const actions=element('td');if(r.status==='booked'){const update=async s=>{await api('status',{id:r.id,status:s});notice('Reservation updated.');await bookings();};if(new Date(r.start_at+'Z')>new Date())actions.append(button('Cancel',()=>update('cancelled')));}tr.append(actions);$('reservationRows').append(tr);}if(!d.reservations.length){const tr=element('tr');const td=element('td','No reservations yet. Find your next table in Discover.');td.colSpan=5;tr.append(td);$('reservationRows').append(tr);}}
let timer;$('search').oninput=()=>{clearTimeout(timer);timer=setTimeout(action(loadRestaurants),250);};
for(const id of ['time','party','duration'])$(id).onchange=()=>$('tables').replaceChildren();
const next=new Date(Date.now()+86400000);next.setMinutes(0);$('time').value=new Date(next-next.getTimezoneOffset()*60000).toISOString().slice(0,16);
action(async()=>{user=(await api('me')).user;await render();})();
