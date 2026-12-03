const $ = id => document.getElementById(id);
const labels = ['Approach object','Lower to object','Grasp object','Lift object','Travel above target','Lower into target','Release object','Retreat'];
let project, plan = null, activeStep = -1, animation = 0, playing = false, revision = 0, toastTimer;
const svgPoint = ([x,y,z=0]) => [330 + 950*x - 800*y, 385 - 300*x - 360*y - 1500*z];
const xy = p => svgPoint(p).map(n => n.toFixed(1)).join(',');
const poly = pts => pts.map(xy).join(' ');
const lerp = (a,b,t) => a.map((v,i) => v+(b[i]-v)*t);

async function api(path, options={}) {
  const response = await fetch(path, {headers:{'Content-Type':'application/json'}, ...options});
  const data = await response.json();
  if (!response.ok) {
    const detail = data.detail;
    throw new Error(typeof detail==='string' ? detail : Array.isArray(detail) ? detail.map(d=>d.msg).join('; ') : 'The request could not finish.');
  }
  return data;
}
function showError(message) {
  $('error').textContent = message;
  $('error').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(()=>{$('error').hidden=true;}, 9000);
}
function readProject() {
  const number = id => Number($(id).value);
  return {task:$('task').value.trim(),pick:{x:number('pick-x')/1000,y:number('pick-y')/1000},
    place:{x:number('place-x')/1000,y:number('place-y')/1000},
    grip_height:number('grip-height')/1000,clearance:number('clearance')/1000,yaw_deg:number('yaw')};
}
function fillProject(p) {
  $('task').value=p.task;
  for (const [id,value] of Object.entries({'pick-x':p.pick.x*1000,'pick-y':p.pick.y*1000,'place-x':p.place.x*1000,'place-y':p.place.y*1000,'grip-height':p.grip_height*1000,'clearance':p.clearance*1000,'yaw':p.yaw_deg})) $(id).value=Math.round(value);
  $('yaw-value').textContent=p.yaw_deg+'°';
}
function drawGrid() {
  let html=`<polygon points="${poly([[0,-.14,0],[.28,-.14,0],[.28,.14,0],[0,.14,0]])}" fill="#0c1828" stroke="#34506a" stroke-width="1.3"/>`;
  for(let x=0;x<=.28001;x+=.04) html+=`<polyline points="${poly([[x,-.14,0],[x,.14,0]])}" fill="none" stroke="#25364b"/>`;
  for(let y=-.12;y<=.12001;y+=.04) html+=`<polyline points="${poly([[0,y,0],[.28,y,0]])}" fill="none" stroke="#25364b"/>`;
  html+='<ellipse cx="330" cy="385" rx="33" ry="14" fill="#223952" stroke="#54718a" stroke-width="2"/><ellipse cx="330" cy="381" rx="25" ry="10" fill="#3a5670"/>';
  let [x,y]=svgPoint([.27,-.15,0]);html+=`<text x="${x-42}" y="${y+24}">X · forward</text>`;
  [x,y]=svgPoint([0,.14,0]);html+=`<text x="${x-36}" y="${y-15}">Y · left</text>`;
  html+='<text x="291" y="420">BASE</text>';
  $('grid').innerHTML=html;
}
function cube(center, height=.036) {
  const [x,y,z]=center,s=.014;
  const a=[x-s,y-s,z],b=[x+s,y-s,z],c=[x+s,y+s,z],d=[x-s,y+s,z];
  const top=p=>[p[0],p[1],p[2]+height];
  return `<polygon points="${poly([a,b,top(b),top(a)])}" fill="#b9693f" stroke="#ffc18e" stroke-width=".6"/><polygon points="${poly([a,d,top(d),top(a)])}" fill="#df8b52" stroke="#ffc18e" stroke-width=".6"/><polygon points="${poly([top(a),top(b),top(c),top(d)])}" fill="#ffb36e" stroke="#ffe0bd" stroke-width=".8"/>`;
}
function drawMarkers(carried=null) {
  if(!project || ![project.pick.x,project.pick.y,project.place.x,project.place.y].every(Number.isFinite)) return;
  const p=project.pick,q=project.place,s=.026;
  let html=`<polygon points="${poly([[q.x-s,q.y-s,0],[q.x+s,q.y-s,0],[q.x+s,q.y+s,0],[q.x-s,q.y+s,0]])}" fill="#73e8c11a" stroke="#73e8c1" stroke-width="2" stroke-dasharray="5 4"/>`;
  let object=carried;
  if(!object) object=[p.x,p.y,0];
  html+=cube(object);
  let [x,y]=svgPoint([p.x,p.y,0]);
  html+=`<text class="marker-label" x="${x-23}" y="${y+29}" style="fill:#ffb36e">OBJECT</text>`;
  [x,y]=svgPoint([q.x,q.y,0]);
  html+=`<text class="marker-label" x="${x-21}" y="${y+30}" style="fill:#73e8c1">TARGET</text>`;
  $('markers').innerHTML=html;
}
function drawTrajectory() {
  if(!plan){$('trajectory').innerHTML='';return;}
  let html=`<polyline points="${poly(plan.steps.map(s=>s.position))}" fill="none" stroke="#96d7cc" stroke-width="1.5" opacity=".55" stroke-dasharray="6 7"/>`;
  const seen=new Set();
  plan.steps.forEach((s,i)=>{
    const key=s.position.join();if(seen.has(key))return;seen.add(key);
    const [x,y]=svgPoint(s.position), ok=s.reachable&&s.collision_free;
    html+=`<circle cx="${x}" cy="${y}" r="${i===activeStep?6:3.5}" fill="${ok?'#73e8c1':'#ffb36e'}"/>`;
  });
  $('trajectory').innerHTML=html;
}
function drawArm(points) {
  if(!points){$('robot').innerHTML='';return;}
  let html=`<polyline points="${poly(points)}" fill="none" stroke="#08131f" stroke-width="16" stroke-linecap="round" stroke-linejoin="round"/><polyline points="${poly(points)}" fill="none" stroke="#92cdd7" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"/>`;
  points.slice(1,-1).forEach(p=>{const [x,y]=svgPoint(p);html+=`<circle class="joint" cx="${x}" cy="${y}" r="7"/>`;});
  const [x,y]=svgPoint(points[points.length-1]);
  html+=`<circle cx="${x}" cy="${y}" r="15" fill="#73e8c1" opacity=".15"/><path d="M${x-8} ${y-8}v14h5m14-14v14h-5" fill="none" stroke="#73e8c1" stroke-width="3" stroke-linecap="round"/>`;
  $('robot').innerHTML=html;
}
function renderSequence() {
  const list=$('sequence');list.replaceChildren();
  labels.forEach((label,i)=>{
    const s=plan?.steps[i], li=document.createElement('li');
    if(i===activeStep)li.className='active';
    const number=document.createElement('span');number.className='step-number';number.textContent=i+1;
    const info=document.createElement('span');info.className='step-info';
    const title=document.createElement('span');title.className='step-label';title.textContent=label;info.append(title);
    const detail=document.createElement('span');detail.className='step-detail';
    if(s){detail.textContent=s.position.map(v=>Math.round(v*1000)).join(' / ')+' mm · '+(!s.reachable?'outside model reach':!s.collision_free?'model collision':'waypoint solved');if(!s.reachable||!s.collision_free)detail.classList.add('problem');}
    else detail.textContent=['Above the object','Keep the jaws aligned','Close the jaws','Lift before moving sideways','Stay above the surface','Lower with control','Open the jaws','Return to a clear pose'][i];
    info.append(detail);li.append(number,info);list.append(li);
  });
}
function selectStep(index) {
  activeStep=index;renderSequence();drawTrajectory();
  if(plan){
    const s=plan.steps[index];
    $('stage-title').textContent=s.label;
    $('scene-note').textContent=`Preview ${index+1} of ${plan.steps.length} · jaws ${s.gripper}`;
    $('model-detail').textContent=`Position residual: ${s.position_error_mm} mm. Model joint angles: ${s.joint_angles_deg.map(v=>v+'°').join(', ')}.`;
  }
}
function stopAnimation() {
  cancelAnimationFrame(animation);playing=false;$('play-button').textContent='Play rehearsal';
}
function invalidate() {
  revision++;stopAnimation();plan=null;activeStep=-1;
  $('play-button').disabled=true;$('plan-status').className='';$('plan-status').textContent='Preview the updated settings';
  $('stage-title').textContent='Set up your first move';$('scene-note').textContent='Settings changed. Preview the model again.';
  $('save-message').textContent='Unsaved changes';$('model-detail').textContent='Preview the model to see reachability and joint angles.';
  project=readProject();$('yaw-value').textContent=project.yaw_deg+'°';
  drawMarkers();drawTrajectory();drawArm(null);renderSequence();
}
async function saveSettings() {
  project=readProject();await api('/api/project',{method:'PUT',body:JSON.stringify(project)});
  $('save-message').textContent='Task settings saved on this Mac.';
}
$('project-form').addEventListener('input',invalidate);
$('project-form').addEventListener('submit',async e=>{e.preventDefault();try{await saveSettings();}catch(e){showError(e.message);}});
$('preview-button').addEventListener('click',async()=>{
  if(!$('project-form').reportValidity())return;
  const button=$('preview-button'), initialRevision=revision;
  stopAnimation();button.disabled=true;button.textContent='Solving model…';$('plan-status').textContent='Loading model and solving waypoints';
  try{
    await saveSettings();const result=await api('/api/plan',{method:'POST',body:JSON.stringify(project)});
    if(initialRevision!==revision){$('plan-status').textContent='Settings changed. Preview again.';return;}
    plan=result;selectStep(0);drawArm(plan.steps[0].arm_points);drawMarkers();
    $('plan-status').textContent=plan.all_waypoints_valid?'All waypoints solved':'Some waypoints need adjustment';
    $('plan-status').className=plan.all_waypoints_valid?'good':'bad';$('play-button').disabled=false;
  }catch(e){$('plan-status').textContent='Preview could not finish';showError(e.message);}
  finally{button.disabled=false;button.textContent='Preview plan';}
});
$('play-button').addEventListener('click',()=>{
  if(playing){stopAnimation();return;}
  if(!plan)return;
  playing=true;$('play-button').textContent='Stop rehearsal';
  const started=performance.now(), duration=1150, total=plan.steps.length*duration;
  const animate=now=>{
    const elapsed=now-started,index=Math.min(plan.steps.length-1,Math.floor(elapsed/duration));
    if(activeStep!==index)selectStep(index);
    const t=Math.min(1,(elapsed-index*duration)/duration), smooth=t*t*(3-2*t);
    const current=plan.steps[index],previous=plan.steps[Math.max(0,index-1)];
    const points=current.arm_points.map((p,j)=>lerp(previous.arm_points[j],p,smooth));
    drawArm(points);
    if(index>=2&&index<6){const tool=points[points.length-1];drawMarkers([tool[0],tool[1],Math.max(0,tool[2]-.033)]);}
    else if(index>=6)drawMarkers([project.place.x,project.place.y,0]);else drawMarkers();
    if(elapsed<total){animation=requestAnimationFrame(animate);return;}
    stopAnimation();$('stage-title').textContent='Rehearsal complete';$('scene-note').textContent='A model preview has been saved to your trial log.';
    saveRun('rehearsal','previewed',`Completed an eight-waypoint schematic rehearsal. ${plan.all_waypoints_valid?'All model waypoints solved.':'Some model waypoints need adjustment.'} No hardware commands were sent.`,project).catch(e=>showError(e.message));
  };
  animation=requestAnimationFrame(animate);
});
async function saveRun(kind,result,notes,p) {
  await api('/api/runs',{method:'POST',body:JSON.stringify({kind,result,notes,project:p})});await loadRuns();
}
$('run-kind').addEventListener('change',()=>{$('run-result').value=$('run-kind').value==='manual_hardware_trial'?'not_run':'previewed';});
$('run-form').addEventListener('submit',async e=>{
  e.preventDefault();if(!$('project-form').reportValidity())return;
  const button=e.target.querySelector('button');button.disabled=true;
  try{await saveRun($('run-kind').value,$('run-result').value,$('run-notes').value,readProject());$('run-notes').value='';$('run-message').textContent='Trial note saved.';}
  catch(e){showError(e.message);}finally{button.disabled=false;}
});
async function loadRuns() {
  const runs=await api('/api/runs'),list=$('run-list');list.replaceChildren();
  const link=document.querySelector('a[href="/api/runs/export"], .text-link');
  if(runs.length){link.href='/api/runs/export';link.removeAttribute('aria-disabled');}
  else{link.removeAttribute('href');link.setAttribute('aria-disabled','true');}
  if(!runs.length){const p=document.createElement('p');p.className='empty';p.textContent='Your first trial will appear here.';list.append(p);return;}
  runs.slice(0,12).forEach(run=>{
    const item=document.createElement('article');item.className='run';
    const header=document.createElement('div');header.className='run-header';
    const title=document.createElement('strong');title.textContent=({previewed:'Previewed',success:'Success',partial:'Partial',failed:'Failed',not_run:'Not run'})[run.result]||run.result;
    const time=document.createElement('span');time.textContent=new Date(run.timestamp).toLocaleString(undefined,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'});header.append(title,time);
    const type=document.createElement('span');type.className='run-type';type.textContent=run.kind==='rehearsal'?'Rehearsal · no hardware motion':'Hardware trial · manually recorded';
    const note=document.createElement('p');note.textContent=run.notes||run.project.task;item.append(header,type,note);list.append(item);
  });
}
async function updateStatus() {
  try{const state=await api('/api/status');
    for(const [id,ok,label] of [['station-status',state.station,'Station'],['ik-status',state.ik,'IK API']]){$(id).textContent=label+(ok?' ready':' starting / unavailable');$(id).className=ok?'ready':'';}
  }catch{for(const id of ['station-status','ik-status']){$(id).textContent='Pilot stopped / unavailable';$(id).className='';}}
}
async function init() {
  drawGrid();renderSequence();
  try{project=await api('/api/project');fillProject(project);drawMarkers();await loadRuns();}
  catch(e){showError(e.message);}
  updateStatus();setInterval(updateStatus,5000);
}
init();
