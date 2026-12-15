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
 p.on('pageerror',e=>errors.push(e.message));
 const bridge=require('node:child_process').spawn('python',['-X','utf8',path.join(__dirname,'bridge.py')],{stdio:['pipe','pipe','inherit']});
 const queue=[];require('node:readline').createInterface({input:bridge.stdout}).on('line',s=>queue.shift()(JSON.parse(s)));
 b.on('disconnected',()=>bridge.stdin.end());
 await p.route('**/*',async r=>{
    const q=r.request(),url=new URL(q.url());
    if(url.origin!=='http://127.0.0.1:51374'){remote.push(q.url());return r.abort()}
    const data=await new Promise(resolve=>{queue.push(resolve);bridge.stdin.write(JSON.stringify({path:url.pathname+url.search,headers:q.headers(),method:q.method(),body:q.postData()})+'\n');});
    if(data.status>=400)console.log('API',data.status,url.pathname,Buffer.from(data.body,'base64').toString().slice(0,200));
    await r.fulfill({...data,body:Buffer.from(data.body,'base64')});
 });
 const btn=name=>p.getByRole('button',{name,exact:true});
 const size=async tag=>{
  const v=await p.evaluate(()=>({w:innerWidth,h:innerHeight,page:document.documentElement.scrollWidth,end:Math.round(document.querySelector('#start').getBoundingClientRect().bottom)}));
  console.log(tag,v); assert.equal(v.w,v.page);return v;
 };
 for(const [width,height] of [[1440,900],[1366,768],[768,1024],[390,844],[320,640]]){
  await p.setViewportSize({width,height});
  await p.goto('http://127.0.0.1:51374/');
  await p.locator('#connection.ok').waitFor();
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
   const [download]=await Promise.all([p.waitForEvent('download'),btn('Baixar parecer').click()]);
   assert.ok(download.suggestedFilename().includes('demonstracao'));
   await p.reload();await p.locator('#detail h1').waitFor();
   assert.ok((await p.locator('#detail h1').innerText()).startsWith('#'+id+' '));
   await p.click('#new');await p.locator('#objective').waitFor();
   await p.check('#demo');await p.fill('#objective','Conferência de outro documento');
   await p.click('#start');await p.locator('#detail form').waitFor();
   assert.ok((await p.locator('#detail h1').innerText()).startsWith('#'+(id+1)+' '));
   await btn('Cancelar revisão').click();
   await p.locator('#detail .tag').getByText('Cancelada').or(p.getByText('Cancelada',{exact:true})).first().waitFor();
   await p.locator('#history button[data-task="'+id+'"]').focus();await p.keyboard.press('Enter');
   await p.locator('#detail h1').filter({hasText:'#'+id+' '}).waitFor();
  }
  await btn('Relatórios').click();await p.fill('#search','nada-aqui');await p.locator('#reportList .empty').waitFor();await size('Relatórios');
  await btn('Configurações').click();await size('Configurações');
  if(width===1366) {
    await p.fill('#name','Versão de teste '+Date.now());
    await p.click('#save');await p.locator('#feedback').waitFor();
    assert.ok((await p.locator('#feedback').innerText()).includes('continua'));
  }
  await p.click('#theme');await p.click('#theme');
 }
 await p.setViewportSize({width:1366,height:768});
 await p.goto('http://127.0.0.1:51374/');
 await p.locator('#connection.ok').waitFor();
 await p.fill('#objective','Validar esse parecer');await p.check('#local');await p.click('#start');
 await p.locator('#consentSend').waitFor();
 const number=new URL(p.url()).searchParams.get('revisao');
 await btn('Configurações').click();await p.selectOption('#profilesList','2');
 await p.click('#apply');await p.locator('#feedback').filter({hasText:'Perfil aplicado'}).waitFor();
 await btn('Revisões').click();
 assert.match(await p.locator('#detail .intro').first().innerText(),/v1$/);
 await p.check('#consentSend');
 await p.evaluate(()=>window.dispatchEvent(new Event('offline')));
 assert.ok(await p.locator('[data-confirm]').isDisabled());
 await p.evaluate(()=>window.dispatchEvent(new Event('online')));
 await p.locator('#connection.ok').waitFor();
 assert.equal(number,new URL(p.url()).searchParams.get('revisao'));
 await p.locator('[data-confirm]').click();
 await p.locator('#detail select').waitFor();
 await p.selectOption('#detail select','arquivar');
 await p.fill('#detail textarea','Nota de teste');
 await p.locator('[data-confirm]').click();
 await p.locator('#detail .tag').first().filter({hasText:'Decisão registrada'}).waitFor();
 await p.click('#new');assert.match(await p.locator('#profile').innerText(),/versão 2$/);
 console.log({errors,remote});assert.equal(errors.length+remote.length,0);
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
