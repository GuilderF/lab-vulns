const {chromium}=require('playwright');
const path=require('node:path');
const output=process.env.REVIEW_SCREENSHOTS;
const assert=require('node:assert/strict');
(async()=>{
 const b=await chromium.launch({headless:true,executablePath:process.env.REVIEW_BROWSER,args:['--disable-background-networking','--disable-sync','--no-first-run']});
 try{
 const ctx=await b.newContext({httpCredentials:{username:'demo',password:'apenas-teste'},locale:'pt-BR',acceptDownloads:true});
 const p=await ctx.newPage();
 p.setDefaultTimeout(18000);
 const errors=[],remote=[];
 let live=false, onConnect, releaseEvent;
 const connected=new Promise(resolve=>{onConnect=resolve;});
 const release=new Promise(resolve=>{releaseEvent=resolve;});
 p.on('pageerror',e=>errors.push(e.message));
 const bridge=require('node:child_process').spawn('python',['-X','utf8',path.join(__dirname,'bridge.py')],{stdio:['pipe','pipe','inherit']});
 const queue=[];require('node:readline').createInterface({input:bridge.stdout}).on('line',s=>queue.shift()(JSON.parse(s)));
 b.on('disconnected',()=>bridge.stdin.end());
 await p.route('**/*',async r=>{
    const q=r.request(),url=new URL(q.url());
    if(url.origin!=='http://127.0.0.1:51374'){remote.push(q.url());return r.abort()}
    if(url.pathname==='/api/reviews/events'){
      if(!live)return r.fulfill({status:204}); // verifica também o fallback
      live=false;onConnect();await release;
    }
    const data=await new Promise(resolve=>{queue.push(resolve);bridge.stdin.write(JSON.stringify({path:url.pathname+url.search,headers:q.headers(),method:q.method(),body:q.postData()})+'\n');});
    if(data.status>=400)console.log('API',data.status,url.pathname,Buffer.from(data.body,'base64').toString().slice(0,200));
    await r.fulfill({...data,body:Buffer.from(data.body,'base64')});
 });
 const btn=name=>p.getByRole('button',{name,exact:true});
 const nav=async name=>{
   if(await p.locator('#menu').isVisible()) await p.click('#menu');
   await btn(name).click();
 };
 const size=async tag=>{
  const v=await p.evaluate(()=>({w:innerWidth,h:innerHeight,page:document.documentElement.scrollWidth,end:Math.round(document.querySelector('#start').getBoundingClientRect().bottom)}));
  console.log(tag,v); assert.equal(v.w,v.page);return v;
 };
 for(const [width,height] of [[1440,900],[1366,768],[768,1024],[390,844],[320,640]]){
  await p.setViewportSize({width,height});
  await p.goto('http://127.0.0.1:51374/');
  await p.locator('#connection.ok').waitFor();
  await size('Visão geral');
  if(output)await p.screenshot({path:path.join(output,'dashboard-'+width+'.png'),fullPage:true});
  await p.click('#begin');
  await p.fill('#objective','Confira se a revisão de dezembro está documentada.');
  const v=await size('Form');assert.ok(v.end<=height,"Botão fora da tela");
  if(output)await p.screenshot({path:path.join(output,'live-'+width+'.png')});
  await p.click('#showModels');await p.keyboard.press('Escape');
  assert.equal(await p.evaluate(()=>document.activeElement.id),'showModels');
  if (width===1440 || width===390) {
   await p.check('#demo');await p.click('#start');await p.locator('#detail form').waitFor();
   const id=Number(new URL(p.url()).searchParams.get('revisao'));
   assert.ok(id);await size('Prévia');assert.ok((await p.locator('#detail h1').innerText()).startsWith('#'+id+' '));
   await btn('Executar demonstração').click();
   await p.locator('#detail').getByText('Baixar parecer').waitFor();
   assert.ok((await p.locator('#detail').innerText()).includes('sustentada'));
   await size('Parecer'); if(output)await p.screenshot({path:path.join(output,'review-'+width+'.png'),fullPage:true});
   await btn('Mapa de evidências').click();
   await p.locator('#mapOpinions .opinion').first().waitFor();
   assert.equal(await p.locator('#mapOpinions .opinion').count(),2);
   assert.match(await p.locator('#mapOpinions').innerText(),/contradita/);
   const fits=await p.locator('#evidenceMap').evaluate(el=>el.scrollWidth<=el.clientWidth);
   assert.ok(fits,'O mapa ultrapassou a largura do diálogo');
   if(output)await p.screenshot({path:path.join(output,'evidence-'+width+'.png')});
   if(width===390){
     await p.setViewportSize({width:320,height:640});
     assert.ok(await p.locator('#evidenceMap').evaluate(el=>el.scrollWidth<=el.clientWidth));
     await p.selectOption('#claimChoice','A03');
     assert.match(await p.locator('#mapOpinions').innerText(),/Sem citação/);
     await p.setViewportSize({width,height});
   }
   await p.click('[data-key="filter-conflict"]');assert.equal(await p.locator('#mapStatements button').count(),1);
   if(width<=760)await p.selectOption('#docChoice','D02');
   else await p.click('[data-key="D02"]');
   assert.match(await p.locator('#mapOpinions').innerText(),/D02/);
   await p.click('[data-key="filter-gap"]');assert.match(await p.locator('#mapOpinions').innerText(),/Sem citação/);
   await p.keyboard.press('Escape');await p.locator('#evidenceMap').waitFor({state:'hidden'});
   for(const kind of ['pdf','md','json','txt']){
    await p.selectOption('#exportFormat',kind);
    const [download]=await Promise.all([p.waitForEvent('download'),btn('Baixar parecer').click()]);
    assert.ok(download.suggestedFilename().endsWith('demonstracao.'+kind));
    assert.equal(await download.failure(),null);
    if(output && width===1440)await download.saveAs(path.join(output,'example.'+kind));
   }
   await p.reload();await p.locator('#detail h1').waitFor();
   assert.ok((await p.locator('#detail h1').innerText()).startsWith('#'+id+' '));
   await p.click('#new');await p.locator('#objective').waitFor();
   await p.check('#demo');await p.fill('#objective','Conferência de outro documento');
   await p.click('#start');await p.locator('#detail form').waitFor();
   assert.ok((await p.locator('#detail h1').innerText()).startsWith('#'+(id+1)+' '));
   await btn('Cancelar revisão').click();
   await p.locator('#detail .title .tag').filter({hasText:'Cancelada'}).waitFor();
   await p.locator('#history button[data-task="'+id+'"]').focus();await p.keyboard.press('Enter');
   await p.locator('#detail h1').filter({hasText:'#'+id+' '}).waitFor();
  }
  await nav('Histórico');await p.fill('#historyQuery','nada-aqui');await p.locator('#archiveList .empty').waitFor();await size('Histórico');
  await p.click('#clearFilters');
  await nav('Relatórios');await p.fill('#search','nada-aqui');await p.locator('#reportList .empty').waitFor();await size('Relatórios');
  await nav('Central de IA');await p.locator('#callCap').waitFor();await size('Central de IA');
  await nav('Configurações');await size('Configurações');
  if(width===1366) {
    await p.locator('#closedDays').waitFor();
    await p.fill('#closedDays','30');await p.click('#reviewPolicy');
    await p.locator('#confirmPolicy').waitFor();
    assert.ok(await p.locator('#savePolicy').isDisabled());
    await p.fill('#closedDays','45');assert.ok(await p.locator('#confirmPolicy').isHidden());
    await p.click('#reviewPolicy');await p.check('#ackPolicy');await p.click('#savePolicy');
    await p.locator('#feedback').filter({hasText:'Política de retenção atualizada'}).waitFor();
    await p.selectOption('#provider-reviewer','local');
    assert.ok(await p.locator('#apply').isDisabled());await p.selectOption('#provider-reviewer','custom');
    await p.fill('#name','Revisão interna');
    await p.click('#save');await p.locator('#feedback').waitFor();
    assert.ok((await p.locator('#feedback').innerText()).includes('continua'));
  }
  await p.click('#theme');await p.click('#theme');
 }
 await p.setViewportSize({width:1366,height:768});
 await p.goto('http://127.0.0.1:51374/');
 await p.locator('#connection.ok').waitFor();
 await p.click('#begin');
 await p.fill('#objective','Validar esse parecer');await p.check('#local');await p.click('#start');
 await p.locator('#consentSend').waitFor();
 const number=new URL(p.url()).searchParams.get('revisao');
 await btn('Configurações').click();await p.selectOption('#profilesList','2');
 await p.click('#apply');await p.locator('#feedback').filter({hasText:'Perfil aplicado'}).waitFor();
 await btn('Revisões').click();
 assert.match(await p.locator('#detail .intro').first().innerText(),/v1$/);
 await p.check('#consentSend');
 await p.evaluate(()=>window.dispatchEvent(new Event('offline')));
 assert.ok(await p.locator('#detail [data-confirm]').isDisabled());
 await p.evaluate(()=>window.dispatchEvent(new Event('online')));
 await p.locator('#connection.ok').waitFor();
 assert.equal(number,new URL(p.url()).searchParams.get('revisao'));
 await p.locator('#detail [data-confirm]').click();
 await p.locator('#detail form select').waitFor();
 await p.locator('#detail summary').filter({hasText:"Linha do tempo"}).click();
 await p.locator('.timeline li').first().waitFor();
 await p.selectOption('#detail form select','reportar');
 assert.ok(await p.locator('#humanEvidence').isVisible());
 await p.selectOption('#detail form select','arquivar');
 await p.fill('#detail textarea','Nota de teste');
 await p.locator('#detail [data-confirm]').click();
 await p.locator('#detail .tag').first().filter({hasText:'Decisão registrada'}).waitFor();
 await p.click('#new');assert.match(await p.locator('#profile').innerText(),/versão 2$/);
 await nav('Central de IA');await p.locator('#usageCards .metric').first().waitFor();
 await p.fill('#callCap','4');await p.click('#saveLimits');
 await p.locator('#feedback').filter({hasText:'Limites salvos'}).waitFor();
 await p.click('#testConnection');
 await p.locator('#consentSend').waitFor();
 assert.match(await p.locator('#detail h1').innerText(),/Teste de conexão/);
 await p.check('#consentSend');await p.locator('#detail [data-confirm]').click();
 await p.locator('#detail .title .tag').filter({hasText:'Conexão testada'}).waitFor();
 await nav('Central de IA');await p.locator('#usageCards .metric').first().waitFor();
 await p.click('#seeComparison');await p.locator('#comparison').filter({hasText:'equivalentes'}).waitFor();
 await nav('Visão geral');await p.waitForFunction(()=>Number(document.getElementById("total").textContent)>=6);
 await p.locator('#go-total').click();
 await p.locator('#archiveList .task-row').first().waitFor();
 await p.keyboard.press('Control+k');assert.equal(await p.evaluate(()=>document.activeElement.id),'historyQuery');
 live=true;
 await p.goto('http://127.0.0.1:51374/');
 await Promise.race([connected,p.waitForTimeout(5000).then(()=>{throw Error('EventSource não iniciou')})]);
 await p.locator('#total').filter({hasText:'6'}).waitFor();
 const created=await p.evaluate(async()=>{
   const r=await fetch('/api/tasks',{method:'POST',headers:{'Content-Type':'application/json','Idempotency-Key':'evento-externo'},
     body:JSON.stringify({agent:'reviewer',text:'Teste de atualização',demo:true,version:'2',confirm_local_review:true})});
   return r.status;
 });
 assert.equal(created,201);
 releaseEvent();
 await p.locator('#total').filter({hasText:'7'}).waitFor({timeout:5500});
 assert.equal(await p.locator('#waiting').innerText(),'1');
 if(output)await p.screenshot({path:path.join(output,'overview-full.png'),fullPage:true});
 await p.click('#pending');await p.locator('#archiveList .task-row').filter({hasText:'#7'}).waitFor();
 assert.equal(await p.locator('#archiveList .task-row').count(),1);
 await nav('Central de IA');await p.locator('#usageCards .metric').first().waitFor();
 if(output)await p.screenshot({path:path.join(output,'central-full.png'),fullPage:true});
 await p.click('#collapse');assert.ok(await p.locator('body.folded').count());await p.click('#collapse');
 await nav('Visão geral');await p.setViewportSize({width:390,height:844});
 if(output)await p.screenshot({path:path.join(output,'overview-mobile.png'),fullPage:true});
 // O segundo EventSource recebe 204. Avança o relógio do navegador até o fallback.
 await p.waitForFunction(()=>!liveConnected);
 await p.clock.install();
 await p.evaluate(()=>schedule());
 const cancelled=await p.evaluate(async()=>{
   const r=await fetch('/api/tasks/7/cancel',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
   return r.status;
 });
 assert.equal(cancelled,200);
 await p.clock.fastForward(21000);
 await p.waitForFunction(()=>document.getElementById('waiting').textContent==='0',null,{timeout:6000});
 await size('Após reconexão');
 console.log({errors,remote});assert.equal(errors.length+remote.length,0);
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
