'use strict';
const $=id=>document.getElementById(id);
let mode='personal', history=[], voiceBlob=null, mediaRecorder=null, chunks=[], recordTarget=null, recordStream=null, recordStart=0;
let speechInFlight=false, chatInFlight=false, activeSpeechJob=null;
let chatController=null, speechController=null, lastTurnStarted=0, currentPlaybackJob=null;
let currentHealth=null;
let languageSpeech={};
let worldwideCatalog=[];
const speechAudioUrls=new Set();
const speechJobs = new WeakMap();
let speechJobSequence=0;
window.addEventListener('beforeunload',()=>{for(const url of speechAudioUrls)URL.revokeObjectURL(url);});
const modes={
  personal:{title:'Your voice. Your assistant.',heading:'Personal conversation',subtitle:'Ask, explore, and communicate in your language.'},
  accessible:{title:'Technology for everyone.',heading:'Easy Access assistant',subtitle:'Clear answers, short steps, and easy-to-read conversations.'},
  business:{title:'Better service, in every language.',heading:'Business voice assistant',subtitle:'Simulate a customer-service interaction before connecting telephony.'},
};
const api=async(url,init={})=>{
  let res;try{res=await fetch(url,init)}catch(e){if(e.name==='AbortError')throw e;throw new Error('Cannot connect to local EchoForge server.')}
  if(!res.ok){let body={};try{body=await res.json()}catch{}throw new Error(body.detail||`Server error ${res.status}`)}
  return res;
};
const postJson=async(url,data)=> (await api(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})).json();
function notice(text,type=''){const b=$('banner');b.textContent=text;b.className=`banner ${type}`;}
function setBusy(id,busy,text){const btn=$(id);btn.disabled=busy;if(text){if(!btn.dataset.original)btn.dataset.original=btn.textContent;btn.textContent=busy?text:btn.dataset.original;}}
function switchMode(newMode){window.EchoVoice?.stop(); stopActiveSpeech(true); chatController?.abort();mode=newMode;history=[];document.body.classList.toggle('accessible',mode==='accessible');document.querySelectorAll('.mode').forEach(b=>b.classList.toggle('active',b.dataset.mode===mode));
  $('mode-title').textContent=modes[mode].title;$('chat-heading').textContent=modes[mode].heading;$('chat-subtitle').textContent=modes[mode].subtitle;
  $('mode-badge').textContent=mode==='accessible'?'EASY ACCESS':mode.toUpperCase();$('business-tools').hidden=mode!=='business';$('chat-log').replaceChildren();
  showEmpty();notice(mode==='business'?'Business calls are simulated only. No public phone numbers are dialed.':'Messages stay in this browser session; AI inference runs locally when Ollama is enabled.');}
function showEmpty(){const root=$('chat-log');root.innerHTML='<div class="empty-chat"><div class="empty-symbol">✳</div><h3>Ready when you are.</h3><p>Start with a typed message or record your voice.</p></div>';}
function addMessage(role,text,demo=false,language=$('language').value){const root=$('chat-log');const empty=root.querySelector('.empty-chat');if(empty)empty.remove();
 const b=document.createElement('div');b.className='message-bubble '+role;const tag=document.createElement('span');tag.className='bubble-tag';tag.textContent=role==='user'?'YOU':(demo?'ECHO • DEMO RESPONSE':'ECHOFORGE AI');b.append(tag);b.append(document.createTextNode(text));
 let speakButton=null;
 if(role==='assistant'&&!demo&&canSpeakLanguage(language)){
   speakButton=attachSpeakButton(b,text,language);
 }
 root.append(b);root.scrollTop=root.scrollHeight;return speakButton;}
function attachSpeakButton(bubble,text,language){
 if(!canSpeakLanguage(language))return null;
 const speak=document.createElement('button');speak.className='speak-mini';speak.type='button';
 speak.textContent='▶ Speak with cloned voice';speak.addEventListener('click',()=>speakReply(text,language,speak));
 bubble.append(speak);return speak;
}
function showLatency(text){const box=$('latency-metrics');if(box)box.textContent=text;}
function stopCurrentChat(){if(chatController)chatController.abort();}
async function sendMessage(text,{fromVoice=false}={}){
 text=(text||'').trim();if(!text||chatInFlight)return false;
 if(!fromVoice)window.EchoVoice?.pauseForResponse();
 stopActiveSpeech(true);
 chatInFlight=true;
 const prior=history.slice(-10);const selectedLanguage=$('language').value;
 const selectedMode=mode;const selectedKnowledge=selectedMode==='business'?$('knowledge').value:'';
 addMessage('user',text);history.push({role:'user',content:text});$('message').value='';
 setBusy('send-btn',true,'Thinking…');
 const controller=new AbortController();chatController=controller;
 const started=performance.now();lastTurnStarted=started;
 const root=$('chat-log');const bubble=document.createElement('div');bubble.className='message-bubble assistant';
 const label=document.createElement('span');label.className='bubble-tag';label.textContent='ECHOFORGE AI';
 const content=document.createElement('span');content.className='message-content';content.textContent='';
 bubble.append(label,content);root.append(bubble);
 let completed=null,receivedText='';
 try{
   const response=await api('/api/chat/stream',{method:'POST',headers:{'Content-Type':'application/json'},
     body:JSON.stringify({mode:selectedMode,language:selectedLanguage,message:text,history:prior,knowledge:selectedKnowledge,realtime:fromVoice}),signal:controller.signal});
   if(!response.body?.getReader)throw new Error('This browser does not support streaming fetch.');
   const reader=response.body.getReader(),decoder=new TextDecoder();let buffer='';
   async function consume(line){if(!line.trim())return;
     const event=JSON.parse(line);
     if(event.event==='delta'){receivedText+=event.text||'';content.textContent=receivedText;root.scrollTop=root.scrollHeight;}
     else if(event.event==='done'){completed=event;}
     else if(event.event==='error')throw new Error(event.message||'Local model failed');
   }
   while(true){const {done,value}=await reader.read();
     if(done)break;
     buffer+=decoder.decode(value,{stream:true});let boundary;
     while((boundary=buffer.indexOf('\n'))!==-1){const line=buffer.slice(0,boundary);buffer=buffer.slice(boundary+1);await consume(line);}
   }
   buffer+=decoder.decode();if(buffer.trim())await consume(buffer);
   if(!completed)throw new Error('The model stream ended without a complete response.');
   if(controller.signal.aborted)throw new DOMException('Cancelled','AbortError');
   const reply=completed.reply||receivedText;
   content.textContent=reply;label.textContent=completed.is_demo?'ECHO • DEMO RESPONSE':'ECHOFORGE AI';
   history.push({role:'assistant',content:reply});
   const first=completed.first_token_ms==null?'n/a':(completed.first_token_ms/1000).toFixed(2)+'s';
   const total=(completed.total_ms/1000).toFixed(2)+'s';
   const asr=fromVoice?`ASR: ${window.EchoVoice?.asrSeconds?.() ?? 'n/a'}s • `:'';
   showLatency(`${asr}First text token: ${first} • Complete reply: ${total} • Voice pending`);
   const speakButton=!completed.is_demo?attachSpeakButton(bubble,reply,selectedLanguage):null;
   if((fromVoice||$('auto-speak').checked)&&!completed.is_demo&&canSpeakLanguage(selectedLanguage)){
      void speakReply(reply,selectedLanguage,speakButton,{continuous:true});
   }else window.EchoVoice?.resumeAfterReply();
   return true;
 }catch(e){
   const aborted=controller.signal.aborted || e.name==='AbortError';
   if(aborted){content.textContent=(receivedText||'')+' [interrupted]';notice('Response interrupted.');}
   else{content.textContent=(receivedText||'')+' [incomplete]';notice(e.message,'error');}
   window.EchoVoice?.resumeAfterReply();
   return false;
 }finally{if(chatController===controller)chatController=null;chatInFlight=false;setBusy('send-btn',false,'Thinking…')}
}
async function refreshVoices(){try{const {voices}=await(await api('/api/voices')).json();const current=$('voice-select').value;
 const sel=$('voice-select');sel.replaceChildren(new Option('No voice selected',''));const list=$('voice-library');list.replaceChildren();
 if(!voices.length){const p=document.createElement('p');p.className='hint';p.textContent='No voices saved yet.';list.append(p)}
 for(const v of voices){sel.add(new Option(v.name,v.id));const row=document.createElement('div');row.className='voice-item';const left=document.createElement('div');
 const title=document.createElement('strong');title.textContent=v.name;const date=document.createElement('small');date.textContent=new Date(v.created_at).toLocaleDateString();left.append(title,date);
 const del=document.createElement('button');del.type='button';del.textContent='Delete';del.addEventListener('click',async()=>{if(!confirm(`Permanently remove voice "${v.name}" and its local recording?`))return;try{await api('/api/voices/'+encodeURIComponent(v.id),{method:'DELETE'});await refreshVoices();notice('Voice reference deleted.','ok')}catch(e){notice(e.message,'error')}});
 row.append(left,del);list.append(row)}if([...sel.options].some(o=>o.value===current))sel.value=current;
 }catch(e){notice(e.message,'error')}}
function cleanupRecorder(){recordStream?.getTracks().forEach(t=>t.stop());recordStream=null;mediaRecorder=null;recordTarget=null;}
async function toggleRecord(target){if(mediaRecorder){if(recordTarget!==target){notice('Finish the current recording first.','error');return}mediaRecorder.stop();return}
 try{recordStream=await navigator.mediaDevices.getUserMedia({audio: target==='voice'
  ? {echoCancellation:false,noiseSuppression:false,autoGainControl:false,channelCount:1}
  : {echoCancellation:true,noiseSuppression:true}});
  const supported=['audio/webm;codecs=opus','audio/webm','audio/mp4'].find(x=>MediaRecorder.isTypeSupported(x));
  mediaRecorder=supported?new MediaRecorder(recordStream,{mimeType:supported}):new MediaRecorder(recordStream);
  recordTarget=target;chunks=[];recordStart=Date.now();mediaRecorder.ondataavailable=e=>{if(e.data.size)chunks.push(e.data)};
  mediaRecorder.onstop=async()=>{const elapsed=(Date.now()-recordStart)/1000;const blob=new Blob(chunks,{type:mediaRecorder.mimeType||'audio/webm'});
   const doneTarget=recordTarget;cleanupRecorder();$('record-voice').textContent='● Record sample';$('mic-btn').classList.remove('recording');$('mic-status').textContent='Microphone idle';
   if(doneTarget==='voice'){voiceBlob=blob;$('voice-preview').src=URL.createObjectURL(blob);$('voice-preview').hidden=false;$('voice-file-label').textContent=`Recorded ${elapsed.toFixed(1)}s — ${Math.round(blob.size/1024)} KB`;notice(elapsed<8?'Record at least 8 seconds to save a voice profile.':'Voice reference recorded. Add its exact transcript and consent.');}
   else{try{notice('Transcribing locally…');const fd=new FormData();fd.append('audio',blob,blob.type.includes('mp4')?'speech.mp4':'speech.webm');fd.append('language',$('language').value);const data=await(await api('/api/transcribe',{method:'POST',body:fd})).json();if(data.text){$('message').value=data.text;notice(`Transcribed locally (${data.detected_language}). Press Send to ask the assistant.`,'ok')}else notice('No speech detected.','error')}
   catch(e){notice(e.message,'error')}}};
  mediaRecorder.start();$('mic-status').textContent='Recording '+target+' — click again to stop';if(target==='voice')$('record-voice').textContent='■ Stop recording';else $('mic-btn').classList.add('recording');
 }catch(e){cleanupRecorder();notice('Microphone permission or recording failed: '+e.message,'error')}}
async function saveVoice(){const name=$('voice-name').value.trim(),ref=$('reference-text').value.trim();if(!name||ref.length<4||!voiceBlob){notice('Please add name, exact spoken transcript, and audio sample.','error');return}
 if(!$('voice-consent').checked){notice('You must attest to explicit permission from the speaker.','error');return}
 setBusy('save-voice',true,'Saving…');try{const fd=new FormData();fd.append('name',name);fd.append('reference_text',ref);fd.append('consent','true');fd.append('audio',voiceBlob,voiceBlob.type.includes('mp4')?'reference.mp4':voiceBlob.type.includes('webm')?'reference.webm':'reference.wav');
 const data=await(await api('/api/voices',{method:'POST',body:fd})).json();await refreshVoices();$('voice-select').value=data.id;notice(`Saved ${data.name} (${data.duration_seconds}s). No model was retrained; TTS will condition on this sample.`,'ok');
 $('voice-consent').checked=false;$('voice-name').value='';$('reference-text').value='';voiceBlob=null;$('voice-preview').hidden=true;$('voice-file-label').textContent='No sample selected';
 }catch(e){notice(e.message,'error')}finally{setBusy('save-voice',false,'Saving…')}}
// Split on sentence/word boundaries. No substring limit or silent truncation.
// Each chunk stays below the backend's 500-character safeguard.
function speechChunks(text, maxChars=210){
 let remaining=String(text||'').replace(/\s+/g,' ').trim();
 const result=[];
 while(remaining.length>maxChars){
   const cap=result.length===0?Math.min(maxChars,140):maxChars;
   const window=remaining.slice(0,cap+1);
   const sentenceEnds=['. ','? ','! ','; ',': ','。','！','？','।','؛'].map(x=>window.lastIndexOf(x));
   const sentenceEnd=Math.max(...sentenceEnds);
   const wordEnd=window.lastIndexOf(' ');
   let cut=sentenceEnd>=Math.floor(cap*.48) ? sentenceEnd+1 : wordEnd;
   if(cut<1)cut=cap; // unusually long unbroken words
   result.push(remaining.slice(0,cut).trim());
   remaining=remaining.slice(cut).trimStart();
 }
 if(remaining)result.push(remaining);
 return result;
}
// Natural cadence for the accelerated voice. Do not drop source words or
// rewrite the displayed answer. The Qwen model receives existing punctuation.
// Split prefer full stops/questions, then commas/clauses, then word boundaries.
function naturalSpeechChunks(text, maxChars=80){
 let remaining=String(text||'').replace(/\s+/g,' ').trim();
 const out=[], minCut=Math.max(20,Math.floor(maxChars*.38));
 while(remaining.length>maxChars){
   const sample=remaining.slice(0,maxChars+1);
   let strong=-1,clause=-1;
   for(let i=minCut-1;i<sample.length-1;i++){
     if(!/\s/.test(sample[i+1]))continue;
     if(/[.!?。！？।]/.test(sample[i]))strong=i+1;
     else if(/[,;:，；：]/.test(sample[i]))clause=i+1;
   }
   let cut=strong>0?strong:clause>0?clause:sample.lastIndexOf(' ');
   if(cut<1)cut=maxChars;
   out.push(remaining.slice(0,cut).trim());
   remaining=remaining.slice(cut).trimStart();
 }
 if(remaining)out.push(remaining);
 return out;
}
function phrasePauseMs(phrase,language){
 if(language!=='en')return 0;
 const end=String(phrase||'').trim();
 if(/[.!?]$/.test(end))return 190;
 if(/[,;:]$/.test(end))return 105;
 return 45; // a forced word-boundary split gets only a breath-sized pause
}
// A mild shared compressor smooths loud/quiet jumps across PCM packets.
// It doesn't fix model-generated pronunciation, pitch, or expressiveness.
const voiceOutputNodes=new WeakMap();
function voiceOutput(ctx){
 if(!$('smooth-volume')?.checked||typeof ctx.createDynamicsCompressor!=='function')return ctx.destination;
 let compressor=voiceOutputNodes.get(ctx);
 if(!compressor){
   compressor=ctx.createDynamicsCompressor();
   compressor.threshold.value=-27;
   compressor.knee.value=18;
   compressor.ratio.value=2.8;
   compressor.attack.value=0.008;
   compressor.release.value=0.24;
   if(typeof ctx.createGain==='function'){
     const gain=ctx.createGain();gain.gain.value=1.14;
     compressor.connect(gain);gain.connect(ctx.destination);
   }else compressor.connect(ctx.destination);
   voiceOutputNodes.set(ctx,compressor);
 }
 return compressor;
}
function createVoicePlayer(blob,voice){
 const url=URL.createObjectURL(blob);speechAudioUrls.add(url);
 const player=document.createElement('audio');player.controls=true;player.preload='metadata';
 player.src=url;player.dataset.voiceId=voice;player.style.display='block';
 player.style.maxWidth='100%';player.style.marginTop='5px';
 return player;
}
async function playNextSpeechPart(job){
 if(!job.autoplay||job.playing||job.cancelRequested)return;
 if(job.cursor>=job.parts.length){
   if(job.complete&&!job.playbackNotified){job.playbackNotified=true;if(currentPlaybackJob===job)currentPlaybackJob=null;window.EchoVoice?.resumeAfterReply();}
   return;
 }
 currentPlaybackJob=job;
 const audio=job.parts[job.cursor];
 job.playing=true;
 audio.onended=()=>{job.playing=false;job.cursor++;void playNextSpeechPart(job)};
 audio.onerror=()=>{job.playing=false;job.autoplay=false;stopActiveSpeech(true);notice('Audio playback error. Try the part player manually.','error');window.EchoVoice?.stop();};
 try{audio.currentTime=0;await audio.play()}
 catch(e){job.playing=false;job.autoplay=false;
   stopActiveSpeech(true);notice('Browser blocked audio autoplay. Click Play manually or restart voice mode.','error');window.EchoVoice?.stop();}
}
function createPcmBuffer(context, encoded, sampleRate){
 const binary=atob(encoded);
 if(!binary.length||binary.length%2||binary.length>3_000_000)throw new Error('Invalid PCM voice chunk');
 if(!Number.isFinite(sampleRate)||sampleRate<8000||sampleRate>96000)throw new Error('Invalid voice sample rate');
 const length=binary.length/2;
 const data=context.createBuffer(1,length,sampleRate);
 const channel=data.getChannelData(0);
 for(let i=0;i<length;i++){
   const lo=binary.charCodeAt(2*i), hi=binary.charCodeAt(2*i+1);
   const raw=lo|(hi<<8);channel[i]=((raw&0x8000)?raw-0x10000:raw)/32768;
 }
 return data;
}
// Bounded lifecycle diagnostics contain identifiers/counts only, never speech text.
function speechDiagnostic(job,event,details={}){
 if(!job.id)job.id=`speech-${Date.now()}-${++speechJobSequence}`;
 console.info('[EchoForge speech]',JSON.stringify({job_id:job.id,event,...details}));
}
function clearFastQueue(job){
 job.playbackEpoch=(job.playbackEpoch||0)+1;
 job.cancelReplay?.();job.cancelReplay=null;job.replayPending=false;
 for(const node of job.nodes||[]){node.onended=null;try{node.stop()}catch{}}
 job.nodes=[];
}
function finishFastPlayback(job){
 if(currentPlaybackJob!==job||!job.complete||job.nodes.length||job.cancelRequested||job.replayPending||job.playbackNotified)return;
 job.playbackNotified=true;currentPlaybackJob=null;
 speechDiagnostic(job,'playback_completed');
 window.EchoVoice?.resumeAfterReply();
}
function playFastBuffer(job,buffer,gapBeforeMs=0){
 if(job.cancelRequested)return;
 const epoch=job.playbackEpoch||0;
 const node=job.ctx.createBufferSource();node.buffer=buffer;node.connect(voiceOutput(job.ctx));
 // Respect punctuation gaps when packets are queued; do not add extra delay
 // if slow inference already inserted a longer gap in real time.
 job.scheduledUntil=Math.max(job.scheduledUntil+gapBeforeMs/1000,job.ctx.currentTime+0.035);
 node.start(job.scheduledUntil);
 job.scheduledUntil+=buffer.duration;
 job.nodes.push(node);
 node.onended=()=>{
   if(epoch!==(job.playbackEpoch||0))return;
   job.nodes=job.nodes.filter(n=>n!==node);
   finishFastPlayback(job);
 };
}
function replayFastSpeech(job){
 if(!job.complete||!job.buffers.length)return;
 if(currentPlaybackJob&&currentPlaybackJob!==job)stopActiveSpeech(true,'superseded');
 clearFastQueue(job);
 if(job.ctx.state==='closed'){
   const AudioEngine=window.AudioContext||window.webkitAudioContext;
   job.ctx=new AudioEngine();job.ownsContext=true;
 }
 job.cancelRequested=false;job.cancellationNotified=false;job.playbackNotified=false;job.replayPending=true;
 job.scheduledUntil=job.ctx.currentTime+0.05;
 currentPlaybackJob=job;window.EchoVoice?.pauseForResponse();
 const epoch=job.playbackEpoch,context=job.ctx;
 speechDiagnostic(job,'replay_started',{playback_epoch:epoch});
 // Stopping/replacing a pending replay settles our continuation immediately.
 const cancelled=new Promise(resolve=>{job.cancelReplay=resolve});
 return Promise.race([Promise.resolve().then(()=>context.resume()),cancelled]).then(()=>{
   if(epoch!==job.playbackEpoch||job.cancelRequested||currentPlaybackJob!==job)return;
   job.replayPending=false;job.cancelReplay=null;
   for(let i=0;i<job.buffers.length;i++)playFastBuffer(job,job.buffers[i],job.bufferGaps[i]||0);
 }).catch(()=>{
   if(epoch!==job.playbackEpoch||job.cancelRequested||currentPlaybackJob!==job)return;
   clearFastQueue(job);job.cancelRequested=true;currentPlaybackJob=null;
   if(job.ownsContext)void job.ctx.close().catch(()=>{});
   speechDiagnostic(job,'failed',{stage:'replay_audio_context'});
   notice('Browser audio replay failed. Click Replay to try again.','error');
   window.EchoVoice?.stop();
 });
}
async function speakFastReply(text,language,button){
 if(speechInFlight){notice('Previous voice inference is releasing the GPU; please retry.','error');return}
 const voice=$('voice-select').value;
 if(!voice){notice('Select a saved voice profile.','error');return}
 const cached=button?speechJobs.get(button):null;
 if(cached?.type==='fast'&&cached.complete&&cached.voice===voice&&cached.text===text){return replayFastSpeech(cached)}
 stopActiveSpeech(true);
 const AudioEngine=window.AudioContext||window.webkitAudioContext;
 if(!AudioEngine){notice('This browser does not support streaming audio.','error');return}
 const sharedCtx=window.EchoVoice?.audioContext?.();
 const ctx=sharedCtx||new AudioEngine();
 const job={type:'fast',voice,text,button,language,parts:[],buffers:[],bufferGaps:[],nodes:[],ctx,
    ownsContext:!sharedCtx,complete:false,cancelRequested:false,scheduledUntil:ctx.currentTime+0.06};
 speechInFlight=true;activeSpeechJob=job;currentPlaybackJob=job;
 window.EchoVoice?.pauseForResponse();
 const controller=new AbortController();speechController=controller;
 if(button){button.textContent='Waiting for first audio (may include model loading)…';speechJobs.set(button,job)}
 speechDiagnostic(job,'initiated');
 const start=performance.now();const segments=language==='en' && currentHealth?.qwen_runtime==='external' ? naturalSpeechChunks(text,80) : speechChunks(text,currentHealth?.qwen_runtime==='external'?80:210);
 let firstAudioTime=null, totalChunks=0;
 try{
   await ctx.resume();
   for(let segmentIndex=0;segmentIndex<segments.length;segmentIndex++){
     const segment=segments[segmentIndex];
     if(job.cancelRequested)break;
     let firstPacketOfPhrase=true,requestId=null,receivedLogged=false;
     const response=await api('/api/speak/stream',{method:'POST',headers:{'Content-Type':'application/json'},
       body:JSON.stringify({voice_id:voice,language,text:segment}),signal:controller.signal});
     const correlate=raw=>{
       if(typeof raw==='string'&&/^[0-9a-f]{32}$/.test(raw))requestId=raw;
       if(requestId&&!receivedLogged){receivedLogged=true;speechDiagnostic(job,'received',{segment:segmentIndex+1,request_id:requestId});}
     };
     correlate(response.headers?.get?.('X-Echo-Request-ID'));
     const reader=response.body?.getReader();
     if(!reader)throw new Error('Streaming fetch not available in this browser');
     const decoder=new TextDecoder();let pending='';
     const contract=new window.EchoStreamContract();
     async function consume(line){
       if(!line.trim())return;
       const item=JSON.parse(line);
       correlate(item.request_id);
       contract.accept(item);
       if(item.event==='done')speechDiagnostic(job,'stream_done',{segment:segmentIndex+1,request_id:requestId,chunks:contract.chunks});
       if(item.event!=='audio')return;
       if(job.cancelRequested)return;
       const buffer=createPcmBuffer(ctx,item.pcm16,item.sample_rate);
       const gapMs=firstPacketOfPhrase && segmentIndex>0 && $('natural-pauses')?.checked ? phrasePauseMs(segments[segmentIndex-1],language) : 0;
       if(firstPacketOfPhrase)speechDiagnostic(job,'first_audio',{segment:segmentIndex+1,request_id:requestId,elapsed_ms:Math.round(performance.now()-start)});
       firstPacketOfPhrase=false;
       job.buffers.push(buffer);job.bufferGaps.push(gapMs);
       playFastBuffer(job,buffer,gapMs);totalChunks++;
       if(firstAudioTime===null){
         firstAudioTime=(performance.now()-start)/1000;
         showLatency(`First streamed audio: ${firstAudioTime.toFixed(2)}s • End-to-end: ${((performance.now()-lastTurnStarted)/1000).toFixed(2)}s`);
       }
     }
     try {
     while(true){const {done,value}=await reader.read();if(done)break;
       pending+=decoder.decode(value,{stream:true});let end;
       while((end=pending.indexOf('\n'))!==-1){await consume(pending.slice(0,end));pending=pending.slice(end+1)}
       if(job.cancelRequested)break;
     }
     pending+=decoder.decode();if(pending.trim()&&!job.cancelRequested)await consume(pending);
     if(!job.cancelRequested)contract.finish();
     } finally {try{await reader.cancel()}catch{}reader.releaseLock();}
   }
   job.complete=!job.cancelRequested;
   if(job.complete){
     if(button)button.textContent='▶ Replay full reply';
     notice(`Streamed ${totalChunks} audio packets in ${((performance.now()-start)/1000).toFixed(1)}s. Playback may continue.`,'ok');
     finishFastPlayback(job);
   }
 }catch(e){
   const cancelled=controller.signal.aborted||job.cancelRequested;
   // Stop queued PCM before rearming the microphone; never keep playing a failed turn.
   stopActiveSpeech(true,cancelled?'stop_or_interrupt':'stream_failure');
   if(!cancelled){speechDiagnostic(job,'failed',{stage:'stream_or_playback'});notice('Streaming voice failed: '+e.message,'error');window.EchoVoice?.stop()}
   else notice('Speech intentionally cancelled.');
   if(button)button.textContent=cancelled?'▶ Generate speech again':'▶ Retry speech generation';
 }finally{
   speechInFlight=false;if(activeSpeechJob===job)activeSpeechJob=null;
   if(speechController===controller)speechController=null;
 }
}
function replaySpeech(job){
 if(job.type==='fast'){replayFastSpeech(job);return;}
 window.EchoVoice?.pauseForResponse();
 if(!job.complete){notice('The full response is not generated yet.','error');return}
 for(const p of job.parts){p.pause();p.onended=null}
 currentPlaybackJob=job;
 job.playing=false;job.cursor=0;job.autoplay=true;job.cancelRequested=false;job.playbackNotified=false;
 void playNextSpeechPart(job);
}
function stopActiveSpeech(silent=false,reason='stop_or_interrupt'){
 const job=activeSpeechJob||currentPlaybackJob;
 if(!job)return;job.cancelRequested=true;job.autoplay=false;
 if(job.type==='fast'){
   speechController?.abort();
   clearFastQueue(job);
   if(reason!=='stream_failure'&&!job.cancellationNotified){job.cancellationNotified=true;speechDiagnostic(job,'cancelled',{reason});}
   if(job.ownsContext)void job.ctx.close().catch(()=>{});
   if(job.button)job.button.textContent=job.complete?'▶ Replay full reply':'▶ Retry speech generation';
   if(currentPlaybackJob===job)currentPlaybackJob=null;
   return;
 }
 speechController?.abort();
 for(const part of job.parts){part.pause();part.onended=null;}
 if(job.status)job.status.textContent='Speech interrupted. Previously generated audio may remain playable.';
 if(job.button)job.button.textContent='▶ Retry speech generation';
 if(currentPlaybackJob===job)currentPlaybackJob=null;
 if(!silent)notice('Speech playback stopped. GPU inference may finish its current segment before releasing memory.');
}
async function speakReply(text,language,button=null,{continuous=true}={}){
 if(['faster','external'].includes(currentHealth?.qwen_runtime)&&languageSpeech[language]?.engine==='qwen'){
   return speakFastReply(text,language,button);
 }
 if(!canSpeakLanguage(language)){
   notice('Voice cloning is not configured for this language. Worldwide text chat remains available.','error');return;
 }
 const voice=$('voice-select').value;
 if(!voice){notice('Save/select a voice profile first.','error');return}
 const backend=currentHealth?.tts_backend || 'none';
 if(backend==='none'){notice('Speech is disabled. Enable ECHO_TTS_BACKEND in .env.','error');return}
 const cached=button?speechJobs.get(button):null;
 if(cached && cached===activeSpeechJob && speechInFlight){stopActiveSpeech();return;}
 if(cached && cached.voice===voice && cached.text===text && cached.complete){
   replaySpeech(cached);return;
 }
 if(speechInFlight){notice('Previous speech synthesis is still running. Wait for the GPU to release it.','error');window.EchoVoice?.stop();return}
 if(currentPlaybackJob)stopActiveSpeech(true);
 const segments=speechChunks(text);
 if(!segments.length)return;
 if(segments.length>60){notice('Speech exceeds the 60-part local safety limit. Request a shorter response.','error');return}
 speechInFlight=true;
 const job={voice,text,language,button,parts:[],complete:false,cancelRequested:false,playing:false,cursor:0,autoplay:true,continuous,playbackNotified:false};
 activeSpeechJob=job;window.EchoVoice?.pauseForResponse();
 const controller=new AbortController();speechController=controller;
 if(button){
   const prior=button.parentElement.querySelector('.speech-clips');
   if(prior){prior.querySelectorAll('audio').forEach(p=>{
     speechAudioUrls.delete(p.src);URL.revokeObjectURL(p.src)
   });prior.remove()}
   const holder=document.createElement('div');holder.className='speech-clips';holder.style.marginTop='8px';
   const status=document.createElement('small');status.className='speech-status';
   status.textContent=`Preparing ${segments.length} speech segment${segments.length===1?'':'s'}…`;
   holder.append(status);button.insertAdjacentElement('afterend',holder);
   job.holder=holder;job.status=status;speechJobs.set(button,job);
   button.disabled=false; // Clicking the active button requests stop after the current segment.
 }
 const start=performance.now();
 try{
   for(let i=0;i<segments.length;i++){
     if(job.cancelRequested)break;
     if(button)button.textContent=`Generating ${i+1}/${segments.length}… • Stop`;
     notice(`Generating speech part ${i+1} of ${segments.length} locally. You can replay finished parts.`);
     const res=await api('/api/speak',{method:'POST',headers:{'Content-Type':'application/json'},
       body:JSON.stringify({voice_id:voice,language,text:segments[i]}),signal:controller.signal});
     const blob=await res.blob();
     if(!blob.size)throw new Error(`Part ${i+1} returned empty audio`);
     const player=createVoicePlayer(blob,voice);
     const measured=res.headers.get('X-Echo-TTS-Seconds');
     const item=document.createElement('div');item.className='speech-part';item.style.marginTop='8px';
     const label=document.createElement('small');
     label.textContent=`Part ${i+1}/${segments.length}${measured?' — generated in '+Number(measured).toFixed(1)+'s':''}`;
     item.append(label,player);
     if(job.holder&&!continuous)job.holder.append(item);
     job.parts.push(player);
     if(i===0){
       const firstAudio=(performance.now()-start)/1000;
       showLatency(`Voice first segment: ${firstAudio.toFixed(1)}s • End-to-end since message: ${((performance.now()-lastTurnStarted)/1000).toFixed(1)}s`);
     }
     void playNextSpeechPart(job); // one listening experience, clips queued internally
     if(job.status)job.status.textContent=`Generated ${i+1}/${segments.length} parts`;
     console.info(`[EchoForge TTS] part ${i+1}/${segments.length}, chars=${segments[i].length}, serverSeconds=${measured||'unknown'}`);
   }
   job.complete=!job.cancelRequested;
   if(job.complete)void playNextSpeechPart(job); // notify once last playback ends
   if(button)button.textContent=job.complete?'▶ Replay full reply':'▶ Retry speech generation';
   if(job.status)job.status.textContent=job.complete
     ? `All ${segments.length} parts generated in ${((performance.now()-start)/1000).toFixed(1)}s (voice playback may continue).`
     : `Stopped after ${job.parts.length}/${segments.length} parts. Finished clips remain playable.`;
   notice(job.complete?'Voice generated. Playback continues automatically.':'Speech interrupted.','ok');
 }catch(e){
   if(!controller.signal.aborted)notice(`Speech stopped after ${job.parts.length}/${segments.length} parts: ${e.message}`,'error');
   if(job.status)job.status.textContent=`Stopped after ${job.parts.length}/${segments.length}. Previously generated clips remain playable.`;
   if(button)button.textContent='▶ Retry speech generation';
   if(!controller.signal.aborted)window.EchoVoice?.stop();
 }finally{speechInFlight=false;if(activeSpeechJob===job)activeSpeechJob=null;if(speechController===controller)speechController=null;if(button)button.disabled=false}
}
async function simulateCall(){if(!$('call-consent').checked){notice('Confirm test consent before simulating a call.','error');return}const text=$('customer-message').value.trim();if(!text){notice('Enter a customer question.','error');return}
 setBusy('simulate-call',true,'Simulating…');try{const data=await postJson('/api/business/simulate',{language:$('language').value,customer_message:text,knowledge:$('knowledge').value,recipient_opted_in:true});
 $('call-result').hidden=false;$('call-result').textContent=`SIMULATED CALL • NO PHONE DIALED\n\nCustomer: ${text}\n\nAI: ${data.reply}\n\n${data.note}`;notice('Business call simulation complete. No phone number was contacted.','ok');
 }catch(e){notice(e.message,'error')}finally{setBusy('simulate-call',false,'Simulating…')}}
// Selected language is a TEXT capability. Speech capability is explicit and separate.
function canSpeakLanguage(code){return languageSpeech[code]?.selectable===true;}
function updateLanguageNote(){
 const code=$('language').value;
 const item=worldwideCatalog.find(x=>x.code===code);
 const name=item?.name||code;
 const note=$('language-note');
 const canSpeak=canSpeakLanguage(code);
 const auto=$('auto-speak');
 if(!canSpeak){auto.checked=false;auto.disabled=true;}
 else auto.disabled=false;
 if(note)note.textContent=canSpeak
   ? `${name}: cloned speech uses ${languageSpeech[code].engine==='qwen'?(['faster','external'].includes(currentHealth?.qwen_runtime)?'experimental accelerated streaming Qwen3-TTS':'the existing Qwen3-TTS Base model'):'the existing Indian-language voice model'}. Voice similarity and speed are not guaranteed.`
   : `${name}: worldwide text chat (best effort). Cloned voice playback is not available with your installed engines. Microphone recognition may also be unavailable.`;
}
async function loadLanguages(){
 try{
   const data=await(await api('/api/capabilities')).json();
   languageSpeech=data.speech_by_language||{};
   worldwideCatalog=data.language_catalog||[];
   const selector=$('language');const previous=selector.value;
   selector.replaceChildren();
   // Native optgroups are accessible and allow keyboard type-to-select.
   if(worldwideCatalog.length){
     const groups=new Map();
     for(const lang of worldwideCatalog){
       if(!groups.has(lang.group)){
         const group=document.createElement('optgroup');group.label=lang.group;
         selector.append(group);groups.set(lang.group,group);
       }
       const voice=languageSpeech[lang.code]?.selectable===true;
       groups.get(lang.group).append(new Option(lang.name+(voice?' · voice preview':' · text only'),lang.code));
     }
   }else{
     for(const [code,name] of Object.entries(data.languages||{}))selector.add(new Option(name,code));
   }
   selector.value=Object.hasOwn(data.languages||{},previous)?previous:'en';
   updateLanguageNote();
 }catch(e){console.warn('Could not load language capability list',e);notice('Could not load worldwide language catalog.','error')}
}
async function init(){document.querySelectorAll('.mode').forEach(btn=>btn.addEventListener('click',()=>switchMode(btn.dataset.mode)));document.querySelectorAll('[data-prompt]').forEach(btn=>btn.addEventListener('click',()=>sendMessage(btn.dataset.prompt)));
 $('voice-select').addEventListener('change',()=>{window.EchoVoice?.stop();stopActiveSpeech(true)});
 $('language').addEventListener('change',()=>{
   window.EchoVoice?.stop();stopActiveSpeech(true);chatController?.abort();
   updateLanguageNote();
   const language=$('language').value;
   if(!canSpeakLanguage(language))notice('Text mode selected. Voice cloning is not configured for this language.');
 });
 $('chat-form').addEventListener('submit',e=>{e.preventDefault();sendMessage($('message').value)});
 $('stop-audio').addEventListener('click',()=>{stopActiveSpeech(false,'manual_stop');chatController?.abort();window.EchoVoice?.resumeAfterReply()});
 $('mic-btn').addEventListener('click',()=>toggleRecord('chat'));$('record-voice').addEventListener('click',()=>toggleRecord('voice'));
 $('voice-file').addEventListener('change',e=>{voiceBlob=e.target.files[0];if(!voiceBlob)return;$('voice-preview').src=URL.createObjectURL(voiceBlob);$('voice-preview').hidden=false;$('voice-file-label').textContent=voiceBlob.name+' — '+Math.round(voiceBlob.size/1024)+' KB'});
 $('save-voice').addEventListener('click',saveVoice);$('refresh-voices').addEventListener('click',refreshVoices);$('simulate-call').addEventListener('click',simulateCall);
 $('setup-btn').addEventListener('click',()=>$('setup-modal').showModal());$('close-modal').addEventListener('click',()=>$('setup-modal').close());
 try{const health=await(await api('/api/health')).json();currentHealth=health;const pill=$('brain-pill');pill.textContent=health.llm_backend==='demo'?'DEMO BRAIN':'LOCAL '+health.llm_backend.toUpperCase();pill.className='pill '+(health.llm_backend==='demo'?'warning':'success');if(health.llm_backend==='demo')notice('Demo brain active. For genuine AI responses, run Ollama and set ECHO_LLM_BACKEND=ollama.','');}
 catch(e){notice(e.message,'error')};await loadLanguages();await refreshVoices();}
document.addEventListener('DOMContentLoaded',init);
