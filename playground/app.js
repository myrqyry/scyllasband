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
  return Object.fromEntries(Object.keys(ranges).map(axis => [axis,Number($(axis).value)]));
}
function paintAxes() {
  for (const axis of Object.keys(ranges)) $(axis+'-value').value = Number($(axis).value).toFixed(1);
}
function applyPreset(name) {
  Object.keys(ranges).forEach((axis,i) => {
    const slider = $(axis);
    slider.value = String(Math.min(Number(slider.max),Math.max(Number(slider.min),presets[name][i])));
  });
  paintAxes();
  document.querySelectorAll('[data-preset]').forEach(el => el.classList.toggle('active',el.dataset.preset === name));
}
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
  paintAxes();document.querySelectorAll('[data-preset]').forEach(el => el.classList.remove('active'));
}));
document.querySelectorAll('[data-preset]').forEach(el => el.addEventListener('click',() => applyPreset(el.dataset.preset)));
$('expanded').addEventListener('change',updateRange);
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
function fmt(value){return Object.entries(value).map(([key,n])=>key[0].toUpperCase()+':'+n.toFixed(1)).join(' · ');}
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
  clip.converting=true;clip.error='';
  release(clip);renderClips();
  try {
    const reply=await api('/api/convert',{
      audio_base64:await b64(clip.raw),model,transpose:Number($('transpose').value)
    });
    clip.converted=await reply.blob();
    notice('RVC conversion finished. Listen to both takes.');
  } catch(error) {
    clip.error=error.message;notice('RVC failed. Your raw Scylla clip is still safe.',true);
  } finally {clip.converting=false;release(clip);renderClips();}
}
$('studio').addEventListener('submit',async event=>{
  event.preventDefault();
  const text=$('text').value.trim();
  if(!text){notice('Enter a line to speak.',true);return;}
  const body={
    text,voice:$('voice').value,quality:$('quality').value,expanded:$('expanded').checked,
    delivery:axes(),speed:Number($('speed').value)
  };
  if ($('language').value) body.language=$('language').value;
  if ($('temperature').value) body.temperature=Number($('temperature').value);
  if($('seed').value)body.seed=Number($('seed').value);
  if($('sampler').value)body.sampler=$('sampler').value;
  if($('steps').value)body.steps=Number($('steps').value);
  const start=performance.now();$('generate').disabled=true;notice('Synthesizing on your PC…');
  try {
    const reply=await api('/api/synthesize',body);
    const raw=await reply.blob();
    if (!raw.size)throw Error('Scylla returned empty audio');
    const clip={
      raw,text,voice:body.voice,quality:body.quality,expanded:body.expanded,delivery:body.delivery,
      temperature:body.temperature,language:body.language||'default',
      sampler:reply.headers.get('x-scylla-sampler')||body.sampler||'euler',
      steps:reply.headers.get('x-scylla-steps')||body.steps||'4',
      seed:reply.headers.get('x-scylla-seed')||'random',
      seconds:(Math.round((performance.now()-start)/100)/10).toFixed(1),
    };
    clips.unshift(clip);for(const old of clips.splice(5))release(old);
    renderClips();notice('Ready to listen. You can keep tuning and make another take.');
  }catch(error){notice(error.message,true)}
  finally{$('generate').disabled=false;}
});
$('clear').addEventListener('click',()=>{clips.forEach(release);clips=[];renderClips();notice('Session clips cleared from this browser.');});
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
