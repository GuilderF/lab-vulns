"use strict";

const mapLabels = {conflict:"Divergências",gap:"Lacunas",match:"Coincidências",single:"Sem par"};
const nodeLabels = {conflict:"Divergência",gap:"Evidência incompleta",match:"Mesmo parecer",single:"Sem par"};
function mapButton(text, active, onclick, key, parent) {
  const b=btn(text,onclick);
  b.setAttribute("aria-pressed",String(active));
  b.dataset.key=key;
  parent.append(b);
  return b;
}
function openEvidenceMap(task) {
  const dialog=$("evidenceMap"), rows=task.evidence_map;
  let doc="", filter="", selected=rows.find(s=>s.state==="conflict")?.id || rows[0]?.id;
  const references=(row,key)=>row.opinions.some(o=>o.doc===key);
  const color=state=>state==="conflict"?" bad":state==="gap"?" warn":"";
  $("mapInfo").textContent=title(task)+" · "+(task.demo?"Dados fictícios":task.source.name);
  const update=(active)=>{
    for(const id of ["mapFilters","mapDocuments","mapStatements","mapOpinions"])$(id).replaceChildren();
    const choices={all:"Todas",...mapLabels};
    for(const [key,text] of Object.entries(choices)){
      const kind=key==="all"?"":key, n=rows.filter(r=>!kind||r.state===kind).length;
      const b=mapButton(text+" · "+n,filter===kind,()=>{
        filter=kind;doc="";selected=null;update("filter-"+key);
      },"filter-"+key,$("mapFilters"));
      b.disabled=n===0;
    }
    const visible=rows.filter(r=>!filter||r.state===filter);
    const matches=visible.filter(r=>!doc||references(r,doc));
    if(!matches.some(s=>s.id===selected))selected=matches[0]?.id;
    const item=matches.find(s=>s.id===selected);
    $("docChoice").replaceChildren(new Option("Todos os documentos",""));
    $("claimChoice").replaceChildren();
    $("claimChoice").disabled=!item;
    if(!item)$("claimChoice").add(new Option("Sem citação neste filtro",""));
    mapButton("Todos · "+visible.length,!doc,()=>{doc="";update("docs");},"docs",$("mapDocuments"));
    for(const d of task.manifest){
      const n=visible.filter(s=>references(s,d.id)).length;
      $("docChoice").add(new Option(d.id+" · "+d.name+" · "+n+(n===1?" vínculo":" vínculos"),d.id));
      const b=mapButton(d.id,doc===d.id,()=>{doc=d.id;update(d.id);},d.id,$("mapDocuments"));
      b.append(make("small",d.name),make("small",d.state+" · "+n+(n===1?" vínculo":" vínculos")));
      if(item && references(item,d.id)) b.classList.add("linked");
    }
    if(!item) $("mapStatements").append(make("p","Nenhuma citação ligada a este documento no filtro atual.","empty"));
    for(const row of matches){
      $("claimChoice").add(new Option(row.id+" · "+nodeLabels[row.state]+" · "+row.claim,row.id));
      const b=mapButton("",selected===row.id,()=>{selected=row.id;update(row.id);},row.id,$("mapStatements"));
      b.append(make("span",row.id+" · "+nodeLabels[row.state],"tag"+color(row.state)),make("span",row.claim));
    }
    const panel=$("mapOpinions");
    $("docChoice").value=doc;
    $("claimChoice").value=selected||"";
    if(item){
      panel.append(make("p",item.id+" · "+item.claim,"map-claim"));
      for(const opinion of item.opinions){
        const tile=make("article",undefined,"opinion");
        tile.append(make("b",app.profiles.roles[opinion.role]),make("span",opinion.classification,
          "tag"+(opinion.classification==="sustentada"?"":" warn")));
        if(opinion.doc){
          const lines=opinion.start===opinion.end?"linha "+opinion.start:"linhas "+opinion.start+" a "+opinion.end;
          tile.append(make("blockquote",opinion.quote),make("small",opinion.doc+" · "+lines+" · "+supportText({verified:true,support:opinion.support})));
        }else tile.append(make("p","Sem citação verificável.","hint"));
        panel.append(tile);
      }
    }else panel.append(make("p","Escolha outro documento ou filtro.","empty"));
    if(active) {
      const b=Array.from(dialog.querySelectorAll("[data-key]")).find(el=>el.dataset.key===active);
      b?.focus({preventScroll:true});
      if(matchMedia("(max-width: 760px)").matches && active.startsWith("A"))
        panel.scrollIntoView({block:"nearest"});
    }
  };
  $("docChoice").onchange=()=>{doc=$("docChoice").value;update();};
  $("claimChoice").onchange=()=>{selected=$("claimChoice").value;update();};
  update();dialog.showModal();dialog.scrollTop=0;
  dialog.onclose=()=>{
    for(const id of ["mapFilters","mapDocuments","mapStatements","mapOpinions","claimChoice","docChoice"])$(id).replaceChildren();
    $("docChoice").onchange=$("claimChoice").onchange=null;
    dialog.onclose=null;
    $("mapInfo").textContent="";
  };
}
$("closeMap").onclick=()=>$("evidenceMap").close();

function addReportControls(el,t) {
  const box=make("section",undefined,"report-tools");
  const controls=make("div",undefined,"actions");
  const map=btn("Mapa de evidências",()=>openEvidenceMap(t),"primary");
  const format=make("select");format.id="exportFormat";format.setAttribute("aria-label","Formato do parecer");
  for(const [key,text] of [["pdf","PDF"],["md","Markdown"],["json","JSON"],["txt","Texto"]])
    format.add(new Option(text,key));
  const download=btn("Baixar parecer",async()=>{
    if(download.disabled)return;
    download.disabled=true;
    const kind=format.value;
    try{
      const resp=await fetch("/api/tasks/"+t.id+"/export/"+kind,{cache:"no-store"});
      if(!resp.ok)throw Error((await resp.json().catch(()=>null))?.error||"Não foi possível baixar o parecer.");
      const blob=await resp.blob();
      if(app.detail!==t)return;
      const link=make("a");link.href=URL.createObjectURL(blob);
      link.download="revisao-"+t.id+(t.demo?"-demonstracao":"")+"."+kind;
      link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000);
    }catch(e){message(e.message,true);}
    finally{download.disabled=false;}
  });
  const pair=make("div",undefined,"download-options");pair.append(format,download);
  controls.append(map,pair);
  const count=t.evidence_map.filter(r=>r.state==="conflict").length;
  const caption=make("p",plural(count,"divergência")+" entre revisor e auditor. O arquivo inclui objetivo, afirmações e citações. As notas locais ficam de fora.","hint");
  box.append(controls,caption);el.append(box);
}

let policySeq=0, confirmedPolicy=null;
function invalidatePolicy() {
  ++policySeq;confirmedPolicy=null;
  $("confirmPolicy").hidden=true;$("ackPolicy").checked=false;$("savePolicy").disabled=true;
}
async function loadPrivacy() {
  invalidatePolicy();const seq=policySeq;
  $("retention").hidden=true;
  try{
    const data=await api("/api/reviews/privacy");
    if(seq!==policySeq)return;
    $("encryption").className="box "+(data.encrypted||demoOnly?"soft":"warn");
    $("encryption").textContent=demoOnly?"O banco da demonstração é temporário.":data.encrypted?
      "Criptografia ativa para os textos das revisões. Os índices, eventos e totais de consumo permanecem legíveis.":
      "Textos armazenados sem criptografia do aplicativo. Para protegê-los, configure REVIEW_DATA_KEY no servidor conforme o guia de revisão.";
    $("retentionProject").textContent=demoOnly?"Os prazos reais não são alterados na demonstração.":data.source?
      data.source.name+" · Prazos do projeto ativo. O descarte mantém apenas metadados, eventos e consumo. Os arquivos originais e backups permanecem intactos.":
      "Selecione um projeto válido para configurar os prazos.";
    if(!data.source||demoOnly)return;
    $("retention").dataset.project=data.source.code;$("retention").dataset.snapshot=data.source.snapshot;
    $("closedDays").value=data.policy.closed_days??"";
    $("previewDays").value=data.policy.preview_days??"";
    $("retention").hidden=false;
  }catch(e){if(seq===policySeq)$("encryption").textContent=e.message;}
}
$("closedDays").oninput=$("previewDays").oninput=invalidatePolicy;
$("ackPolicy").onchange=()=>{$("savePolicy").disabled=!$("ackPolicy").checked||!confirmedPolicy;};
$("retention").onsubmit=e=>{
  e.preventDefault();invalidatePolicy();
  const seq=policySeq;
  const days=id=>$(id).value===""?null:$(id).valueAsNumber;
  const body={...$("retention").dataset,closed_days:days("closedDays"),preview_days:days("previewDays")};
  action(async()=>{
    const preview=await api("/api/reviews/privacy",body);
    if(seq!==policySeq)return;
    confirmedPolicy={...body,confirmation:preview.confirmation,confirm:true};
    $("policyImpact").textContent="Descarte imediato em "+plural(preview.count,"registro")+
      ". Depois, o painel aplicará automaticamente os prazos definidos ao acessar o banco. Prazos em branco desativam o descarte.";
    $("confirmPolicy").hidden=false;
  });
};
$("savePolicy").onclick=()=>action(async()=>{
  if(!confirmedPolicy || !$("ackPolicy").checked)return;
  const body=confirmedPolicy;invalidatePolicy();
  const saved=await api("/api/reviews/privacy",body);
  message("Política de retenção atualizada. Conteúdo removido em "+plural(saved.count,"registro")+".");
  await loadPrivacy();
});
