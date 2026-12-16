/* Transport completeness, not proof of spoken-word or perceptual correctness. */
class EchoStreamContract {
  constructor(){this.chunks=0;this.done=false;this.rate=null;}
  accept(item){
    if(this.done)throw new Error('Audio arrived after stream completion');
    if(item.event==='error')throw new Error(`${item.code||'generation_failed'}: ${item.message||'Speech generation failed'}`);
    if(item.event==='audio'){
      if(this.rate!==null&&this.rate!==item.sample_rate)throw new Error('PCM sample rate changed within a segment');
      this.rate=item.sample_rate;this.chunks++;return;
    }
    if(item.event==='done'){
      if(!this.chunks||item.chunks!==this.chunks)throw new Error('Incomplete audio: completion count mismatch');
      this.done=true;return;
    }
    throw new Error('Unexpected speech stream event');
  }
  finish(){if(!this.done)throw new Error('Transport ended before speech completion; audio is incomplete');}
}
if(typeof window!=='undefined')window.EchoStreamContract=EchoStreamContract;
if(typeof module!=='undefined')module.exports=EchoStreamContract;
