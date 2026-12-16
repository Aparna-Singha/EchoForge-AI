const assert=require('node:assert/strict');
const Contract=require('../web/stream-contract.js');
const audio={event:'audio',sample_rate:24000,pcm16:'AAA='};
let c=new Contract();c.accept(audio);assert.throws(()=>c.finish(),/before speech completion/);
c=new Contract();assert.throws(()=>c.accept({event:'done',chunks:0}),/count mismatch/);
c=new Contract();c.accept(audio);assert.throws(()=>c.accept({event:'done',chunks:2}),/count mismatch/);
c=new Contract();c.accept(audio);c.accept({event:'done',chunks:1});c.finish();assert.throws(()=>c.accept(audio),/after stream completion/);
c=new Contract();assert.throws(()=>c.accept({event:'error',message:'GPU failed'}),/generation_failed/);
c=new Contract();c.accept(audio);assert.throws(()=>c.accept({...audio,sample_rate:16000}),/sample rate/);
console.log('6 stream-contract scenarios passed');
const vm=require('node:vm'),fs=require('node:fs');
async function playbackCase(events,fail){
 let stopped=0,micStopped=0,cancelled=0,resumed=0;
 const elements=new Map();
 const get=id=>{if(!elements.has(id))elements.set(id,{value:id==='voice-select'?'voice1':'en',checked:false,textContent:'',className:''});return elements.get(id);};
 class Context {
  constructor(){this.state='running';this.currentTime=0;this.destination={};}
  resume(){return Promise.resolve();}close(){this.state='closed';return Promise.resolve();}
  createBuffer(ch,n,sr){return {duration:n/sr,getChannelData:()=>new Float32Array(n)};}
  createBufferSource(){return {connect(){},start(){},stop(){stopped++;}};}
 }
 const bytes=new TextEncoder().encode(events.map(e=>JSON.stringify(e)).join('\n')+'\n');let read=false;
 const ctx={console,performance,AbortController,DOMException,TextDecoder,atob,
 window:{addEventListener(){},AudioContext:Context,EchoVoice:{pauseForResponse(){},stop(){micStopped++;},resumeAfterReply(){resumed++;}}},
 document:{addEventListener(){},getElementById:get},fetch:async()=>({ok:true,body:{getReader:()=>({read:async()=>read?{done:true}:(read=true,{done:false,value:bytes}),cancel:async()=>{cancelled++;},releaseLock(){}})}})};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('web/stream-contract.js','utf8'),ctx);vm.runInContext(fs.readFileSync('web/app.js','utf8'),ctx);
 await vm.runInContext("currentHealth={qwen_runtime:'external'};speakFastReply('Hello','en',null)",ctx);
 assert.equal(cancelled,1);
 if(fail){assert.equal(stopped,1);assert.equal(micStopped,1);assert.equal(resumed,0);assert.match(get('banner').textContent,/failed/);}
 else {assert.equal(stopped,0);vm.runInContext('currentPlaybackJob.nodes[0].onended()',ctx);assert.equal(resumed,1);}
}
(async()=>{
 await playbackCase([audio],true);
 await playbackCase([audio,{event:'error',message:'injected GPU failure'}],true);
 await playbackCase([audio,{event:'done',chunks:1}],false);
 console.log('3 simulated browser lifecycle scenarios passed (no microphone hardware)');
})().catch(e=>{console.error(e);process.exitCode=1;});
