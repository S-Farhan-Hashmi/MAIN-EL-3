'use strict';
const query=new URLSearchParams(location.search),$=id=>document.getElementById(id);
let role=query.get('role')==='developer'?'developer':'farmer',register=query.get('mode')==='register';
const messages={
  invalid:'Username, password or selected role is incorrect.',
  exists:'That username is already in use.',
  format:'Use a username of 3–40 letters, numbers, dots, underscores or hyphens and a password of 10–128 characters.',
  created:'Account created. Sign in to continue.',
  limited:'Too many attempts. Wait a minute before trying again.',
  required:'Please sign in to continue.',
  forbidden:'Your account does not have access to that portal.',
  invite_unconfigured:'Developer registration is not enabled yet. Ask the project owner to configure the developer invitation code.',
  invite_invalid:'The developer invitation code is incorrect. Ask the project owner for the current code.'
};
function display(){
  document.querySelectorAll('[data-role]').forEach(b=>{const active=b.dataset.role===role;b.classList.toggle('active',active);b.setAttribute('aria-pressed',String(active));});
  const developerSignup=role==='developer'&&register,roleName=role==='developer'?'developer':'farmer';
  $('loginRole').value=role;$('registrationLink').hidden=false;
  $('loginForm').action=register?'/register':'/login';
  $('loginTitle').textContent=register?'Create a '+roleName+' account':'Sign in to your portal';
  $('loginSubtitle').textContent=role==='farmer'?'Access your area-based water screening and planning tools.':'Access the full model and GIS research dashboard.';
  $('loginSubmit').textContent=register?'Create account':'Sign in';
  $('password').autocomplete=register?'new-password':'current-password';
  $('toggleRegister').textContent=register?'Already have an account? Sign in':'Create a '+roleName+' account';
  $('developerInviteField').hidden=!developerSignup;
  $('developerInvite').disabled=!developerSignup;$('developerInvite').required=developerSignup;
  if(!developerSignup)$('developerInvite').value='';
  $('accessNote').textContent=role==='developer'?'Developer registration requires a private invitation code from the project owner. Existing developers can sign in as usual.':'Farmer accounts can register here. You can switch to the Developer portal above.';
}
document.querySelectorAll('[data-role]').forEach(b=>b.onclick=()=>{role=b.dataset.role;register=false;display()});
$('toggleRegister').onclick=()=>{register=!register;display()};display();
const message=$('loginMessage');
if(messages[query.get('message')]){message.hidden=false;message.textContent=messages[query.get('message')];message.classList.toggle('good',query.get('message')==='created');}
if(location.protocol==='file:'){message.hidden=false;message.textContent='Login requires the local portal server. Return to the project folder and run START_PORTALS.bat (Windows) or python portal_server.py.';$('loginSubmit').disabled=true;$('toggleRegister').disabled=true;}
