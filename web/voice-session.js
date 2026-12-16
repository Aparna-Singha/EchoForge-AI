/* EchoForge v0.7.2: adjustable barge-in and thoughtful 3–4s voice turn ending.
 * RMS voice activity detection (VAD) is heuristic, NOT a neural VAD.
 * Audio is recorded using MediaRecorder; retaining its WebM header is essential;
 * silence ends the turn, then the existing local /api/transcribe endpoint runs.
 * Optional interruption monitor remains armed while EchoForge responds;
 * headphones strongly recommended to prevent speaker echo.
 */
(() => {
 'use strict';
 const id = name => document.getElementById(name);
 let active = false, phase = 'off', stream = null, context = null;
 let source = null, analyser = null, recorder = null, raf = 0, captureController = null;
 let turn = 0, pieces = [], detected = false, speechAt = 0, lastLoud = 0, onsetAt = 0;
 let sampleBuffer = null, noise = 0.012, recordingStarted = 0, asrSeconds = null;
 const MAX_TURN_MS = 90000, MIN_SPEECH_MS = 350;
 // Send after a full 3–4 seconds of silence; audible fillers such as 'um' or
 // 'ah' count as speech and restart the timer. No word-level semantics claimed.
 function endSilenceMs(){
   const choice=Number(id('end-silence')?.value);
   return [3000,3500,4000].includes(choice)?choice:3500;
 }
 // Previous v0.7 hard-coded a very high 0.075 RMS and 350ms confirmation:
 // on quiet laptop microphones normal speech could never trigger an interruption.
 // Adjustable thresholds use the ambient floor learned from quiet mic frames.
 // High sensitivity increases false triggers; headphones are still recommended.
 const BARGE_PRESETS = {
   sensitive: {min:0.012, factor:2.1, confirmMs:170},
   balanced:  {min:0.022, factor:2.7, confirmMs:240},
   cautious:  {min:0.045, factor:4.0, confirmMs:350}
 };
 let lastMeterAt = 0;
 function preset(){return BARGE_PRESETS[id('barge-sensitivity')?.value] || BARGE_PRESETS.balanced;}
 function showMeter(message){const label=id('barge-monitor');if(label)label.textContent=message;}
 function status(message){const label=id('conversation-status');if(label)label.textContent=message;}
 function view(){
   const button=id('conversation-toggle'), interrupt=id('interrupt-turn');
   if(button){button.textContent=active?'■ End voice conversation':'🎙 Start voice conversation';button.setAttribute('aria-pressed',String(active));}
   if(interrupt)interrupt.disabled=!active || phase==='listening';
 }
 function disconnectRecorder(){
   if(raf)cancelAnimationFrame(raf);raf=0;
   if(recorder){
     const old=recorder;recorder=null;
     old.onstop=null;old.ondataavailable=null;
     if(old.state==='recording')try{old.stop()}catch{}
   }
 }
 function pauseForResponse(){
   if(!active)return;
   if(id('auto-barge')?.checked){
     // Maintain a separate microphone recording while EchoForge speaks. If the
     // user interrupts, the buffered pre-roll preserves the start of the turn.
     phase='ready';arm(true);
   }else{
     turn++;disconnectRecorder();phase='responding';
     status('EchoForge responding — press Interrupt & talk to speak again');view();
   }
 }
 function resumeAfterReply(){
   if(!active)return;
   if(phase==='listening')return;
   phase='ready';
   try{arm()}catch(err){notice('Microphone restart failed: '+err.message,'error');stop()}
 }
 function stop(){
   active=false;turn++;
   captureController?.abort();captureController=null;
   disconnectRecorder();
   if(stream){stream.getTracks().forEach(track=>track.stop());stream=null;}
   try{source?.disconnect()}catch{}source=null;
   try{analyser?.disconnect()}catch{}analyser=null;
   if(context){void context.close().catch(()=>{});context=null;}
   phase='off';showMeter('Interruption monitor inactive');status('Voice conversation off');view();
 }
 async function start(){
   if(active)return;
   if(!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder){notice('Browser microphone recording is unavailable. Use Chrome or Edge on localhost.','error');return}
   const lang=id('language')?.value;
   if(!canSpeakLanguage(lang)){notice('Voice conversation requires a supported speech language. Other languages remain available for text chat.','error');return}
   if(!id('voice-select')?.value){notice('Select your saved voice profile before starting voice conversation.','error');return}
   if(currentHealth?.tts_backend==='none'){notice('TTS is disabled in the local server configuration.','error');return}
   if(currentHealth?.stt_backend==='whisper' && currentHealth?.stt_installed===false){notice('Install requirements-speech.txt to enable local voice input.','error');return}
   try{
     stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true,channelCount:1}});
     const AudioEngine=window.AudioContext||window.webkitAudioContext;
     if(!AudioEngine)throw new Error('Web Audio API is not available');
     context=new AudioEngine();await context.resume();
     source=context.createMediaStreamSource(stream);analyser=context.createAnalyser();
     analyser.fftSize=2048;analyser.smoothingTimeConstant=0.2;source.connect(analyser);
     sampleBuffer=new Uint8Array(analyser.fftSize);active=true;noise=0.012;phase='ready';
     arm();notice('Voice conversation enabled. Speak naturally and pause to send.','ok');
   }catch(err){stop();notice('Could not start microphone: '+err.message,'error')}
 }
 function frame(run){
   if(!active||(phase!=='listening'&&phase!=='responding')||run!==turn)return;
   analyser.getByteTimeDomainData(sampleBuffer);
   let sum=0;
   for(let i=0;i<sampleBuffer.length;i++){
     const sample=(sampleBuffer[i]-128)/128;sum+=sample*sample;
   }
   const rms=Math.sqrt(sum/sampleBuffer.length),now=performance.now();
   // MediaRecorder WebM fragments cannot be truncated by removing their first
   // piece; rotate quiet recordings instead to retain a decodable header.
   if(!detected&&!onsetAt&&now-recordingStarted>(phase==='responding'?5000:15000)){
     arm(phase==='responding');return;
   }
   if(phase==='responding'){
     // The microphone remains armed while EchoForge speaks. Detect the USER'S
     // incoming audio, not the TTS playback signal; AEC is best-effort.
     // A short, sustained rise relative to the quiet-room noise floor is
     // more reliable than the old fixed 0.075 RMS gate.
     const config=preset(),level=Math.max(config.min,noise*config.factor);
     if(now-lastMeterAt>350){
       showMeter(`Mic ${rms.toFixed(3)} · interrupt at ${level.toFixed(3)} · ${id('barge-sensitivity')?.selectedOptions?.[0]?.textContent || 'Balanced'}`);
       lastMeterAt=now;
     }
     if(rms>level){
       if(!onsetAt)onsetAt=now;
       if(now-onsetAt>=config.confirmMs){
         stopCurrentChat();stopActiveSpeech(true);
         phase='listening';detected=true;
         speechAt=onsetAt;lastLoud=now;
         showMeter('User speech detected — assistant playback stopped');
         status('Interruption detected — continue speaking');view();
         // Keep the current recorder and its buffered pre-roll intact.
       }
     }else{onsetAt=0;noise=Math.max(0.003,Math.min(0.045,noise*.975+Math.min(rms,0.045)*.025));}
     raf=requestAnimationFrame(()=>frame(run));
     return;
   }
   // A softer continuation threshold catches low-volume fillers after an
   // established utterance without making initial speech onset overly eager.
   const threshold=Math.max(detected?0.012:0.018,noise*(detected?2.1:3.1));
   if(!detected){noise=Math.max(0.005,Math.min(0.045,noise*.975+Math.min(rms,0.045)*.025));}
   // Require sustained microphone activity so a click doesn't restart the timer.
   if(rms>threshold){
     if(!onsetAt)onsetAt=now;
     if(!detected && now-onsetAt>=100){
       detected=true;speechAt=onsetAt;lastLoud=now;
       status('Listening — pause for 3–4 seconds when finished');
     } else if(detected && now-onsetAt>=75){
       lastLoud=now; // includes fillers: 'um', 'ah', etc. if audible to mic
     }
   }else{onsetAt=0;}
   if(detected && now-speechAt>=MIN_SPEECH_MS && now-lastLoud>=endSilenceMs()){finish(run);return}
   if(detected && now-speechAt>MAX_TURN_MS){finish(run);return}
   if(detected && now-lastMeterAt>450){
     const remaining=Math.max(0,(endSilenceMs()-(now-lastLoud))/1000);
     status(`Listening — ${remaining.toFixed(1)}s of silence left to send`);
     lastMeterAt=now;
   }
   raf=requestAnimationFrame(()=>frame(run));
 }
 function arm(monitorResponse=false){
   if(!active||!stream||!analyser)return;
   disconnectRecorder();
   phase=monitorResponse?'responding':'listening';const run=++turn;pieces=[];detected=false;speechAt=0;lastLoud=0;onsetAt=0;
   const mime=['audio/webm;codecs=opus','audio/webm','audio/mp4'].find(type=>MediaRecorder.isTypeSupported(type));
   recorder=mime?new MediaRecorder(stream,{mimeType:mime}):new MediaRecorder(stream);
   const filetype=recorder.mimeType||'audio/webm';
   recorder.ondataavailable=event=>{
     if(run!==turn||!event.data?.size)return;
     pieces.push(event.data);
     // Never shift chunks out of a WebM recording: the FIRST chunk may hold
     // the EBML header. Dropping it causes decoders to fail or hallucinate.
   };
   recorder.onstop=async()=>{
     if(run!==turn||!active)return;
     phase='transcribing';status('Transcribing your speech locally…');view();
     const data=new Blob(pieces,{type:filetype});pieces=[];
     if(data.size<900){status('No clear speech — listening again');phase='ready';arm();return}
     const upload=new FormData();upload.append('audio',data,filetype.includes('mp4')?'turn.mp4':'turn.webm');
     upload.append('language',id('input-language')?.value==='selected'?id('language').value:'auto');
     const controller=new AbortController();captureController=controller;
     try{
       const response=await api('/api/transcribe',{method:'POST',body:upload,signal:controller.signal});
       const transcript=await response.json();
       if(!active||run!==turn)return;
       if(!transcript.text?.trim()){status('No speech detected — listening again');phase='ready';arm();return}
       asrSeconds=transcript.transcription_seconds ?? null;
       phase='responding';pauseForResponse();
       status(`Recognized in ${asrSeconds ?? 'n/a'}s — thinking…`);view();
       await sendMessage(transcript.text.trim(),{fromVoice:true});
     }catch(err){
       if(!active||run!==turn||controller.signal.aborted)return;
       notice('Voice input failed: '+err.message,'error');phase='ready';arm();
     }finally{if(captureController===controller)captureController=null}
   };
   recorder.start(200);recordingStarted=performance.now();if(!monitorResponse)showMeter('Interruption monitor ready — activates while EchoForge responds');status(monitorResponse?'EchoForge responding — speak to interrupt (headphones recommended)':'Listening — speak, then pause for 3–4 seconds');view();
   raf=requestAnimationFrame(()=>frame(run));
 }
 function finish(run){
   if(!active||run!==turn||phase!=='listening')return;
   if(raf)cancelAnimationFrame(raf);raf=0;
   status('Processing your voice…');phase='transcribing';view();
   if(recorder?.state==='recording')recorder.stop();
 }
 function interrupt(){
   if(!active)return;
   stopCurrentChat();stopActiveSpeech(true);
   // The current GPU inference cannot necessarily be cancelled midway;
   // interruption immediately stops browser playback and incoming requests.
   phase='ready';arm();
   notice('Listening to your interruption. The GPU may finish its current speech segment before new synthesis.');
 }
 function toggle(){if(active){stop();stopCurrentChat();stopActiveSpeech(true)}else void start()}
 window.EchoVoice={start,stop,pauseForResponse,resumeAfterReply,interrupt,isActive:()=>active,audioContext:()=>context,asrSeconds:()=>asrSeconds};
 document.addEventListener('DOMContentLoaded',()=>{
   id('conversation-toggle')?.addEventListener('click',toggle);
   id('interrupt-turn')?.addEventListener('click',interrupt);
   id('auto-barge')?.addEventListener('change',()=>{
     if(active&&phase==='responding')pauseForResponse();
     if(!id('auto-barge')?.checked)showMeter('Automatic interruption disabled — use Interrupt & talk');
   });
   id('end-silence')?.addEventListener('change',()=>{
     if(active&&phase==='listening')status('End-of-turn pause updated. Speak, then stay silent to send.');
   });
   id('barge-sensitivity')?.addEventListener('change',()=>{
     showMeter('Sensitivity updated. Test while EchoForge speaks; use headphones.');
   });
   view();
 });
})();
