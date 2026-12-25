'use strict';
const {makeGrid,number}=require('./grid.cjs');
const {makeEnvironment}=require('./environment.cjs');
const {makeWater}=require('./water.cjs');
const {makeWall}=require('./wall.cjs');
const {makeField}=require('../multiscale/field.cjs');
function createTunnel(config={}, structureSolver){
 const cfg=structuredClone(config),g=makeGrid(cfg.grid),env=makeEnvironment(g,cfg.environment,cfg.events),water=makeWater(g,cfg.water);
 const step=number(cfg.stepSeconds??5,1e-5,86400,'stepSeconds');
 const timeScale=number(cfg.physicalSecondsPerVirtualSecond??1,1e-9,1e9,'physicalSecondsPerVirtualSecond');
 let time=0,structure=null,wall=null,field=null,retries=0;
 const history=new Map(), crossings=[];
 // A cell constant load is lumped to its four corners by equal shape-function integrals.
 // Dividing by the consistent nodal tributary area supplies the structure solver in Pa.
 function waterAtNodes(p){
  const node=new Float64Array(g.nodeCount);
  for(const c of g.cells)for(const r of [c.r,c.r+1])for(const j of [c.j,c.j+1])node[g.id(r,j)]+=.25*c.area*p[c.id];
  for(let i=0;i<node.length;i++)node[i]/=g.area[i];
  return node;
 }
 function equilibrate(e){
  if(!structureSolver)return null;
  const p=cfg.structure?.includeWater===false?new Float64Array(g.nodeCount):waterAtNodes(water.pressure());
  const result=structureSolver(g,e,p,cfg.structure);
  if(result?.converged===false||result?.diagnostics?.converged===false)throw Error('structure did not converge');
  return result;
 }
 function capture(){return {version:'4.2',time,physicalSeconds:time*timeScale,config:structuredClone(cfg),grid:g.spec,
  coordinates:{theta:'0 at crown, clockwise looking along increasing z',z:'m',elevation:'up, m',water:'outer surface cells, row major',structure:'shared ring nodes, row major'},
  environment:Object.fromEntries(Object.entries(env.at(time)).map(([k,v])=>[k,Array.from(v)])),
  eventCrossings:structuredClone(crossings),retries,water:water.snapshot(),structure:structuredClone(structure),wall:wall?.capture()??null,field:field?.snapshot()??null};}
 function record(){ const w=water.snapshot();history.set(time,w); }
 structure=equilibrate(env.at(0));
 if(cfg.wall)wall=makeWall(g,cfg.wall,structure);
 if(cfg.globalDamage){if(!structureSolver)throw Error('global damage requires a structure solver');field=makeField(g,cfg.globalDamage);}
 record();
 function advanceTo(target){
  number(target,time,1e12,'target');
  while(time<target){
   let end=Math.min(target,time+step);
   const boundary=env.boundaries.find(x=>x>time);
   if(boundary!==undefined)end=Math.min(end,boundary);
   if(end<=time)throw Error('no representable time increment');
   let tries=0;
   for(;;){
    const previous=water.checkpoint();
    const previousWall=wall?.capture(),previousField=field?.snapshot();
    let wallStarted=false,fieldStarted=false;
    try{
     water.advance((end-time)*timeScale,env.at(time+(end-time)/2));
     const nextStructure=equilibrate(env.at(end));
     if(field){fieldStarted=true;field.advance((end-time)*timeScale,structure);}
     if(wall){wallStarted=true;wall.advance((end-time)*timeScale,nextStructure);}
     structure=nextStructure;
     if(env.boundaries.includes(end))crossings.push({time:end,physicalSeconds:end*timeScale,
      events:env.events.filter(e=>[e.start,e.end,e.start+e.rise,e.end-e.fall].includes(end)).map(e=>e.id)});
     time=end;break;
    }catch(error){
     water.rollback(previous);
     if(wallStarted)wall.restore(previousWall);
     if(fieldStarted)field.restore(previousField);
     ++retries;
     if(++tries>=8||(end-time)*timeScale<1e-6)throw error;
     end=time+(end-time)/2;
    }
   }
  }
  record();return capture();
 }
 function sampleWater(z,theta,t=time){
  const id=g.cellAt(z,theta),w=history.get(t);if(id<0||!w)return null;
  const p=w.pressurePa[id],volume=w.volumeM3[id];
  return {id,time:t,volumeM3:volume,volumePerAreaM:volume/g.cells[id].area,pressurePa:p,pressureHeadM:p/w.rhoG,
   sourceM3s:w.lastRatesM3s.source[id],drainM3s:w.lastRatesM3s.drain[id],neighborNetM3s:w.lastRatesM3s.neighbor[id],boundaryNetM3s:w.lastRatesM3s.boundary[id]};
 }
 function restore(s){
   if(s?.version!=='4.2'||JSON.stringify(s.config)!==JSON.stringify(cfg))throw Error('incompatible tunnel snapshot');
   const tick=number(s.time,0,1e12,'snapshot time');
   const saved=water.snapshot();
   let computed,restoredWall=null,restoredField=null;
   try{
     water.restore(s.water);computed=equilibrate(env.at(tick));
     if(cfg.wall){
       if(Math.abs(s.wall?.state?.time-tick*timeScale)>1e-8||!Number.isFinite(s.wall?.state?.time))throw Error('wall time mismatch');
       restoredWall=makeWall(g,cfg.wall,computed);restoredWall.restore(s.wall);
     }
     if(cfg.globalDamage){
       if(!Number.isFinite(s.field?.time)||Math.abs(s.field.time-tick*timeScale)>1e-8)throw Error('global field time mismatch');
       restoredField=makeField(g,cfg.globalDamage);restoredField.restore(s.field);
     }
   }catch(e){water.restore(saved);throw e;}
   time=tick;structure=computed;wall=restoredWall;field=restoredField;retries=s.retries??0;crossings.length=0;crossings.push(...structuredClone(s.eventCrossings||[]));history.clear();record();
 }
 return {grid:g,advanceTo,sampleWater,capture,restore,waterAtNodes};
}
module.exports={createTunnel};
