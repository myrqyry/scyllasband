import {buildQualityPair, comparisonSummary} from './comparison.mjs';
import {referenceDelivery, buildDeliveryPair, gallerySettings} from './delivery-presets.mjs';
/* Scylla Lab uses actual loopback CPU inference and operator-listed local Voxa models.
   The browser keeps no remote history: its WAV object URLs live only for this session. */
const $ = (id) => document.getElementById(id);
const ranges = {energy:[1.4,2.3],tension:[1,2.4],valence:[1.4,2.2],assertiveness:[1.8,2.4]};
const presets = {
  neutral:[2,2,2,2],
  warm:[2.2,1.6,2.2,2.1],
  intense:[2.3,2.4,2.1,2.4],
  gentle:[1.8,1.2,2.1,1.9],
  wistful:[1.7,1.5,1.4,2],
};
let clips = [];
let rvcModels = [];
let voiceCatalog = [];
let currentComparison = null;
let generating = false;

function updateLanguages(){
  const info=voiceCatalog.find(v=>v.id===$('voice').value);
  const field=$('language');
  field.replaceChildren();
  const auto=element('option','','Voice default'+(info?' · '+info.default_language:''));auto.value='';field.append(auto);
  for(const language of info?.languages||[]){const opt=element('option','',language);opt.value=language;field.append(opt);}
}
$('voice').addEventListener('change', updateLanguages);


function notice(message, warning=false) {
  $('actionStatus').textContent = message;
  $('actionStatus').style.color = warning ? '#ecb2a7' : '#aac1b5';
}
function axes() {
  return Object.fromEntries(Object.keys(ranges).map(axis => [
    axis,$(axis+'-auto').checked?null:Number($(axis).value)
  ]));
}
function updateAutos() {
  for(const axis of Object.keys(ranges)) {
    const active=$(axis+'-auto').checked;
    $(axis).disabled=active;
    $(axis+'-value').value=active?'Auto':Number($(axis).value).toFixed(1);
  }
}
function paintAxes() {updateAutos();}
function applyPreset(name) {
  Object.keys(ranges).forEach((axis,i) => {
    const slider = $(axis);
    $(axis+'-auto').checked=false;
    slider.value = String(Math.min(Number(slider.max),Math.max(Number(slider.min),presets[name][i])));
  });
  paintAxes();
  clearPresetSelection();
  document.querySelectorAll('[data-preset]').forEach(el => el.classList.toggle('active',el.dataset.preset === name));
}
function clearPresetSelection(){
  document.querySelectorAll('[data-preset], [data-reference]').forEach(el=>el.classList.remove('active'));
}
function applyReference(name){
  const values=referenceDelivery(name);
  for(const [axis,value] of Object.entries(values)){
    $(axis+'-auto').checked=false;
    $(axis).value=String(value);
  }
  clearPresetSelection();
  document.querySelectorAll('[data-reference]').forEach(el=>el.classList.toggle('active',el.dataset.reference===name));
  paintAxes();
}
document.querySelectorAll('[data-reference]').forEach(el=>el.addEventListener('click',()=>applyReference(el.dataset.reference)));
$('gallerySettings').addEventListener('click',()=>{
  const resolved=gallerySettings(snapshotForm());
  $('quality').value=resolved.quality;
  $('sampler').value=resolved.sampler;
  $('steps').value=String(resolved.steps);
  $('seed').value=String(resolved.seed);
  $('temperature').value=String(resolved.temperature);
  notice('Gallery compute settings selected: 4 Euler, seed 2027, noise 1.0.');
});
function updateRange() {
  const expanded = $('expanded').checked;
  for (const [axis,[lo,hi]] of Object.entries(ranges)) {
    const input = $(axis);
    input.min = expanded ? '0' : String(lo);
    input.max = expanded ? '4' : String(hi);
    input.value = String(Math.max(Number(input.min),Math.min(Number(input.max),Number(input.value))));
  }
  $('deliveryHint').textContent = expanded
    ? 'Expanded 0–4 is experimental and may produce unstable pronunciation or timbre. Your audio is yours to judge.'
    : 'Conservative trained ranges. Opt into the full scale to experiment outside them.';
  paintAxes();
}
Object.keys(ranges).forEach(axis => $(axis).addEventListener('input',() => {
  paintAxes();clearPresetSelection();
}));
document.querySelectorAll('[data-preset]').forEach(el => el.addEventListener('click',() => applyPreset(el.dataset.preset)));
$('expanded').addEventListener('change',updateRange);
for(const axis of Object.keys(ranges))
  $(axis+'-auto').addEventListener('change',()=>{
    updateAutos();
    document.querySelectorAll('[data-preset]').forEach(el=>el.classList.remove('active'));
  });
$('transpose').addEventListener('input',() => {
  const n=Number($('transpose').value);
  $('transpose-value').value=(n>=0?'+':'')+n+' st';
});
async function api(url,body) {
  const reply = await fetch(url,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body)});
  if (!reply.ok) {
    const error = await reply.json().catch(()=>({}));
    const detail=error.detail;
    throw Error(typeof detail==='string'?detail:(Array.isArray(detail)?detail[0]?.msg:undefined)||'Request failed ('+reply.status+')');
  }
  return reply;
}
function element(name,classes,text) {
  const n=document.createElement(name);
  if(classes)n.className=classes;
  if(text!==undefined)n.textContent=text;
  return n;
}
function audioPlayer(blob) {
  const audio=element('audio');
  audio.controls=true;audio.preload='metadata';
  const url=URL.createObjectURL(blob);audio.src=url;
  return {audio,url};
}
function download(url,name) {
  const link=element('a');link.href=url;link.download=name;link.click();
}
function fmt(value){return Object.entries(value).map(([key,n])=>key[0].toUpperCase()+':'+(n===null?'Auto':n.toFixed(1))).join(' · ');}
function renderClips() {
  clips.forEach(release);
  const output=$('clips');output.replaceChildren();
  if (!clips.length) { output.append(element('div','empty','Your generated clips will appear here. Tap Generate to begin ✦'));return; }
  clips.forEach((clip,index)=>{
    const box=element('article','clip');
    box.append(element('div','clip-title',(index+1)+'. '+clip.text));
    box.append(element('div','clip-desc',
      clip.voice+' · '+clip.quality+' · '+clip.sampler+' / '+clip.steps+' steps · seed '+clip.seed+
      (clip.expanded?' · expanded':' · standard')+' · '+clip.language+
      (clip.temperature===undefined?'':' · noise '+clip.temperature.toFixed(2))+
      ' · '+fmt(clip.delivery)+' · '+clip.seconds+'s'));
    const audios=element('div','clip-audios');
    const raw=element('div');
    raw.append(element('p','audio-label','Original · Scylla'));
    const original=audioPlayer(clip.raw);clip.rawUrl=original.url;raw.append(original.audio);
    const right=element('div');right.append(element('p','audio-label','Converted · RVC'));
    if(clip.converted) {
      const processed=audioPlayer(clip.converted);clip.convertedUrl=processed.url;
      right.append(processed.audio);
      if(clip.conversion)right.append(element('p','clip-msg',
        'Model: '+clip.conversion.model+' · register '+clip.conversion.transpose+
        ' · index '+clip.conversion.indexRatio+' · protect '+clip.conversion.protect));
    } else right.append(element('div','clip-msg',clip.converting?'Converting this same recording…':'Not converted yet'));
    audios.append(raw,right);box.append(audios);
    const buttons=element('div','clip-controls');
    const button=element('button','',clip.converting?'Converting…':clip.converted?'Convert again':'Convert with RVC');
    button.disabled=clip.converting||!rvcModels.length;
    button.addEventListener('click',()=>convertClip(clip));
    buttons.append(button);
    const save=element('button','','↓ Original WAV');
    save.addEventListener('click',()=>download(clip.rawUrl,'scylla-'+clip.voice+'-'+clip.seed+'.wav'));
    buttons.append(save);
    if(clip.converted) {
      const saveRvc=element('button','','↓ RVC WAV');
      saveRvc.addEventListener('click',()=>download(clip.convertedUrl,'scylla-rvc-'+clip.seed+'.wav'));
      buttons.append(saveRvc);
    }
    box.append(buttons);
    if(clip.error)box.append(element('p','clip-msg',clip.error));
    output.append(box);
  });
}
function release(clip){
  if(clip.rawUrl){URL.revokeObjectURL(clip.rawUrl);clip.rawUrl=null;}
  if(clip.convertedUrl){URL.revokeObjectURL(clip.convertedUrl);clip.convertedUrl=null;}
}
function b64(blob){
  return blob.arrayBuffer().then(buffer=>{
    const bytes=new Uint8Array(buffer);let text='';
    for(let i=0;i<bytes.length;i+=16384)text+=String.fromCharCode(...bytes.subarray(i,i+16384));
    return btoa(text);
  });
}
async function convertClip(clip) {
  const model=$('rvcModel').value;
  if(!rvcModels.includes(model)){notice('Select an available RVC model.',true);return;}
  const tuning={
    model,transpose:Number($('transpose').value),
    indexRatio:Number($('indexRatio').value),protect:Number($('protect').value)
  };
  if(!Number.isFinite(tuning.indexRatio)||tuning.indexRatio<0||tuning.indexRatio>1||
     !Number.isFinite(tuning.protect)||tuning.protect<0||tuning.protect>0.5){
    notice('RVC index and protection values are out of range.',true);return;
  }
  clip.converting=true;clip.error='';
  release(clip);renderClips();
  try {
    const reply=await api('/api/convert',{
      audio_base64:await b64(clip.raw),model,
      transpose:tuning.transpose,index_ratio:tuning.indexRatio,protect:tuning.protect
    });
    const converted=await reply.blob();
    if(!converted.size)throw Error('Voxa returned empty audio');
    clip.converted=converted;
    clip.conversion=tuning;
    notice('RVC conversion finished. Listen to both takes.');
  } catch(error) {
    clip.error=error.message;notice('RVC failed. Your raw Scylla clip is still safe.',true);
  } finally {clip.converting=false;release(clip);renderClips();}
}
function snapshotForm(){
  const text=$('text').value.trim();
  const body={
    text,voice:$('voice').value,quality:$('quality').value,expanded:$('expanded').checked,
    delivery:axes(),speed:Number($('speed').value)
  };
  if($('language').value)body.language=$('language').value;
  if($('temperature').value!=='')body.temperature=Number($('temperature').value);
  if($('seed').value!=='')body.seed=Number($('seed').value);
  if($('sampler').value)body.sampler=$('sampler').value;
  if($('steps').value!=='')body.steps=Number($('steps').value);
  return body;
}
function setGenerating(active) {
  generating=active;
  $('generate').disabled=active;
  $('compare').disabled=active;
  $('compareDeliveryButton').disabled=active;
  $('clear').disabled=active;
}
function releaseComparison() {
  if (!currentComparison) return;
  for(const take of currentComparison.takes)
    if(take.url){URL.revokeObjectURL(take.url);take.url=null;}
  currentComparison=null;
}
function renderComparison(){
  const output=$('comparison');output.replaceChildren();
  const current=currentComparison;
  if(!current)return;
  const headline=element('p','compare-hint',
    current.revealed?'Revealed · both takes used seed '+current.seed+
      ' and noise '+current.temperature+'.':
      'Blind comparison · both takes use the same seed and temperature. Pick which sounds better before revealing.');
  output.append(headline);
  const grid=element('div','compare-grid');
  for(const [index,take] of current.takes.entries()){
    const card=element('section','compare-take');
    card.append(element('h3','', 'Take '+(index===0?'A':'B')));
    if(take.url)URL.revokeObjectURL(take.url);
    const audio=audioPlayer(take.blob);take.url=audio.url;card.append(audio.audio);
    if(current.revealed){
      const label=current.kind==='delivery'
        ? take.profile+' · '+fmt(take.delivery)+' · '+take.quality+' · '+take.sampler+' / '+take.steps+' steps'
        : take.quality+' · '+comparisonSummary(take.quality)+' · '+fmt(take.delivery);
      card.append(element('p','',label+' · '+take.seconds+'s to generate'));
    }
    grid.append(card);
  }
  output.append(grid);
  const actions=element('div','compare-commands');
  if(!current.revealed){
    for(const index of [0,1]){
      const label=index===0?'A':'B';
      const choice=element('button','', 'Prefer '+label);
      choice.addEventListener('click',()=>{
        current.choice=label;
        current.revealed=true;
        renderComparison();
      });
      actions.append(choice);
    }
    const reveal=element('button','','Reveal without voting');
    reveal.addEventListener('click',()=>{current.revealed=true;renderComparison();});
    actions.append(reveal);
  }else{
    output.append(element('p','compare-hint',current.choice
      ? 'You preferred '+current.choice+'. This is one listening impression, not a controlled quality score.'
      : 'No preference recorded. Listen again with the presets revealed.'));
    const keep=element('button','','Keep both for RVC / downloads');
    keep.addEventListener('click',()=>{
      const pair=current.takes.map(take=>({
        raw:take.blob,text:current.text,voice:current.voice,quality:take.quality,
        expanded:current.expanded,delivery:{...take.delivery},temperature:current.temperature,
        language:current.language, sampler:take.sampler,steps:take.steps,
        seed:String(current.seed),seconds:take.seconds
      }));
      clips.unshift(...pair);
      for(const old of clips.splice(5))release(old);
      releaseComparison();renderComparison();renderClips();
      notice('Both takes are in Recordings. You can convert either one through RVC.');
    });
    actions.append(keep);
  }
  output.append(actions);
}
async function generatePair(kind){
  if(generating)return;
  const base=snapshotForm();
  if(!base.text){notice('Enter a line to compare.',true);return;}
  const target=kind==='quality'?$('compareQuality').value:$('compareDelivery').value;
  const generated=[];
  setGenerating(true);
  releaseComparison();renderComparison();
  try {
    const randomSeed=crypto.getRandomValues(new Uint32Array(1))[0];
    const [a,b]=kind==='quality'
      ? buildQualityPair(base,target,randomSeed)
      : buildDeliveryPair(base,target,randomSeed);
    for(const [index,body] of [a,b].entries()){
      notice('Generating '+kind+' take '+(index+1)+' of 2…');
      const started=performance.now();
      const reply=await api('/api/synthesize',body);
      const blob=await reply.blob();
      if(!blob.size)throw Error('Received empty audio');
      generated.push({
        blob,quality:body.quality,delivery:{...body.delivery},
        profile:kind==='delivery'?(index===0?'Current delivery':target):body.quality,
        body,
        sampler:reply.headers.get('x-scylla-sampler')||body.sampler||'unknown',
        steps:reply.headers.get('x-scylla-steps')||String(body.steps||'unknown'),
        seconds:(Math.round((performance.now()-started)/100)/10).toFixed(1),
        url:null
      });
    }
    const reverse=(crypto.getRandomValues(new Uint32Array(1))[0]&1)===1;
    currentComparison={
      kind,takes:reverse?generated.reverse():generated,seed:a.seed,temperature:a.temperature,
      text:a.text,voice:a.voice,language:a.language||'default',
      expanded:a.expanded,choice:null,revealed:false
    };
    renderComparison();
    notice('Both takes are ready. Listen without labels, pick A or B, then reveal.');
  }catch(error){
    if(generated.length){
      const solo=generated[0];
      clips.unshift({
        raw:solo.blob,text:solo.body.text,voice:solo.body.voice,quality:solo.body.quality,
        expanded:solo.body.expanded,delivery:{...solo.body.delivery},
        temperature:solo.body.temperature,language:solo.body.language||'default',
        sampler:solo.sampler,steps:solo.steps,seed:String(solo.body.seed),seconds:solo.seconds
      });
      for(const old of clips.splice(5))release(old);
      renderClips();
      notice('Second take failed: '+error.message+'. The first is safe in Recordings.',true);
    }else notice('Comparison failed: '+error.message,true);
  }finally{setGenerating(false);}
}
$('compare').addEventListener('click',()=>generatePair('quality'));
$('compareDeliveryButton').addEventListener('click',()=>generatePair('delivery'));
$('studio').addEventListener('submit',async event=>{
  event.preventDefault();
  if(generating)return;
  const body=snapshotForm();
  if(!body.text){notice('Enter a line to speak.',true);return;}
  const start=performance.now();setGenerating(true);notice('Synthesizing on your PC…');
  try {
    const reply=await api('/api/synthesize',body);
    const raw=await reply.blob();
    if (!raw.size)throw Error('Scylla returned empty audio');
    const clip={
      raw,text:body.text,voice:body.voice,quality:body.quality,expanded:body.expanded,delivery:body.delivery,
      temperature:body.temperature,language:body.language||'default',
      sampler:reply.headers.get('x-scylla-sampler')||body.sampler||'euler',
      steps:reply.headers.get('x-scylla-steps')||body.steps||'4',
      seed:reply.headers.get('x-scylla-seed')||'random',
      seconds:(Math.round((performance.now()-start)/100)/10).toFixed(1),
    };
    clips.unshift(clip);for(const old of clips.splice(5))release(old);
    renderClips();notice('Ready to listen. You can keep tuning and make another take.');
  }catch(error){notice(error.message,true)}
  finally{setGenerating(false);}
});
$('clear').addEventListener('click',()=>{if(generating)return;clips.forEach(release);clips=[];releaseComparison();renderComparison();renderClips();notice('Session clips cleared from this browser.');});
async function ready() {
  try {
    const reply=await fetch('/api/status',{cache:'no-store'});
    if(!reply.ok)throw Error('PC synthesizer unavailable');
    const state=await reply.json();
    voiceCatalog=state.voices;
    const select=$('voice');
    select.replaceChildren();
    for(const v of state.voices) {
      const o=element('option','',''+v.id);o.value=v.id;select.append(o);
    }
    select.value=state.voices.some(v=>v.id==='scylla')?'scylla':state.voices[0]?.id;
    updateLanguages();
    rvcModels=state.rvc_models||[];
    const model=$('rvcModel');model.replaceChildren();
    if(rvcModels.length){
      for(const name of rvcModels){const o=element('option','',name.replace(/^library\//,'').replace(/\/model\.pth$/,'').replace(/\.pth$/,''));o.value=name;model.append(o);}
      model.disabled=false;$('rvcStatus').textContent=rvcModels.length+' models online';
    }else{
      model.append(element('option','','RVC unavailable'));$('rvcStatus').textContent='Offline · raw Scylla works';
    }
    $('status').textContent='Scylla CPU · '+state.voices.length+' voices · '+(rvcModels.length?'RVC ready':'raw only');
    $('light').classList.add('ok');
  }catch(error){
    $('status').textContent='PC disconnected · open this page when your PC is online';
    $('light').classList.add('off');notice(error.message,true);
  }
}
updateRange();ready();
