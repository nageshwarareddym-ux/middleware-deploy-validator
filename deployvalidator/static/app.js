"use strict";
const $=id=>document.getElementById(id);
const state={list:[],change:null,attempt:null,busy:false,refreshId:0};
const names={pass:"Passed",fail:"Failed",skip:"Skipped",baseline:"Baseline saved",pending:"Pending"};
const e=(tag,cls,text)=>{const x=document.createElement(tag);if(cls)x.className=cls;if(text!==undefined)x.textContent=String(text);return x;};
const pill=s=>e("span","badge "+s,names[s]||s);
const at=s=>s?s.replace("T"," ").replace("Z"," UTC"):"—";
const sum=s=>{const checks=s.targets.flatMap(n=>n.checks).concat(s.artifact?[s.artifact]:[]);return {pass:checks.filter(c=>c.status==="pass").length,fail:checks.filter(c=>c.status==="fail").length,skip:checks.filter(c=>c.status==="skip").length};};
const summary=s=>sum(s).fail?"fail":"pass";
function notice(message,error=false){$("notice").textContent=message;$("notice").hidden=!message;$("notice").classList.toggle("error",error);}
async function api(url,body){const r=await fetch(url,body===undefined?{cache:"no-store"}:{method:"POST",headers:{"Content-Type":"application/json","X-Deploy-Validator":"1"},body:JSON.stringify(body)});let j;try{j=await r.json();}catch{throw Error("Unexpected local service response.");}if(!r.ok)throw Error(j.error||"Request failed.");return j;}
async function refresh(){try{const data=await api("/api/changes");state.list=data.changes;renderList();$("connection").replaceChildren(e("i","dot"),document.createTextNode(" Connected locally"));}catch(err){$("connection").textContent="Disconnected";notice(err.message,true);}}
function renderList(){
  const rows=state.list;
  $("total").textContent=rows.length;$("pending").textContent=rows.filter(c=>c.status==="baseline").length;$("passed").textContent=rows.filter(c=>c.status==="pass").length;$("failed").textContent=rows.filter(c=>c.status==="fail").length;
  const query=$("search").value.toLowerCase().trim(), filtered=rows.filter(c=>(c.change_id+" "+c.name+" "+c.environment).toLowerCase().includes(query));
  $("changes").replaceChildren();
  if(!filtered.length){const r=e("tr"),td=e("td","empty",rows.length?"No matching changes.":"No changes yet. Capture a pre-check or load the synthetic demo.");td.colSpan=5;r.append(td);$("changes").append(r);return;}
  for(const c of filtered){const tr=e("tr",state.change?.change_id===c.change_id?"selected":""),td=e("td"),btn=e("button","change-button",c.change_id);btn.type="button";btn.addEventListener("click",()=>select(c.change_id));td.append(btn,e("small","",c.name+(c.synthetic?" · Synthetic demo":"")));const status=e("td");status.append(pill(c.status));tr.append(td,e("td","",c.environment),e("td","",c.targets),status,e("td","",at(c.created_at)));$("changes").append(tr);}
}
async function select(id){const request=++state.refreshId;try{const c=await api("/api/change?id="+encodeURIComponent(id));if(request!==state.refreshId)return;show(c);}catch(err){notice(err.message,true);}}
function show(c){state.refreshId++;state.change=c;state.attempt=c.attempts[0]?.id??null;renderList();renderDetail();}
function currentAttempt(){return state.change?.attempts.find(a=>a.id===state.attempt)||null;}
function baselineRows(c){return c.pre.targets.flatMap(n=>n.checks.map(check=>({target:n.name,check:check.title,pre:check,post:null,status:check.status,detail:check.detail}))).concat(c.pre.artifact?[{target:"Artifact",check:c.pre.artifact.title,pre:c.pre.artifact,post:null,status:c.pre.artifact.status,detail:c.pre.artifact.detail}]:[]);}
function renderDetail(){
 const c=state.change;$("detail").hidden=!c;if(!c)return;const a=currentAttempt(),comp=a?.comparison;
 $("detail-label").replaceChildren(document.createTextNode(c.change_id),...(c.synthetic?[e("span","badge skip","Synthetic demo")]:[]));$("detail-name").textContent=c.profile.name;$("detail-meta").textContent=c.profile.environment+" · "+c.profile.targets.length+" target(s) · immutable baseline";
 $("post").disabled=state.busy||c.synthetic;$("post").title=c.synthetic?"Synthetic reports cannot run live checks.":"";
 $("pre-state").replaceChildren(pill(summary(c.pre)));$("pre-time").textContent=at(c.pre.completed_at);
 $("post-state").replaceChildren(pill(a?summary(a.post):"pending"));$("post-time").textContent=a?at(a.captured_at):"Not captured";
 const rows=comp?.rows||baselineRows(c),decision=comp?.status||(summary(c.pre)==="fail"?"fail":"baseline");
 $("decision").textContent=names[decision];$("decision").className=decision==="pass"?"green":decision==="fail"?"red":"";
 for(const [id,status] of [["checks-passed","pass"],["checks-failed","fail"],["checks-skipped","skip"]])$(id).textContent=rows.filter(r=>r.status===status).length;
 const attempts=$("attempt");attempts.replaceChildren();if(!c.attempts.length)attempts.append(e("option","","Not captured"));
 for(const x of c.attempts){const opt=e("option","","#"+x.id+" · "+at(x.captured_at));opt.value=x.id;attempts.append(opt);}
 attempts.disabled=!c.attempts.length;if(a)attempts.value=String(a.id);
 for(const fmt of ["html","csv","json"]){$("export-"+fmt).href="/api/report?id="+encodeURIComponent(c.change_id)+"&format="+fmt+(a?"&attempt="+a.id:"");}
 const nodes=comp?.nodes||c.pre.targets.map(n=>({name:n.name,status:n.checks.some(check=>check.status==="fail")?"fail":"pass",pre_http:n.checks.find(check=>check.key==="http"),post_http:null}));
 const max=Math.max(1,...nodes.flatMap(n=>[n.pre_http?.latency_ms||0,n.post_http?.latency_ms||0]));
 $("latency-chart").replaceChildren();$("node-list").replaceChildren();
 for(const n of nodes){const line=e("div","node-row");line.append(e("span","",n.name),pill(n.status));$("node-list").append(line);const chart=e("div","chart-row"),bars=e("div");chart.append(e("span","",n.name),bars);
   for(const [check,cls] of [[n.pre_http,"pre"],[n.post_http,"post"]]){const bar=e("div","bar "+cls+(check?.status==="fail"?" fail":"")),p=e("progress");p.max=max;p.value=check?.latency_ms??0;p.setAttribute("aria-label",n.name+" "+cls+" duration");bar.append(p,e("span","",check?.latency_ms==null?"—":check.latency_ms+" ms"));bars.append(bar);}
   $("latency-chart").append(chart);
 }
 renderEvidence(rows);
}
function renderEvidence(rows){const r=$("evidence");r.replaceChildren();const filtered=$("fail-only").checked?rows.filter(x=>x.status==="fail"):rows;const cell=c=>{const td=e("td");if(c){td.append(pill(c.status),e("small","",c.detail+(c.latency_ms!=null?" · "+c.latency_ms+" ms":"")));}else td.textContent="—";return td;};
 for(const row of filtered){const tr=e("tr"),name=e("td"),status=e("td");name.append(e("strong","",row.target),e("small","",row.check));status.append(pill(row.status));tr.append(name,cell(row.pre),cell(row.post),status,e("td","",row.detail));r.append(tr);}
 if(!filtered.length){const tr=e("tr"),td=e("td","empty","No failed checks.");td.colSpan=5;tr.append(td);r.append(tr);}}
function lock(busy){state.busy=busy;for(const id of ["new-side","new-top","demo","capture","run-post","cancel-change","close-change","cancel-post","close-post"]){$(id).disabled=busy;}if(state.change)$("post").disabled=busy||state.change.synthetic;}
function addTarget(){if($("targets").children.length>=12)return;const fragment=$("target-template").content.cloneNode(true),target=fragment.querySelector(".target");target.querySelector(".remove-target").addEventListener("click",()=>{if($("targets").children.length>1){target.remove();renameTargets();}});$("targets").append(fragment);renameTargets();}
function renameTargets(){const all=[...$("targets").children];all.forEach((target,i)=>{target.querySelector("legend").textContent="Target "+(i+1);target.querySelector(".remove-target").disabled=all.length===1;});$("add-target").disabled=all.length>=12;}
function newChange(){if(state.busy)return;$("change-form").reset();$("targets").replaceChildren();addTarget();$("form-error").textContent="";$("change-dialog").showModal();}
function buildProfile(){const targets=[...$("targets").children].map(n=>{const get=k=>n.querySelector('[data-field="'+k+'"]');const raw=k=>get(k).value.trim(), num=k=>Number(raw(k));const cfg={name:raw("name"),url:raw("url"),timeout:num("timeout"),expected_min:num("expected_min"),expected_max:num("expected_max"),max_latency_ms:num("max_latency_ms"),max_regression_ms:num("max_regression_ms")};
 if(raw("management-url"))cfg.management={url:raw("management-url"),credential_env:raw("credential_env")||null,deployment:raw("deployment")||null,require_existing:get("require_existing").checked,datasources:raw("datasources").split(",").map(s=>s.trim()).filter(Boolean),max_heap_percent:num("max_heap_percent")};return cfg;});
 return {name:$("name").value.trim(),environment:$("env").value.trim(),artifact_sha256:$("expected-hash").value.trim()||null,targets};}
async function hashFile(input){const file=input.files[0];if(!file)return null;if(file.size>128*1024*1024)throw Error("Artifact exceeds browser limit (128 MiB). Use the CLI.");if(!crypto.subtle)throw Error("Local browser hashing unavailable. Use the CLI.");const bytes=await crypto.subtle.digest("SHA-256",await file.arrayBuffer());return Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,"0")).join("");}
for(const id of ["new-side","new-top"])$(id).addEventListener("click",newChange);
$("add-target").addEventListener("click",addTarget);
for(const id of ["close-change","cancel-change"])$(id).addEventListener("click",()=>{if(!state.busy)$("change-dialog").close();});
for(const id of ["close-post","cancel-post"])$(id).addEventListener("click",()=>{if(!state.busy)$("post-dialog").close();});
for(const id of ["change-dialog","post-dialog"])$(id).addEventListener("cancel",ev=>{if(state.busy)ev.preventDefault();});
$("change-form").addEventListener("submit",async ev=>{ev.preventDefault();if(state.busy)return;lock(true);$("form-error").textContent="";$("capture").textContent="Capturing…";try{const c=await api("/api/pre",{change_id:$("cid").value.trim(),profile:buildProfile(),artifact_hash:await hashFile($("pre-artifact"))});$("change-dialog").close();await refresh();show(c);notice("Baseline captured. Perform the deployment externally, then run the post-check.");}catch(err){$("form-error").textContent=err.message;}finally{lock(false);$("capture").textContent="Capture pre-check";}});
$("post").addEventListener("click",()=>{if(!state.change||state.change.synthetic)return;$("post-form").reset();$("post-artifact-label").hidden=!state.change.profile.artifact_sha256;$("post-confirm").textContent="Run post-check for "+state.change.change_id+" using its saved target profile."; $("post-error").textContent="";$("post-dialog").showModal();});
$("post-form").addEventListener("submit",async ev=>{ev.preventDefault();if(state.busy)return;lock(true);$("post-error").textContent="";$("run-post").textContent="Validating…";try{const c=await api("/api/post",{change_id:state.change.change_id,artifact_hash:await hashFile($("post-artifact"))});$("post-dialog").close();await refresh();show(c);notice("Post-check saved. Decision: "+names[c.attempts[0].comparison.status],c.attempts[0].comparison.status==="fail");}catch(err){$("post-error").textContent=err.message;}finally{lock(false);$("run-post").textContent="Run validation";}});
$("demo").addEventListener("click",async()=>{if(state.busy)return;lock(true);try{const c=await api("/api/demo",{});await refresh();show(c);notice("Synthetic deployment loaded. No external endpoints were contacted.");}catch(err){notice(err.message,true);}finally{lock(false);}});
$("search").addEventListener("input",renderList);$("attempt").addEventListener("change",()=>{state.attempt=Number($("attempt").value);renderDetail();});$("fail-only").addEventListener("change",renderDetail);
refresh();
