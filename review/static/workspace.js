"use strict";
// Carregado depois de panel.js. Os eventos só invalidam a visão local.
let stream, liveConnected=false, eventTimer, queryTimer, usageSeq=0, limitSeq=0;
const pages = {archive:1, reports:1}, requests={archive:0,reports:0};
const small = matchMedia("(max-width: 960px)");
const usd = value => value == null ? "Indisponível" : value.toLocaleString("pt-BR",
  {style:"currency",currency:"USD",minimumFractionDigits:2,maximumFractionDigits:6});
const supportText = c => !c.verified ? "Citação ausente" :
  c.support==="literal" ? "Transcrição literal" : "Citação localizada · conferir sentido";
const plural = (n,word) => n+" "+word+(n===1?"":"s");
const agreementText = a => "Revisor e auditor · "+a.corroborated+" em comum com apoio segundo ambos, "+
  plural(a.divergences.length,"divergência")+" e "+a.unmatched+" sem par textual. A comparação considera enunciados iguais.";
const events = {expired:"Conteúdo removido pela política de retenção",checked:"Teste concluído",awaiting_approval:"Prévia criada",queued:"Envio autorizado e revisão na fila",
  running:"Início da etapa",completed:"Etapa concluída",failed:"Etapa interrompida",
  skipped:"Auditoria dispensada por transcrição literal",attempt:"Tentativa",legacy:"Registro anterior",
  awaiting_decision:"Aguardando decisão humana",done:"Decisão registrada",simulated:"Demonstração concluída",
  cancelled:"Revisão cancelada",error:"Revisão interrompida"};
function timeline(el,t) {
  if (!t.events?.length) return;
  const block=section(el,"Linha do tempo · "+t.events.length);
  block.open=["running","queued"].includes(t.status);
  const list=make("ol",undefined,"timeline");
  for(const e of t.events) {
    const row=make("li"), role=app.profiles.roles[e.stage];
    const caption=(t.demo && e.kind==="queued"?"Simulação autorizada":events[e.kind]||e.kind)+
      (role?" · "+role:"")+(e.detail?" · "+(decisions[e.detail]||stateNames[e.detail]||e.detail):"");
    const stamp=new Date(1000*e.at);
    const time=make("time",e.at ? stamp.toLocaleString("pt-BR") : "Data indisponível");
    if(e.at) time.dateTime=stamp.toISOString();
    row.append(time,make("span",caption)); list.append(row);
  }
  block.append(list);
}
function menu(open) {
  const active=small.matches && open;
  document.body.classList.toggle("drawer",active);
  $("menu").setAttribute("aria-expanded",String(active));
  $("scrim").hidden=!active;
  $("rail").inert=small.matches&&!active;
  $("content").inert=active;
  document.querySelector("header").inert=active;
  if(active) document.querySelector('[aria-current="page"]').focus();
}
$("menu").onclick=()=>menu(true);
$("scrim").onclick=()=>{menu(false);$("menu").focus();};
small.addEventListener("change",()=>menu(false));
function collapse(shrink) {
  document.body.classList.toggle("folded",shrink);
  const label=shrink?"Expandir menu":"Recolher menu";
  $("collapse").setAttribute("aria-label",label);
  $("collapse").title=label;
  try {localStorage.setItem("vl-folded",shrink?"1":"0");}catch{}
}
$("collapse").onclick=()=>collapse(!document.body.classList.contains("folded"));
try {collapse(localStorage.getItem("vl-folded")==="1");}catch{}
menu(false);
document.addEventListener("keydown", e=>{
  if($("models").open || $("evidenceMap").open) return;
  if(e.key==="Escape"&&document.body.classList.contains("drawer")) $("scrim").click();
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="k"){
    e.preventDefault(); view("archive"); $("historyQuery").focus();
  }
});
function activateWorkspace(name) {
  menu(false);
  document.title=document.querySelector('[data-view="'+name+'"]').title+" · VulnLab";
  if(name==="archive"||name==="reports") loadPage(name);
  if(name==="intelligence"){loadUsage();loadLimits();}
  if(name==="settings")loadPrivacy();
  if(name!=="reviews" && location.search) history.replaceState(null,"",location.pathname);
  if(name==="reviews" && app.selected) history.replaceState(null,"","?revisao="+app.selected);
}
$("begin").onclick=resetComposer;
$("seeHistory").onclick=()=>view("archive");
$("seeAI").onclick=$("go-cost").onclick=()=>{ $("usageProject").value="";$("usageMonth").value=app.dashboard.month.period;view("intelligence"); };
$("chooseProfile").onclick=()=>view("settings");
$("seeComparison").onclick=()=>{
  view("reports"); $("matched").checked=true;
  if($("compare").open) $("compare").ontoggle(); else $("compare").open=true;
};
if($("testConnection")) $("testConnection").onclick=()=>action(async()=>{
  if(!app.source) throw Error("Selecione um projeto válido para registrar o consumo do teste.");
  const t=await api("/api/tasks",{agent:"diagnostic",test_role:$("testRole").value,confirm_test:true,
    confirm_local_review:true,version:active().id,snapshot:app.source.snapshot},newKey());
  openTask(t);
});
$("pending").onclick=$("go-waiting").onclick=()=>openHistory("pending");
$("go-activeCount").onclick=()=>openHistory("active");
$("go-total").onclick=()=>openHistory();
$("clearFilters").onclick=()=>openHistory();
for(const [key,text] of Object.entries(stateNames)) $("historyState").add(new Option(text,key));
for(const [key,text] of Object.entries(modeNames)) $("historyType").add(new Option(text,key));
const filters=["historyState","historyType","historyProject","historyQuery"];
function openHistory(status=""){
  for(const id of filters) $(id).value="";
  $("historyState").value=status;pages.archive=1;view("archive");
}
function options(el,items) {
  const before=el.value;
  el.replaceChildren(new Option("Todos",""));
  for(const item of items) el.add(new Option(item.name,item.code));
  if(items.some(item=>item.code===before)) el.value=before;
}
function taskRow(t) {
  const row=make("div",undefined,"task-row");
  const main=make("div");
  main.append(btn(title(t),()=>select(t.id),"link"),make("small",t.name+" · "+date(t.updated)));
  const status=make("span",label(t),"tag"+(t.status.startsWith("awaiting")?" warn":t.status==="error"?" bad":""));
  row.append(main,status);
  return row;
}
function updateDashboard(data) {
  const previous=app.dashboard;
  app.dashboard=data;
  const changed=previous?.cursor!==data.cursor || previous?.month.period!==data.month.period ||
    previous?.source?.snapshot!==data.source?.snapshot;
  $("activeProfile").textContent=active().name+" · v"+active().id;
  $("profileInfo").textContent=demoOnly?"Simulação local, sem cobrança.":Object.keys(active().models).length+
    " papéis · "+[...new Set(Object.values(active().models).map(m=>m.provider))].join(", ");
  if(!changed && data.days[6].date===previous?.days[6].date) return;
  $("total").textContent=data.total;
  $("waiting").textContent=data.pending;
  $("activeCount").textContent=data.active;
  $("pending").hidden=!data.pending;
  $("pending").textContent=data.pending+(data.pending===1?" pendência":" pendências");
  $("cost").textContent=data.month.unknown && !data.month.usd ? "—" : usd(data.month.usd);
  $("hint-cost").textContent=data.month.unknown ? "Parcial · "+plural(data.month.unknown,"etapa")+" sem preço" :
    "Estimativa · "+data.month.attempts+(data.month.attempts===1?" chamada real":" chamadas reais");
  const recent=$("activity"); recent.replaceChildren(...data.recent.map(taskRow));
  if (!data.recent.length) {
    const empty=make("div",undefined,"welcome");
    empty.append(make("strong","Sua primeira revisão começa aqui"),
      make("p","Confira os documentos e os destinos antes de autorizar qualquer envio. Você também pode explorar o fluxo com dados fictícios.","intro"),
      btn("Usar demonstração",()=>{$("demo").checked=true;resetComposer();},"link"));
    recent.append(empty);
  }
  const week=data.days.reduce((sum,d)=>sum+d.count,0);
  $("weekTotal").textContent=week+" "+(week===1?"revisão":"revisões");
  const max=Math.max(1,...data.days.map(d=>d.count));
  $("chart").replaceChildren();
  for(const day of data.days){
    const column=make("div"), bar=make("meter");
    bar.min=0;bar.max=max;bar.value=day.count;
    bar.setAttribute("aria-label",day.date+" · "+day.count+" revisões");
    const dateLabel=day.date.slice(8)+"/"+day.date.slice(5,7);
    column.append(make("b",day.count),bar,make("small",dateLabel));$("chart").append(column);
  }
  const projects=data.projects.slice();
  if(data.source&&!projects.some(p=>p.code===data.source.code))projects.unshift(data.source);
  options($("usageProject"),projects);
  options($("historyProject"),[...projects,{code:":demo",name:"Demonstração"}]);
  if(!previous){
    $("usageMonth").value=data.month.period;
    try {
      const saved=JSON.parse(sessionStorage.getItem("vl-filters")||"{}");
      for(const id of filters) if(typeof saved[id]==="string") $(id).value=saved[id];
    }catch{}
  }
  if(app.view==="archive"||app.view==="reports") loadPage(app.view);
  if(app.view==="settings" && previous?.source?.snapshot!==data.source?.snapshot) loadPrivacy();
  if(app.view==="intelligence"){
    loadUsage();
    if(!$("limits").dataset.dirty || previous?.source?.snapshot!==data.source?.snapshot) loadLimits();
  }
}
async function loadPage(name) {
  const isArchive=name==="archive", seq=++requests[name];
  const list=$(isArchive?"archiveList":"reportList"), pager=$(name+"Pager");
  const query=new URLSearchParams({page:pages[name],size:12,
    status:isArchive?$("historyState").value:$("filter").value||"reports",
    q:isArchive?$("historyQuery").value:$("search").value,
    target:isArchive?$("historyType").value:"",project:isArchive?$("historyProject").value:""});
  if(isArchive)try{sessionStorage.setItem("vl-filters",JSON.stringify(Object.fromEntries(filters.map(k=>[k,$(k).value]))));}catch{}
  try {
    const result=await api("/api/reviews/history?"+query);
    if(seq!==requests[name])return;
    const last=Math.max(1,Math.ceil(result.total/result.size));
    if(result.page>last){pages[name]=last;return loadPage(name);}
    list.replaceChildren(...result.tasks.map(taskRow));
    if(!result.total) list.append(make("p",isArchive?"Nenhuma revisão corresponde a estes filtros.":"Nenhum parecer corresponde a estes filtros.","empty"));
    const shift=delta=>{pages[name]+=delta;loadPage(name);focusTitle(name);};
    const back=btn("Anterior",()=>shift(-1)), next=btn("Próxima",()=>shift(1));
    back.disabled=result.page===1;next.disabled=result.page===last;
    pager.replaceChildren(back,make("small","Página "+result.page+" de "+last+" · "+result.total+" registros"),next);
    pager.hidden=last===1;
  }catch(e){if(seq===requests[name])message(e.message,true);}
}
for(const id of [...filters,"search","filter"]){
  const name=filters.includes(id)?"archive":"reports";
  $(id).oninput=()=>{++requests[name];clearTimeout(queryTimer);pages[name]=1;queryTimer=setTimeout(()=>loadPage(name),150);};
}
function loadUsage() {
  const month=$("usageMonth").value, seq=++usageSeq;
  $("usageCards").replaceChildren();
  $("usageTotals").textContent=month?"Calculando consumo…":"Selecione um mês.";
  if(!month)return;
  api("/api/reviews/usage?"+new URLSearchParams({month,project:$("usageProject").value})).then(data=>{
    if(seq!==usageSeq)return;
    const cost=data.unknown&&!data.usd?"Indisponível":usd(data.usd);
    $("usageTotals").textContent=plural(data.attempts,"chamada")+" · "+cost+
      (data.unknown?" · Total parcial. "+plural(data.unknown,"etapa")+" sem preço ou consumo.":" estimados");
    if(!data.models.length) $("usageCards").append(make("p","Nenhuma chamada real no período. As demonstrações ficam fora do consumo.","empty"));
    for (const m of data.models) {
      const item=make("div",undefined,"metric");
      const head=make("div",undefined,"title");
      head.append(make("b",m.provider+" / "+m.model),make("span",usd(m.usd)+(m.unknown?" · parcial":""),"tag"));
      item.append(head,make("p",plural(m.attempts,"chamada")+" · "+plural(m.errors,"etapa")+" com erro · "+
        (m.ms==null?"duração indisponível":m.ms+" ms em média por etapa"),"intro"),
        make("p",(m.input==null?"Tokens indisponíveis":m.input+" tokens de entrada e "+m.output+" de saída"+(m.missing_tokens?" (parcial)":""))+
        " · Citações localizadas "+m.located+"/"+m.claims,"hint"));
      $("usageCards").append(item);
    }
  }).catch(e=>{if(seq===usageSeq)$("usageTotals").textContent=e.message;});
}
$("usageMonth").onchange=$("usageProject").onchange=loadUsage;
async function loadLimits() {
  const src=app.source,form=$("limits"),seq=++limitSeq;
  form.hidden=true;
  delete form.dataset.project;delete form.dataset.dirty;
  $("limitInfo").textContent=demoOnly?"A demonstração não faz chamadas reais.":!src?"Selecione um projeto válido para editar o orçamento.":"Carregando limites…";
  if(!src||demoOnly)return;
  try {
    const data=await api("/api/reviews/usage?"+new URLSearchParams({project:src.code}));
    if(seq!==limitSeq || app.source?.snapshot!==src.snapshot)return;
    const monthly=data.limits.month_usd;
    const balance=data.unknown?"Consumo mensal incompleto.":monthly==null?
      "Consumo estimado no mês de "+usd(data.usd)+".":"Saldo mensal estimado de "+usd(Math.max(0,monthly-data.usd))+".";
    $("limitInfo").textContent=src.name+" · "+balance+" A regra mais restritiva entre a prévia e os limites atuais vale antes de cada envio.";
    $("callCap").value=data.limits.calls;
    $("reviewCap").value=data.limits.review_usd??"";
    $("monthCap").value=data.limits.month_usd??"";
    form.dataset.project=src.code;form.dataset.snapshot=src.snapshot;form.hidden=false;
    connection(app.online);
  }catch(e){if(seq===limitSeq)$("limitInfo").textContent=e.message;}
}
$("limits").oninput=()=>{$("limits").dataset.dirty="yes";};
$("limits").onsubmit=e=>{
  e.preventDefault();
  const form=$("limits");
  if(!form.dataset.project || !app.online)return;
  const number=id=>$(id).value===""?null:$(id).valueAsNumber;
  action(async()=>{
    await api("/api/reviews/limits",{project:form.dataset.project,snapshot:form.dataset.snapshot,
      calls:number("callCap"),review_usd:number("reviewCap"),month_usd:number("monthCap")});
    delete form.dataset.dirty;message("Limites salvos para o projeto ativo.");await loadLimits();
  });
};
function connect() {
  if(stream || !window.EventSource || !app.dashboard || document.hidden || !navigator.onLine)return;
  stream=new EventSource("/api/reviews/events?after="+app.dashboard.cursor);
  stream.onopen=()=>{liveConnected=true;schedule();};
  stream.addEventListener("change",()=>{
    clearTimeout(eventTimer);
    eventTimer=setTimeout(()=>{if(!app.pending) refresh();},120);
  });
  stream.onerror=()=>{
    liveConnected=false;
    if(stream?.readyState===EventSource.CLOSED)stream=null;
    schedule();
  };
}
function disconnect(){stream?.close();stream=null;liveConnected=false;clearTimeout(eventTimer);}
document.addEventListener("visibilitychange",()=>{
  if(document.hidden){disconnect();schedule();}else refresh().then(connect);
});
window.addEventListener("online",()=>refresh().then(connect));
window.addEventListener("offline",()=>{disconnect();connection(false);schedule();});
window.addEventListener("pagehide",disconnect);
window.addEventListener("pageshow",e=>{if(e.persisted)refresh().then(connect);});
info();historyList();
refresh().then(()=>{
  const requested=Number(new URLSearchParams(location.search).get("revisao"));
  if (app.online && Number.isSafeInteger(requested) && requested>0) select(requested);
  connect();
});
