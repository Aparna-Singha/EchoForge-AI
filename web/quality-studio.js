(() => {
  const el = id => document.getElementById(id);
  let busy = false;
  async function json(url, options) {
    const response = await fetch(url, options);
    const body = await response.json();
    if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'Check the selected voice, language and text length.');
    return body;
  }
  async function preflight() {
    el('hq-preflight').textContent = 'Checking local services and GPU memory…';
    try {
      const p = await json('/api/hq/preflight');
      const memory = p.gpu.state === 'measured' ? `${(p.gpu.free_mib/1024).toFixed(2)} GiB free of ${(p.gpu.total_mib/1024).toFixed(2)} GiB (nvidia-smi, before CUDA initialization)` : 'Unknown — measurement unavailable';
      const callActive = el('conversation-toggle').getAttribute('aria-pressed') === 'true';
      const reasons = [...p.reasons];
      if(callActive) reasons.push('End this active voice conversation first.');
      el('hq-preflight').textContent = `Fast TTS: ${p.fast_tts}. Ollama: ${p.ollama.state}${p.ollama.models.length ? ' — loaded: '+p.ollama.models.join(', ') : ' — no verified loaded models'}. GPU: ${memory}. ${reasons.length ? 'Blocked: '+reasons.join(' ') : 'Ready for worker checks; memory is not reserved.'} Checked ${new Date(p.checked_at).toLocaleTimeString()}.`;
      return p.can_begin && !callActive;
    } catch(e) { el('hq-preflight').textContent = 'Readiness unavailable: '+e.message; return false; }
  }
  async function refresh() {
    try {
      const {voices} = await json('/api/voices');
      const previous = el('hq-voice').value;
      el('hq-voice').replaceChildren(new Option('Select a saved voice', ''));
      voices.forEach(v => el('hq-voice').add(new Option(v.name, v.id)));
      if (voices.some(v => v.id === previous)) el('hq-voice').value = previous;
    } catch(e) { el('hq-status').textContent = e.message; }
  }
  async function follow(id) {
    for (;;) {
      const job = await json('/api/hq/jobs/' + encodeURIComponent(id));
      if (job.status === 'failed') throw new Error(job.error);
      if (job.status === 'complete') {
        el('hq-audio').src = job.download_url; el('hq-audio').hidden = false;
        el('hq-download').href = job.download_url; el('hq-download').download = `echoforge-hq-${id}.wav`; el('hq-download').hidden = false;
        el('hq-status').textContent = `Ready. ${job.metrics.audio_seconds.toFixed(2)} seconds of audio. Preview and download below. Restart fast TTS to return to live speech.`;
        sessionStorage.removeItem('echo-hq-job'); return;
      }
      el('hq-status').textContent = 'Generating — loading the model and synthesizing speech. Other conversation work is temporarily unavailable. You can leave this page open.';
      await new Promise(resolve => setTimeout(resolve, 2000));
    }
  }
  function controls(value) {busy=value;el('hq-fields').disabled=value;el('hq-mode').disabled=value;el('hq-form').setAttribute('aria-busy', String(value));}
  document.addEventListener('DOMContentLoaded', () => {
    el('hq-mode').onchange = () => {el('hq-fields').hidden = el('hq-mode').value !== 'hq'; if(el('hq-mode').value==='hq') {refresh();preflight();}};
    el('hq-refresh').onclick = refresh;
    el('hq-check').onclick = preflight;
    el('hq-form').onsubmit = async event => {
      event.preventDefault(); if(busy || el('hq-mode').value !== 'hq') return;
      if(el('conversation-toggle').getAttribute('aria-pressed') === 'true') {el('hq-status').textContent='End the active voice conversation before generating HQ audio.';return;}
      const payload={voice_id:el('hq-voice').value,language:el('hq-language').value,text:el('hq-text').value};
      controls(true);el('hq-status').textContent='Checking resources…';el('hq-audio').hidden=true;el('hq-download').hidden=true;
      try {if(!await preflight()) {el('hq-status').textContent='HQ is blocked. Follow the readiness instructions, then retry.';return;} const job=await json('/api/hq/jobs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});sessionStorage.setItem('echo-hq-job',job.id);await follow(job.id);}
      catch(e) {el('hq-status').textContent=e.message;}
      finally {controls(false);}
    };
    const saved=sessionStorage.getItem('echo-hq-job');
    if(saved){el('hq-mode').value='hq';el('hq-fields').hidden=false;controls(true);follow(saved).catch(e=>{el('hq-status').textContent=e.message;}).finally(()=>controls(false));}
  });
})();
