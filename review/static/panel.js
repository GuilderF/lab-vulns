"use strict";
const $ = id => document.getElementById(id);
const demoOnly = document.body.dataset.demo === "yes";
const stateNames = {
  awaiting_approval:"Aguarda sua confirmação", queued:"Na fila", running:"Em revisão",
  awaiting_decision:"Aguarda sua decisão", done:"Decisão registrada", simulated:"Demonstração",
  error:"Interrompida", cancelled:"Cancelada", checked:"Conexão testada"
};
const modeNames = Object.fromEntries(Array.from($("mode").options, o => [o.value, o.text]));
modeNames.review_pipeline = "Revisão completa";
modeNames.diagnostic = "Teste de conexão";
const decisions = {evidencia_insuficiente:"Evidência insuficiente", arquivar:"Arquivar", reportar:"Preparar relatório manual"};
const app = {view:"dashboard", selected:null, detail:null, rows:[], source:null, profiles:null,
  pending:false, online:false, seq:0, idem:null, dashboard:null, timer:0, refresh:0, modified:false};
const make = (tag, text, cls) => {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
};
const date = stamp => new Date(stamp*1000).toLocaleString("pt-BR",{dateStyle:"short",timeStyle:"short"});
const title = t => "#" + t.id + " · " + modeNames[t.target];
const label = t => (t.demo && t.status !== "simulated" ? "Demonstração · " : "") + stateNames[t.status];
const active = () => app.profiles.presets.find(p => p.id === app.profiles.active);
const newKey = () => Array.from(crypto.getRandomValues(new Uint32Array(4)),n=>n.toString(16).padStart(8,"0")).join("");
function message(text, error = false) {
  $("notice").hidden = $("feedback").hidden = true;
  if (!text) return;
  const el = $(error ? "notice" : "feedback");
  el.textContent = text;
  el.hidden = false;
  if (error || el.getBoundingClientRect().top < 0) el.scrollIntoView({block:"nearest"});
}
function btn(t, handler, cls) {
  const el = make("button", t, cls);
  el.type = "button";
  el.addEventListener("click", handler);
  return el;
}
function section(target, text) {
  const el = make("details");
  el.append(make("summary", text));
  target.append(el);
  return el;
}
function connection(online) {
  app.online = online;
  $("connection").className = "connection " + (online ? "ok" : "offline");
  $("connection").textContent = online ? "Conectado" : "Sem conexão";
  for (const el of document.querySelectorAll("[data-confirm]")) el.disabled = !online || app.pending;
  $("start").disabled = !online || !app.profiles || app.pending;
  $("begin").disabled = !online || !app.profiles || app.pending;
  $("saveLimits").disabled = !online || app.pending || !$("limits").dataset.project;
}
async function api(path, body, idem) {
  const headers = {Accept:"application/json"};
  if (idem) headers["Idempotency-Key"] = idem;
  if (body) headers["Content-Type"] = "application/json";
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 18000);
  try {
    const r = await fetch(path, {method:body ? "POST":"GET", headers, cache:"no-store",
      signal:controller.signal, body:body ? JSON.stringify(body):undefined});
    const data = await r.json().catch(() => null);
    if (!r.ok || !data) {
      if (r.status === 401) throw Error("Autenticação necessária. Recarregue o painel.");
      throw Error(data?.error || "Resposta indisponível. Confira a tarefa antes de repetir.");
    }
    return data;
  } catch(e) {
    if (e.name === "AbortError" || e instanceof TypeError) {
      connection(false);
      throw Error("Conexão interrompida. O texto foi mantido. Confira o histórico antes de repetir.");
    }
    throw e;
  } finally { clearTimeout(timer); }
}
async function action(run) {
  if (app.pending) return;
  app.pending = true;
  message("");
  connection(app.online);
  try { await run(); }
  catch(e) { message(e.message, true); }
  finally { app.pending = false; connection(app.online); if (app.online) refresh(); }
}
function focusTitle(id) {
  const head = $(id).querySelector("h1");
  head?.focus({preventScroll:true});
  if (head && (head.getBoundingClientRect().top < 0 || head.getBoundingClientRect().bottom > innerHeight))
    head.scrollIntoView({block:"start"});
}
function view(name, focus = true) {
  app.view = name;
  for (const b of document.querySelectorAll("[data-view]")) {
    $(b.dataset.view).hidden = name !== b.dataset.view;
    if (name === b.dataset.view) b.setAttribute("aria-current","page");
    else b.removeAttribute("aria-current");
  }
  info();
  activateWorkspace(name);
  if (focus) focusTitle(name === "reviews" ? (app.selected ? "detail" : "composer") : name);
}
for (const b of document.querySelectorAll("[data-view]"))
  b.onclick = () => { message(""); view(b.dataset.view); };

function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  $("theme").setAttribute("aria-label",theme === "dark" ? "Ativar tema claro" : "Ativar tema escuro");
  try { localStorage.setItem("vl-theme",theme); } catch {}
}
try { setTheme(localStorage.getItem("vl-theme") === "dark" ? "dark":"light"); } catch { setTheme("light"); }
$("theme").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light":"dark");

function info() {
  const task = app.view === "reviews" && app.selected ? app.detail : null;
  const demo = task ? task.demo : demoOnly || (app.view === "reviews" && $("demo").checked);
  $("reading").hidden = demo;
  $("local").required = !demo;
  $("project").textContent = demo ? "Demonstração" : app.source?.name || "Nenhum selecionado";
  $("scope").textContent = demo ? "Somente neste computador" : app.source ? "Snapshot verificado" : "Sem snapshot válido";
  $("scope").className = "tag" + (demo || app.source ? "" : " warn");
  if(task && !demo) {
    $("project").textContent=task.source.name;
    $("scope").textContent=task.source.snapshot===app.source?.snapshot ? "Snapshot verificado" : "Escopo anterior";
  }
  $("sourceInfo").textContent = app.source ? app.source.name + " · Documento de escopo " + app.source.snapshot.slice(0,12)
    : "Nenhum engajamento com snapshot válido. A demonstração usa documentos fictícios.";
  $("consent").textContent = demo ? "Somente documentos fictícios. Nenhum envio externo." :
    "Confira os dados antes de autorizar o envio à IA.";
  $("modeHint").textContent = {
    reviewer:"Um parecer com conferência literal das citações.", auditor2_shadow:"Uma checagem independente da documentação.",
    conditional:"O auditor revisa interpretações, divergências e cortes. Só transcrições integrais de trechos de todos os documentos podem dispensá-lo.",
    guided_review:"Revisão, auditoria independente e síntese. A decisão final é sua.",
    review_pipeline:"Três pareceres após a sua autorização de envio."
  }[$("mode").value];
}
function resetComposer() {
  app.selected = null; app.detail = null; ++app.seq;
  $("composer").hidden = false; $("detail").hidden = true;
  $("detail").replaceChildren();
  history.replaceState(null,"",location.pathname);
  view("reviews"); historyList(); info(); message("");
}
$("new").onclick = resetComposer;
$("mode").onchange = $("demo").onchange = info;
$("create").oninput = () => {app.idem = null;};
$("all").onclick = () => openHistory();
function historyList() {
  const list = $("history");
  const previous = document.activeElement?.dataset?.task;
  list.replaceChildren();
  $("new").setAttribute("aria-current", String(!app.selected));
  if (!app.rows.length) list.append(make("p","As revisões recentes aparecerão aqui.","empty"));
  for (const t of app.rows.slice(0,6)) {
    const b = btn(title(t), () => select(t.id), "history-row");
    b.dataset.task = t.id;
    b.setAttribute("aria-current", String(t.id === app.selected));
    b.append(make("small",label(t),t.status.startsWith("awaiting") ? "wait" : ""),make("small",date(t.created)));
    list.append(b);
    if (previous === String(t.id)) b.focus({preventScroll:true});
  }
  $("all").hidden = !app.rows.length;
  $("all").textContent = "Ir para o histórico →";
}
let comparisonSequence=0;
$("matched").onchange=$("compare").ontoggle = async () => {
  const seq=++comparisonSequence;
  if (!$("compare").open) return;
  const panel = $("comparison");
  panel.textContent = "Carregando…";
  try {
    const groups = await api("/api/reviews/comparison"+($("matched").checked?"?matched=1":""));
    if(seq!==comparisonSequence)return;
    panel.textContent = groups.length ? "" : $("matched").checked ? "Ainda não há revisões equivalentes com perfis ou modos diferentes." : "Ainda não há dados de revisões reais.";
    for (const g of groups) {
      const item = make("div",undefined,"metric");
      item.append(make("strong",(g.cohort?"Grupo da revisão #"+g.cohort+" · ":"")+modeNames[g.target]+" · versão "+g.version));
      if(g.compared) item.append(make("p",g.disagreements+" de "+g.compared+" revisões com divergência explícita entre os dois pareceres.","hint"));
      item.append(make("p","Revisões "+g.count+" · falhas "+g.errors+" · tentativas "+g.attempts));
      item.append(make("p","Citações localizadas "+g.verified+"/"+g.claims+
        " · p95 "+(g.p95==null?"indisponível":g.p95+" s")+" · "+
        (g.usd==null?"Custo indisponível":"Total estimado em USD "+g.usd.toFixed(6)),"hint"));
      panel.append(item);
    }
  } catch (e) {panel.textContent = e.message;}
};
function populateRoles() {
  const selected = app.profiles.presets.find(p => p.id === $("profilesList").value);
  if (!selected) return;
  $("roles").replaceChildren();
  for (const [role,name] of Object.entries(app.profiles.roles)) {
    const row = make("div",undefined,"filters");
    row.append(make("strong",name));
    const choices = make("select");
    choices.id = "provider-" + role;
    for (const p of app.profiles.providers) choices.add(new Option(p,p));
    choices.value = selected.models[role].provider;
    const input = make("input");
    input.id = "model-" + role; input.required = true; input.maxLength = 128;
    input.value = selected.models[role].model;
    for (const [text, el] of [["Provedor",choices],["Modelo",input]]) {
      const l = make("label",text); l.append(el); row.append(l);
    }
    $("roles").append(row);
  }
  app.modified = false;
  $("apply").disabled = demoOnly || selected.active;
}
async function profiles(selectedId) {
  app.profiles = await api("/api/presets");
  $("profilesList").replaceChildren();
  for (const p of app.profiles.presets)
    $("profilesList").add(new Option(p.name + (p.active ? " · ativo" : ""),p.id));
  $("profilesList").value = selectedId || app.profiles.active;
  $("profile").textContent = active().name + " · versão " + active().id;
  if($("testRole")){
    $("testRole").replaceChildren();
    for(const [role,model] of Object.entries(active().models))
      $("testRole").add(new Option(app.profiles.roles[role]+" · "+model.provider+" / "+model.model,role));
  }
  populateRoles();
}
$("profilesList").onchange = populateRoles;
$("roles").oninput = () => {app.modified = true; $("apply").disabled = true;};
$("showModels").onclick = () => {
  if (!app.profiles) return;
  $("modelList").replaceChildren();
  for (const [key, spec] of Object.entries(active().models))
    $("modelList").append(make("p", app.profiles.roles[key] + " · " + spec.provider + " / " + spec.model, "report"));
  $("models").showModal();
};
$("profiles").onsubmit = e => {
  e.preventDefault();
  action(async () => {
    const models = {};
    for (const key of Object.keys(app.profiles.roles))
      models[key] = {provider:$("provider-"+key).value, model:$("model-"+key).value.trim()};
    const saved = await api("/api/presets/save", {name:$("name").value, models});
    $("name").value = "";
    await profiles(saved.id);
    message("Perfil salvo. O perfil ativo continua sendo " + active().name + ".");
  });
};
$("apply").onclick = () => action(async () => {
  if (app.modified) throw Error("Salve as alterações em um novo perfil.");
  const result = await api("/api/presets/apply",{id:$("profilesList").value});
  await profiles();
  if (active().id !== result.active) throw Error("O perfil ativo mudou. Confira novamente.");
  message("Perfil aplicado às próximas revisões. Versão " + active().id + ".");
});

function exportReport(t) {
  const lines = ["VulnLab · "+title(t), label(t),date(t.created), t.source.name, t.text, "Perfil " + t.profile + " v" + t.version];
  for (const doc of t.manifest) lines.push(doc.id+" · "+doc.state+" · SHA-256 "+doc.hash);
  for (const [role,claims] of Object.entries(t.results)) {
    lines.push("", app.profiles.roles[role]);
    for (const c of claims) lines.push("IA · "+(c.model_status || c.status)+" · "+c.claim, supportText(c),
      c.verified ? c.doc+" ("+c.start+"–"+c.end+") "+c.quote : c.gap);
  }
  if (t.agreement) lines.push("",agreementText(t.agreement), ...t.agreement.divergences);
  if (t.decision) lines.push("",decisions[t.decision], t.note);
  lines.push(t.evidence_confirmed ? "Apoio confirmado pela pessoa responsável." : "Sem confirmação humana do apoio das citações.");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([lines.join("\n")],{type:"text/plain;charset=utf-8"}));
  link.download = "revisao-" + t.id + (t.demo ? "-demonstracao":"") + ".txt";
  link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 2000);
}
function show(t, focus = false) {
  app.detail = t;
  const el = $("detail");
  el.hidden = false; $("composer").hidden = true; el.replaceChildren();
  const h = make("h1",title(t)); h.tabIndex = -1;
  const top = make("div",undefined,"title");
  top.append(h, make("span",label(t), "tag"+(t.status === "error" ? " bad" : t.status.startsWith("awaiting") ? " warn":"")));
  el.append(top,make("p",t.source.name+" · "+date(t.created)+" · "+t.profile+" v"+t.version,"intro"));
  if (t.demo) el.append(make("div","Demonstração com documentos e pareceres fictícios. Nenhuma chamada de IA.","box warn"));
  if (t.target==="diagnostic") el.append(make("div","Teste de conexão com dados fictícios e provedor real. O consumo entra no orçamento do projeto. O resultado serve apenas para diagnóstico.","box warn"));
  if (t.status === "error") el.append(make("div",t.message+" Os resultados parciais não formam um parecer final.","box bad"));
  if (t.status === "awaiting_approval") {
    el.append(make("h2","Conferir dados e destinos"), make("p","Objetivo da revisão","hint"),make("blockquote",t.text));
    const dest = make("div");
    for (const [key,s] of Object.entries(t.models)) {
      dest.append(make("p",app.profiles.roles[key]+" · "+(t.demo ? "simulação local" : s.model+" · "+s.url),"intro"));
    }
    el.append(dest);
    const b = t.budget;
    if (!t.demo) el.append(make("p","Até "+b.stages+" etapas, "+b.attempts+" tentativas por etapa e "+
      b.output+" tokens de saída por chamada. Prazo de "+b.seconds+" s. A síntese recebe também os pareceres anteriores. Pode haver cobrança.","hint"));
  }
  if (!t.demo && t.budget?.limits) {
    const cap = t.budget.limits;
    el.append(make("p","Limites da prévia · "+cap.calls+" chamadas · "+
      (cap.review_usd == null ? "sem teto por revisão" : usd(cap.review_usd)+" por revisão")+" · "+
      (cap.month_usd == null ? "sem teto mensal" : usd(cap.month_usd)+" por mês")+
      ". Prevalece o limite mais restritivo. Valores estimados.","hint"));
  }
  const manifest = section(el,"Cobertura dos documentos · "+t.manifest.length);
  manifest.open = t.status === "awaiting_approval";
  for (const d of t.manifest) {
    manifest.append(make("p",d.id+" · "+d.name+" · "+d.state+(d.reason ? " ("+d.reason+")" : "")));
    manifest.append(make("p",d.chars+" de "+d.total+" caracteres · "+d.lines+" linhas · hash "+d.hash.slice(0,12),"hint"));
    if (t.documents?.[d.id]) section(manifest,"Ver texto de "+d.id).append(make("pre",t.documents[d.id]));
  }
  if (t.status === "awaiting_approval") {
    const form = make("form");
    const actions = make("div",undefined,"actions");
    const ok = make("button",t.demo ? "Executar demonstração" : "Autorizar envio da revisão #"+t.id,"primary");
    ok.dataset.confirm = "true"; ok.disabled = !app.online;
    const back = btn("Cancelar revisão",()=>mutate(t,"cancel",{}));
    if (!t.demo) {
      const check=make("input");check.type="checkbox";check.required=true;check.id="consentSend";
      const row=make("div",undefined,"check");
      const l=make("label","Conferi o conteúdo e autorizo seu envio apenas aos destinos acima.");
      l.htmlFor=check.id;row.append(check,l);form.append(row);
    }
    actions.append(ok,back); form.append(actions);
    form.onsubmit=e=>{e.preventDefault();mutate(t,"approve",{approval_id:t.approval_id,
       [t.demo ? "confirm_demo":"confirm_send"]:true});};
    el.append(form);
  }
  if (["running","queued"].includes(t.status)) {
    const live = make("p",t.stage === "queued" ? "Aguardando na fila." : "Etapa atual · "+app.profiles.roles[t.stage],"box soft");
    live.setAttribute("role","status");el.append(live);
  }
  timeline(el,t);
  if (t.metrics.length) {
    const metrics=section(el,"Modelos e consumo · "+t.metrics.length+" etapas");
    for (const m of t.metrics) {
      const x=make("div",undefined,"metric");
      x.append(make("b",app.profiles.roles[m.role]));
      if (t.demo) x.append(make("p","Simulado · sem cobrança","hint"));
      else {
        x.append(make("p",m.provider+" · solicitado "+m.requested+" · informado "+(m.served || "não informado")));
        const usage=m.input == null ? "Tokens não informados" : m.input+" tokens de entrada e "+m.output+" de saída";
        x.append(make("p",usage+" · "+m.attempts+" tentativa(s) · "+m.ms+" ms · "+
          (m.usd == null ? "Custo indisponível" : "Estimativa em USD "+m.usd.toFixed(6)),"hint"));
      }
      metrics.append(x);
    }
  }
  if (t.agreement) {
    const box=make("div",agreementText(t.agreement), "box "+(t.agreement.divergences.length ? "warn" : "soft"));
    for (const text of t.agreement.divergences) box.append(make("p","Divergência · "+text));
    el.append(box);
  }
  if (Object.keys(t.results).length) el.append(make("p","Confira cada conclusão no contexto. A presença das palavras citadas não garante o sentido atribuído pela IA.","intro"));
  let first = true;
  for (const key of ["consolidator","reviewer","auditor2_shadow"]) {
    const claims=t.results[key];
    if (!claims) continue;
    const block=section(el,app.profiles.roles[key]+" · "+claims.length+(claims.length===1?" afirmação":" afirmações"));
    block.open = first;
    first = false;
    for (const c of claims) {
      const div=make("div",undefined,"evidence");
      const statement=make("div"), proof=make("div");
      statement.append(make("span","Parecer da IA · "+(c.model_status || c.status),"tag"+(c.status==="sustentada"?"":" warn")),make("p",c.claim));
      proof.append(make("b",supportText(c)));
      if (c.verified) proof.append(make("blockquote",c.quote), make("small",c.doc+" · linhas "+c.start+" a "+c.end));
      else proof.append(make("p",c.gap,"hint"));
      div.append(statement,proof);
      block.append(div);
    }
  }
  if (t.status === "awaiting_decision") {
    const form=make("form"), sel=make("select"), note=make("textarea");
    sel.required=true;sel.add(new Option("Escolha uma decisão",""));
    for (const [v,k] of Object.entries(decisions)) sel.add(new Option(k,v));
    note.maxLength=2000;note.rows=2;
    for (const [text,x] of [["Sua decisão",sel],["Nota local (opcional)",note]]) {
      const l=make("label",text);l.append(x);form.append(l);
    }
    const check=make("input");check.type="checkbox";check.id="humanEvidence";
    const ack=make("div",undefined,"check"), lab=make("label","Conferi o contexto e confirmo o apoio documental das conclusões que vou relatar.");
    lab.htmlFor=check.id;ack.append(check,lab);ack.hidden=true;form.append(ack);
    sel.onchange=()=>{ack.hidden=sel.value!=="reportar";check.required=!ack.hidden;check.checked=false;};
    if (!Object.values(t.results).flat().some(c=>c.verified)) {
      sel.querySelector('[value="reportar"]').disabled=true;
      form.append(make("p","Sem citação localizada, a preparação de relatório fica indisponível.","hint"));
    }
    const b=make("button","Registrar decisão da revisão #"+t.id,"primary");
    b.dataset.confirm="true";b.disabled=!app.online;
    const foot=make("div",undefined,"foot");
    foot.append(make("p","Esta decisão fica no painel. Nenhum relatório é enviado."),b);
    form.append(foot);form.onsubmit=e=>{e.preventDefault();mutate(t,"decision",{decision:sel.value,note:note.value,confirm_evidence:check.checked});};
    el.append(form);
  }
  if(t.decision) el.append(make("p",decisions[t.decision]+(t.evidence_confirmed?" · Apoio confirmado pelo responsável":"")+(t.note?" · "+t.note:""),"box soft"));
  const actions=make("div",undefined,"actions");
  if (["done","simulated","awaiting_decision"].includes(t.status))
    actions.append(btn("Baixar parecer",()=>exportReport(t)));
  actions.append(btn("Nova revisão",resetComposer,"link"));
  el.append(actions);
  info();
  if(focus) focusTitle("detail");
}
function openTask(t) {
  app.selected=t.id; app.seq++;
  history.replaceState(null,"","?revisao="+t.id);
  view("reviews",false);
  app.rows=[t,...app.rows.filter(row=>row.id!==t.id)].map(({id,status,created,updated,target,demo})=>({id,status,created,updated,target,demo})).sort((a,b)=>b.id-a.id);
  historyList();show(t,true);schedule();
}
async function select(id) {
  if(app.pending) return;
  const seq=++app.seq;
  message("");
  try {
    const t=await api("/api/tasks/"+id);
    if(seq===app.seq) openTask(t);
  } catch(e){if(seq===app.seq) message(e.message,true);}
}
function mutate(t,path,body) {
  if (app.selected!==t.id || !app.online || app.detail!==t) return;
  action(async()=>{
    const result=await api("/api/tasks/"+t.id+"/"+path, body);
    if(app.selected===t.id) openTask(result);
    else await refresh();
  });
}
$("create").onsubmit=e=>{
  e.preventDefault();
  action(async()=>{
    const demo=$("demo").checked;
    if (!demo && !app.source) throw Error("Não há engajamento verificado. Confira as configurações ou use a demonstração.");
    if (!app.idem) app.idem=newKey();
    const t=await api("/api/tasks",{agent:$("mode").value,text:$("objective").value,
      demo, confirm_local_review:demo || $("local").checked,version:active().id,
      snapshot:app.source?.snapshot || ""},app.idem);
    app.idem=null;
    $("objective").value=""; $("local").checked=false;
    openTask(t);
  });
};
function schedule() {
  clearTimeout(app.timer);
  const busy=app.dashboard?.active || ["running","queued"].includes(app.detail?.status);
  app.timer=setTimeout(refresh,document.hidden ? 30000 : !app.online ? 5000 : liveConnected ? 60000 : busy ? 2000 : 20000);
}
async function refresh() {
  const cycle=++app.refresh, seq=app.seq, offline=!app.online;
  try {
    const data=await api("/api/reviews/overview?compact=1");
    if (!app.profiles || (data.profile!==app.profiles.active && !app.modified)) await profiles();
    if (cycle!==app.refresh || seq!==app.seq || app.pending) return;
    app.source=data.source;info();
    updateDashboard(data);
    if (JSON.stringify(app.rows)!==JSON.stringify(data.tasks)) {
      app.rows=data.tasks;historyList();
    }
    const item=app.rows.find(t=>t.id===app.selected);
    if (app.selected && (offline || !item || item.updated!==app.detail?.updated || app.detail?.status==="running")) {
      const t=await api("/api/tasks/"+app.selected);
      if(seq!==app.seq || cycle!==app.refresh || app.pending) return;
      if(t.updated!==app.detail?.updated || t.events?.length!==app.detail?.events?.length) show(t);
    }
    if (offline) message("");
    connection(true);
  } catch(e) { connection(false);message(e.message,true); }
  finally {if(cycle===app.refresh) schedule();}
}
