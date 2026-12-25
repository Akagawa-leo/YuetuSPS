(function (root) {
  'use strict';
  const domain = 250;
  const materialColors = ['#d4d7d8', '#d9a94f', '#5f6770'];
  function dimensions(s) { return typeof s.grid === 'number' ? s.grid : s.grid?.n || s.grid?.cells || s.grid?.size || Math.sqrt(s.damage?.length || 0); }
  function opening(edge) { return edge.opening ?? edge.openingMm ?? 0; }
  function maximumPrincipal(stress, i) {
    const x = stress[3*i], y = stress[3*i+1], xy = stress[3*i+2];
    return (x+y)/2 + Math.hypot((x-y)/2, xy);
  }
  function draw(canvas, s, layer) {
    const ctx = canvas.getContext('2d');
    const size = canvas.width, factor = size/domain;
    ctx.clearRect(0,0,size,size);
    if (layer === 'opening') {
      // Readable diagnostic display: relative colour and width are deliberately exaggerated.
      // Quantitative opening remains opening(e) in mm; mask/Unity PNG below retain physical area coverage.
      ctx.fillStyle='#e9ebeb'; ctx.fillRect(0,0,size,size);
      const active=(s.edges || []).map(e=>opening(e)).filter(w=>w>0);
      const peak=Math.max(0,...active);
      ctx.lineCap='round';
      for (const e of s.edges || []) {
        const w=opening(e); if (!(w>0)) continue;
        const ratio=peak>0?w/peak:0, intensity=Math.min(1,Math.pow(ratio,.45));
        ctx.strokeStyle=`rgba(${Math.round(128-78*intensity)},${Math.round(34-24*intensity)},${Math.round(23-13*intensity)},${.48+.48*intensity})`;
        ctx.lineWidth=1.6+5.4*intensity;
        ctx.beginPath(); ctx.moveTo(e.from[0]*factor,e.from[1]*factor); ctx.lineTo(e.to[0]*factor,e.to[1]*factor); ctx.stroke();
      }
      return active.length ? `开口显示视觉放大：越深越粗表示开口越大，非物理线宽。当前最大 ${peak.toExponential(3)} mm。真实比例见「当前张开区域」。` : `当前没有正开口；历史断裂仍保留。`;
    }
    if (layer === 'mask') {
      // Preserve physical area with one-pixel strokes whose opacity is coverage = w / onePixel(mm).
      // A subpixel opening is intentionally faint here instead of being drawn at a false width.
      const pixelMm=domain/size;
      ctx.lineCap='round'; ctx.lineWidth=1.1;
      for (const e of s.edges || []) {
        const w=opening(e); if (!(w>0)) continue;
        ctx.globalAlpha=Math.min(1,w/pixelMm); ctx.strokeStyle='#26110c';
        ctx.beginPath(); ctx.moveTo(e.from[0]*factor,e.from[1]*factor); ctx.lineTo(e.to[0]*factor,e.to[1]*factor); ctx.stroke();
      }
      ctx.globalAlpha=1;
      return `当前张开区域按真实宽度比例作亚像素覆盖；开口小于一个像素时本来就会很淡。透明 PNG 保留这种覆盖，不把线宽夸大。`;
    }
    const n=dimensions(s), cells=n*n;
    ctx.fillStyle='#e9ebeb'; ctx.fillRect(0,0,size,size);
    if (layer==='material') {
      const m=root.CrackLabBase.material(s.options?.seed ?? s.seed ?? 42,s.options?.frac ?? s.options?.aggregatePercent ?? 34).m;
      const src=document.createElement('canvas');src.width=src.height=251;
      const c=src.getContext('2d');
      for(let j=0;j<251;++j) for(let i=0;i<251;++i) {c.fillStyle=materialColors[m[j*251+i]];c.fillRect(i,j,1,1);}
      ctx.imageSmoothingEnabled=false;ctx.drawImage(src,0,0,size,size);ctx.imageSmoothingEnabled=true;
      return '灰：砂浆；金：界面；深灰：骨料。';
    }
    if (layer==='damage' || layer==='stress' || layer==='direction') {
      const data=Array.from({length:cells},(_,i)=>layer==='damage' ? s.damage[i] : maximumPrincipal(s.stress,i));
      const extent=layer==='damage'?1:Math.max(.1,...data.map(Math.abs));
      const cell=size/n;
      for(let i=0;i<cells;++i) {
        const u=Math.min(1,Math.abs(data[i])/extent), x=i%n*cell, y=Math.floor(i/n)*cell;
        ctx.fillStyle=data[i]<0 ? `rgb(${244-155*u},${247-89*u},250)` : `rgb(250,${246-185*u},${241-192*u})`;
        ctx.fillRect(x,y,cell+.5,cell+.5);
        if(layer==='direction' && data[i]>1e-8) {
          const xx=s.stress[i*3], yy=s.stress[i*3+1], xy=s.stress[i*3+2];
          if(Math.hypot(xx-yy,2*xy)<1e-8) continue;
          const a=Math.atan2(2*xy,xx-yy)/2+Math.PI/2, dx=Math.cos(a)*cell*.29,dy=Math.sin(a)*cell*.29;
          ctx.strokeStyle='#263a51';ctx.beginPath();ctx.moveTo(x+cell/2-dx,y+cell/2-dy);ctx.lineTo(x+cell/2+dx,y+cell/2+dy);ctx.stroke();
        }
      }
      if(layer==='damage') return '历史损伤 D：白 0、深橙 1；不是开裂概率。';
      return `最大主应力法向的拉／压色阶为 ±${extent.toFixed(2)} MPa；红拉蓝压。${layer==='direction'?'线为潜在裂面切向；近简并不绘制。':''}`;
    }
    ctx.strokeStyle='#171514';ctx.lineWidth=1.25;ctx.lineCap='round';ctx.beginPath();
    for(const edge of s.edges || []) {ctx.moveTo(edge.from[0]*factor,edge.from[1]*factor);ctx.lineTo(edge.to[0]*factor,edge.to[1]*factor);}
    ctx.stroke();return '固定显示线宽仅用于标明历史路径，不代表开口。';
  }
  function curve(canvas, frames) {
    const c=canvas.getContext('2d');const w=canvas.width,h=canvas.height;
    c.clearRect(0,0,w,h);c.fillStyle='#e9ebeb';c.fillRect(0,0,w,h);if(!frames.length)return;
    const values=frames.map(s=>[s.time??s.timeSec??0,(s.edges||[]).reduce((sum,e)=>sum+Math.hypot(e.to[0]-e.from[0],e.to[1]-e.from[1]),0)]);
    const maxX=Math.max(1,...values.map(x=>x[0])), maxY=Math.max(1,...values.map(x=>x[1]));
    c.fillStyle='#263a51';c.font='13px sans-serif';c.fillText(`历史裂段总长 0–${maxY.toFixed(1)} mm；时间 0–${maxX.toFixed(1)} s`,8,16);
    c.strokeStyle='#652b20';c.lineWidth=2;c.beginPath();values.forEach(([x,y],i)=>{const args=[8+x/maxX*(w-16),h-8-y/maxY*(h-30)];if(i)c.lineTo(...args);else c.moveTo(...args);});c.stroke();
  }
  function csv(frames) {
    const rows=['time_s,pressure_MPa,edge_count,length_mm,roots,branches,joins,max_opening_mm,mean_damage,bulk_energy_Nmm,interface_energy_Nmm,solver_residual'];
    for(const s of frames) {
      const edges=s.edges||[];const length=edges.reduce((sum,e)=>sum+Math.hypot(e.to[0]-e.from[0],e.to[1]-e.from[1]),0);
      const mean=s.damage?.length?s.damage.reduce((a,b)=>a+b,0)/s.damage.length:0;
      const stats=s.stats||{};const energy=s.energies||s.energy||{};
      rows.push([s.time??s.timeSec,s.pressure??s.options?.pressure,edges.length,length,s.roots??stats.roots,s.branches??stats.branches,s.joins??stats.joins,Math.max(0,...edges.map(opening)),mean,energy.bulkDissipationNmm??energy.bulk??s.bulkEnergy,energy.cohesiveDissipationNmm??energy.interface??s.interfaceEnergy,s.convergence?.residual??s.diagnostics?.residual??s.solverResidual].map(x=>Number.isFinite(x)?x:'').join(','));
    }
    return rows.join('\n')+'\n';
  }
  root.CrackLabOutputs={draw,curve,csv};
  if(typeof module==='object'&&module.exports)module.exports=root.CrackLabOutputs;
})(globalThis);
