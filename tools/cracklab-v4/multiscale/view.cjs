'use strict';
const {arc,number}=require('../tunnel42/grid.cjs');

// Camera adapter. Input is a committed, read-only physics snapshot. No solver calls.
function makeView({cacheSize=32,horizonSeconds=2,enterPixels=5,leavePixels=3}={}){
 number(cacheSize,1,1024,'cacheSize');number(horizonSeconds,0,60,'horizonSeconds');
 if(!Number.isInteger(cacheSize)||!(leavePixels>0&&enterPixels>leavePixels))throw Error('invalid view tuning');
 const cache=new Map();let visible=new Set(),generation=0;
 function get(snapshot,camera){
  if(!Number.isFinite(snapshot?.time)||!Array.isArray(snapshot.cracks))throw Error('committed field required');
  if(!camera){visible.clear();cache.clear();generation++;return [];}
  const {z,theta,speed=0,radius=3.3,range=8,halfAngleRad=.9,pixelsPerRadian=500}=camera;
  [z,theta,speed,radius,range,halfAngleRad,pixelsPerRadian].forEach(v=>{if(!Number.isFinite(v))throw Error('invalid camera');});
  if(radius<=0||range<=0||halfAngleRad<=0||halfAngleRad>Math.PI||pixelsPerRadian<=0)throw Error('invalid camera');
  const output=[],next=new Set();
  for(const crack of snapshot.cracks){
   let score=0,now=false,nextSoon=false;
   for(const edge of crack.segments){
    for(const [ez,et] of [edge.from,edge.to]){
     const angle=Math.abs(arc(et,theta));const dz=Math.abs(ez-z),future=Math.abs(ez-z-speed*horizonSeconds);
     if(angle>halfAngleRad)continue;
     if(dz<=range){now=true;score=Math.max(score,pixelsPerRadian*edge.lengthM/Math.hypot(radius,dz));}
     if(future<=range)nextSoon=true;
    }
   }
   if(!now&&!nextSoon)continue;
   const detail=now&&score>=(visible.has(crack.id)?leavePixels:enterPixels);
   if(detail)next.add(crack.id);
   output.push({id:crack.id,time:snapshot.time,revision:crack.revision,level:detail?'L2-display':now?'L1-visible':'L1-prefetch',lengthM:crack.lengthM,bornS:crack.bornS});
  }
  // Leavers release their high-res display geometry; physics and history remain untouched.
  for(const key of cache.keys())if(!next.has(key))cache.delete(key);
  visible=next;generation++;
  return output;
 }
 async function prepare(snapshot,requests){
  const ticket=generation,records=new Map(snapshot.cracks.map(c=>[c.id,c]));
  const output=[];
  for(const job of requests){
   if(generation!==ticket)break;
   const c=records.get(job.id);
   if(!c||job.time!==snapshot.time||job.revision!==c.revision||job.level!=='L2-display')continue;
   let hit=cache.get(job.id);
   if(!hit||hit.revision!==job.revision||hit.time!==snapshot.time){
    // Yield between records; no physics is solved here. L2 currently reuses exactly the L1 skeleton.
    await new Promise(resolve=>setImmediate(resolve));
    if(generation!==ticket)break;
    hit={id:c.id,time:snapshot.time,revision:c.revision,segments:structuredClone(c.segments)};
   }
   cache.delete(job.id);cache.set(job.id,hit);
   while(cache.size>cacheSize)cache.delete(cache.keys().next().value);
   output.push(structuredClone(hit));
  }
  return output;
 }
 return {get,prepare,cacheEntries:()=>cache.size};
}
module.exports={makeView};
