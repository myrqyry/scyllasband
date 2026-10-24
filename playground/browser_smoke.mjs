/**
 * On the development desktop: node playground/browser_smoke.mjs
 * Requires a running Scylla Lab on 127.0.0.1:4336 and Chrome Beta.
 * Exercises the real browser, real two-take synthesis, opt-in Auto and blind reveal.
 * Does not persist rendered WAVs or alter existing sessions.
 */
import {spawn} from 'node:child_process';
import {mkdtempSync,readFileSync,existsSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';

const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const waitFor=async(task,why,tries=160)=>{
  for(let i=0;i<tries;i++){const value=await Promise.resolve().then(task).catch(()=>null);if(value)return value;await sleep(250);}
  throw Error('Timed out waiting for '+why);
};
const profile=mkdtempSync(join(tmpdir(),'scyllab-chrome-'));
const chrome=spawn('/usr/bin/google-chrome-beta',[
  '--headless=new','--no-sandbox','--disable-gpu','--disable-dev-shm-usage',
  '--no-first-run','--disable-background-networking','--no-default-browser-check',
  '--remote-debugging-port=0','--user-data-dir='+profile,'about:blank',
],{stdio:'ignore'});
let ws;
try{
  const file=join(profile,'DevToolsActivePort');
  await waitFor(()=>existsSync(file)&&readFileSync(file,'utf8').trim(),'Chrome DevTools');
  const port=Number(readFileSync(file,'utf8').split('\n')[0]);
  const targets=await (await fetch(`http://127.0.0.1:${port}/json`)).json();
  const target=targets.find(t=>t.type==='page');
  if(!target)throw Error('Chrome did not create a page target');
  ws=new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve,reject)=>{
    ws.addEventListener('open',resolve,{once:true});
    ws.addEventListener('error',reject,{once:true});
  });
  let sequence=0;
  const pending=new Map();
  ws.addEventListener('message',event=>{
    const message=JSON.parse(event.data);
    const request=pending.get(message.id);
    if(request){pending.delete(message.id);message.error?request.reject(Error(message.error.message)):request.resolve(message.result);}
  });
  function cdp(method,params={}){
    return new Promise((resolve,reject)=>{
      const id=++sequence;pending.set(id,{resolve,reject});
      ws.send(JSON.stringify({id,method,params}));
    });
  }
  async function evaluate(expression){
    const result=await cdp('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
    if(result.exceptionDetails)throw Error(result.exceptionDetails.text);
    return result.result.value;
  }
  const exceptions=[];
  ws.addEventListener('message',event=>{
    const message=JSON.parse(event.data);
    if(message.method==='Runtime.exceptionThrown')exceptions.push(message.params?.exceptionDetails?.text);
  });
  await cdp('Page.enable');await cdp('Runtime.enable');
  await cdp('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:2,mobile:true});
  await cdp('Page.navigate',{url:process.env.SCYLLA_LAB_URL||'http://127.0.0.1:4336/'});
  await waitFor(async()=>await evaluate("document.readyState==='complete'&&document.getElementById('status')?.textContent?.includes('10 voices')"),'fully loaded Lab');
  const details=await evaluate(`({
    viewport:window.innerWidth,
    scrollWidth:document.documentElement.scrollWidth,
    voices:document.querySelectorAll('#voice option').length,
    model:document.querySelector('#rvcModel option')?.value,
    choices:document.querySelectorAll('#compareQuality option').length
  })`);
  if(details.voices!==10||details.choices!==4||details.scrollWidth>details.viewport+1)
    throw Error('Mobile layout or comparison not ready: '+JSON.stringify(details));
  const reference=await evaluate(`(()=>{
    document.querySelector('[data-reference="angry"]').click();
    const values=['energy','tension','valence','assertiveness'].map(id=>Number(document.getElementById(id).value));
    const chosen=document.querySelector('[data-reference="angry"]').classList.contains('active');
    document.querySelector('#gallerySettings').click();
    return {values,chosen,quality:document.querySelector('#quality').value,
      seed:document.querySelector('#seed').value,steps:document.querySelector('#steps').value,
      sampler:document.querySelector('#sampler').value};
  })()`);
  if(!reference.chosen || JSON.stringify(reference.values)!==JSON.stringify([2.3,2.4,1.4,2.4]) ||
     reference.quality!=='standard' || reference.seed!=='2027' || reference.steps!=='4' ||
     reference.sampler!=='euler')throw Error('Gallery reference controls failed: '+JSON.stringify(reference));
  const setup=await evaluate(`(()=>{
    document.querySelector('#text').value='What a lovely little surprise.';
    document.querySelector('#quality').value='draft';
    document.querySelector('#compareQuality').value='standard';
    document.querySelector('#seed').value='215';
    document.querySelector('#energy-auto').click();
    document.querySelector('#compare').click();
    return document.querySelector('#energy').disabled && document.querySelector('#energy-value').value==='Auto';
  })()`);
  if(!setup)throw Error('Auto delivery toggle did not disable slider');
  const finished=await waitFor(async()=>await evaluate(`(()=>{
    const cards=document.querySelectorAll('.compare-take');
    const status=document.querySelector('#actionStatus')?.textContent||'';
    if(status.toLowerCase().includes('failed'))throw Error(status);
    return cards.length===2 && cards[0].querySelector('audio')?.src.startsWith('blob:')
      && cards[1].querySelector('audio')?.src.startsWith('blob:')
      && document.querySelector('#compare')?.disabled===false;
  })()`),'both real blind audio takes',240);
  if(!finished)throw Error('Comparison did not finish');
  const blind=await evaluate(`({
    cards:document.querySelectorAll('.compare-take').length,
    text:document.querySelector('#comparison').innerText,
    seed:document.querySelector('#comparison .compare-hint').textContent
  })`);
  if(blind.text.includes('2 Euler')||blind.text.includes('4 Euler'))
    throw Error('Blind comparison revealed preset identities before voting');
  const revealed=await evaluate(`(()=>{
    document.querySelector('.compare-commands button').click();
    return document.querySelector('#comparison').innerText;
  })()`);
  if(!revealed.includes('Euler')||!revealed.includes('You preferred A'))
    throw Error('Vote failed to reveal takes');
  const kept=await evaluate(`(()=>{
    document.querySelector('.compare-commands button').click();
    return {cards:document.querySelectorAll('.clip').length,
      convertButtons:[...document.querySelectorAll('.clip-controls button')].filter(b=>b.textContent.includes('Convert')).length,
      comparisonCleared:document.querySelector('#comparison').textContent.trim()===''};
  })()`);
  if(kept.cards!==2||kept.convertButtons!==2||!kept.comparisonCleared)
    throw Error('Pair did not transfer into RVC/download recordings: '+JSON.stringify(kept));
  const deliverySetup=await evaluate(`(()=>{
    document.querySelector('#compareDelivery').value='joyful';
    document.querySelector('#compareDeliveryButton').click();
    return document.querySelector('#compareDeliveryButton').disabled;
  })()`);
  if(!deliverySetup)throw Error('Delivery comparison did not start');
  await waitFor(async()=>await evaluate(`(()=>{
    const cards=document.querySelectorAll('.compare-take');
    const note=document.querySelector('#actionStatus')?.textContent||'';
    if(note.toLowerCase().includes('failed'))throw Error(note);
    return cards.length===2 && document.querySelector('#compareDeliveryButton').disabled===false &&
      [...cards].every(card=>card.querySelector('audio')?.src.startsWith('blob:'));
  })()`),'two real delivery comparison takes',240);
  const deliveryBlind=await evaluate(`document.querySelector('#comparison').innerText`);
  if(deliveryBlind.includes('Current delivery')||deliveryBlind.includes('Joyful ·'))
    throw Error('Blind delivery pair leaked take identity');
  const deliveryKept=await evaluate(`(()=>{
    document.querySelector('.compare-commands button').click();
    const reveal=document.querySelector('#comparison').innerText;
    if(!reveal.includes('Current delivery')||!reveal.includes('joyful'))throw Error('Wrong delivery reveal');
    document.querySelector('.compare-commands button').click();
    return [...document.querySelectorAll('.clip-desc')].map(el=>el.textContent);
  })()`);
  if(deliveryKept.length!==4 || !deliveryKept.some(x=>x.includes('E:Auto')) ||
      !deliveryKept.some(x=>x.includes('E:2.3')))
    throw Error('Delivery vectors were not kept with their own takes');
  const ordinaryStart=await evaluate(`(()=>{
    document.querySelector('#text').value='A tiny ordinary recording for the regression check.';
    document.querySelector('#generate').click();
    return document.querySelector('#generate').disabled;
  })()`);
  if(!ordinaryStart)throw Error('Ordinary generate did not start');
  await waitFor(async()=>await evaluate(`(()=>{
    return document.querySelector('#generate').disabled===false &&
      document.querySelector('.clip-title')?.textContent?.includes('A tiny ordinary recording');
  })()`),'regular recording text and WAV',240);
  if(exceptions.length)throw Error('Browser exceptions: '+exceptions.join(' | '));
  console.log('BROWSER PASS:',JSON.stringify({
    voiceCount:details.voices,comparePresetCount:details.choices,
    twoRealWavs:blind.cards,blind:true,voted:true,preservedForRvc:kept.cards,deliveryBlind:true,deliveryPreserved:deliveryKept.length,regularRecording:true,jsExceptions:exceptions.length
  }));
}finally{
  ws?.close();
  chrome.kill('SIGTERM');
  rmSync(profile,{recursive:true,force:true,maxRetries:5,retryDelay:150});
}
