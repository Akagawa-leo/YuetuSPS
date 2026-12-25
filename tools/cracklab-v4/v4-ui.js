(() => {
  'use strict';
  const $=id=>document.getElementById(id), outputs=globalThis.CrackLabOutputs;
  const Solver=globalThis.CrackLabV4;
  let sim, frames=[], busy=false, stop=false;
  const cap=241;
  const time=s=>s.time??s.timeSec;
  function shown(){return frames[Number($('replay').value)] ?? frames.at(-1);}
  function render(){
    const state=shown();if(!state)return;
    $('replayLabel').textContent=` ${time(state).toFixed(3)} s`;
    $('status').textContent=`计算时刻 ${time(frames.at(-1)).toFixed(3)} s｜预览 ${time(state).toFixed(3)} s｜${state.edges.length} 条裂段`;
    $('legend').textContent=outputs.draw($('plot'),state,$('layer').value);
  }
  function record(){
    const s=sim.snapshot();frames.push(s);
    if(frames.length>cap)frames.splice(1,1); // Retain the initial state and latest 240 visualization snapshots.
    $('replay').max=frames.length-1;$('replay').value=frames.length-1;
    render();outputs.curve($('curve'),frames);
  }
  function load(pressure,farField=null){sim.setLoad({pressure,farField});$('pressure').value=pressure;}
  function farFieldInput(){
    if($('load-mode').value!=='uniaxial')return null;
    const a=number('tension-angle',0,180)*Math.PI/180,p=number('tension',0,30),c=Math.cos(a),s=Math.sin(a);
    return [p*c*c,p*s*s,p*c*s];
  }
  function reset(seed, pressure, allowSources, mode, longTerm, {farField=null,pathStencil='legacy',pathPolicy='energy'}={}){
    sim=new Solver({seed,pressure,maxSeeds:allowSources?3:0,nonlocal:mode==='nonlocal',longTerm:longTerm||{},farField,pathStencil,pathPolicy});
    frames=[];record();
  }
  function resetInputs(){
    const seed=number('seed',-2147483648,2147483647);
    if(!Number.isInteger(seed))throw new Error('种子必须为整数。');
    const farField=farFieldInput();
    reset(seed,farField?0:number('pressure',0,.5),$('sources').checked,$('mode').value,{fatigue:$('fatigue').checked,creep:$('creep').checked,degradation:$('degradation').checked},{farField,pathStencil:$('stencil').value,pathPolicy:$('path-policy').value});
  }
  function number(id,min,max){const text=$(id).value;if(!text.trim())throw new Error('请填写数值。');const n=Number(text);if(!(n>=min&&n<=max))throw new Error(`数值必须位于 ${min}–${max}。`);return n;}
  function setBusy(value){busy=value;for(const id of ['reset','load','demo','step','restore'])$(id).disabled=value;$('stop').disabled=!value;}
  function paint(){return new Promise(resolve=>requestAnimationFrame(()=>setTimeout(resolve,0)));}
  async function march(duration){
    let remaining=duration;
    while(remaining>1e-9&&!stop){
      const dt=Math.min(1,remaining);sim.step(dt);remaining-=dt;record();
      await paint();
    }
  }
  function safely(action){return async()=>{try{$('error').textContent='';await action();}catch(error){$('error').textContent=error.message;console.error(error);}};}
  async function job(action){if(busy||!sim)return;setBusy(true);stop=false;try{await action();}finally{setBusy(false);}}
  function download(data, name, mime){
    const blob=data instanceof Blob?data:new Blob([data],{type:mime});
    const href=URL.createObjectURL(blob), a=document.createElement('a');a.href=href;a.download=name;a.click();
    setTimeout(()=>URL.revokeObjectURL(href),1000);
  }
  function png(layer,name){
    const state=shown();if(!state)return;
    const canvas=document.createElement('canvas');canvas.width=canvas.height=750;
    outputs.draw(canvas,state,layer);
    canvas.toBlob(blob=>{if(blob)download(blob,name,'image/png');},'image/png');
  }
  if(typeof Solver!=='function'){$('error').textContent='V4 求解模块加载失败。';return;}
  $('reset').onclick=safely(resetInputs);
  $('load').onclick=safely(()=>{const farField=farFieldInput();load(farField?0:number('pressure',0,.5),farField);record();});
  $('step').onclick=safely(()=>job(()=>march(number('seconds',.125,180))));
  $('demo').onclick=safely(()=>job(async()=>{
    $('seed').value=42;$('sources').checked=true;$('mode').value='nonlocal';
    $('load-mode').value='ring';$('stencil').value='legacy';$('path-policy').value='energy';
    $('fatigue').checked=false;$('creep').checked=false;$('degradation').checked=false;
    reset(42,.1,true,'nonlocal',{});
    for(const p of [.1,0,.1]){if(stop)break;load(p);record();await march(60);}
  }));
  $('stop').onclick=()=>{stop=true;};
  $('layer').onchange=safely(render);$('replay').oninput=safely(render);
  $('json').onclick=safely(()=>download(JSON.stringify(shown(),null,2),'CrackLab-state.json','application/json'));
  $('csv').onclick=safely(()=>download(outputs.csv(frames),'CrackLab-history.csv','text/csv'));
  $('png').onclick=safely(()=>png($('layer').value,`CrackLab-${$('layer').value}.png`));
  $('unity').onclick=safely(()=>png('mask','CrackLab-open-crack.png'));
  $('restore').onchange=safely(async()=>{const file=$('restore').files[0];if(!file)return;if(file.size>30*1024*1024)throw new Error('快照超过 30 MB。');sim=Solver.restore(JSON.parse(await file.text()));const restored=sim.snapshot();const ff=restored.options.farField;$('load-mode').value=ff?'uniaxial':'ring';$('stencil').value=restored.options.pathStencil==='wide'?'wide':'legacy';$('path-policy').value=restored.options.pathPolicy==='legacy'?'legacy':'energy';if(ff){const [x,y,shear]=ff;const az=.5*Math.atan2(2*shear,x-y)*180/Math.PI;$('tension-angle').value=(az+180)%180;$('tension').value=Math.min(30,Math.max(0,(x+y)/2+Math.hypot((x-y)/2,shear)));}$('seed').value=restored.options.seed;$('pressure').value=restored.pressure;$('mode').value=restored.options.nonlocal===false?'local':'nonlocal';$('sources').checked=restored.options.maxSeeds>0;$('fatigue').checked=!!restored.options.longTerm?.fatigue;$('creep').checked=!!restored.options.longTerm?.creep;$('degradation').checked=!!restored.options.longTerm?.degradation;frames=[];record();});
  safely(resetInputs)();
})();
