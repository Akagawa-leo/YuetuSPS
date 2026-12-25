// 250 mm patch: 1 mm fracture graph, 10 mm plane-stress continuum mesh.
// Fine edges give path topology. Broken edges degrade the local coarse elastic stiffness.
(function(root){
const N=251, S=N*N, M=25, Q=M+1, ND=2*Q*Q, NU=.2, E=30000; // MPa
const xy=u=>[u%N,Math.floor(u/N)];
const key=(u,v)=>Math.min(u,v)*S+Math.max(u,v);
const dirs=[[1,0],[0,1],[-1,0],[0,-1],[1,1],[-1,1],[-1,-1],[1,-1]];
const matD=[E/(1-NU*NU),E*NU/(1-NU*NU),E/(2*(1+NU))];
function stress(B,u,scale=1){
 let ex=0,ey=0,g=0;
 for(let j=0;j<6;j++){ex+=B[j]*u[j];ey+=B[j+6]*u[j];g+=B[j+12]*u[j]}
 return [scale*(matD[0]*ex+matD[1]*ey),scale*(matD[1]*ex+matD[0]*ey),scale*matD[2]*g];
}
class ElasticPatch{
 constructor(){
  this.tris=[];this.d=new Float64Array(M*M);this.free=new Uint8Array(ND).fill(1);this.u=new Float64Array(ND);
  for(let j=0;j<Q;j++)for(let i=0;i<Q;i++)if(!i||!j||i===M||j===M){let a=2*(j*Q+i);this.free[a]=this.free[a+1]=0}
  for(let y=0;y<M;y++)for(let x=0;x<M;x++){
   let a=y*Q+x,b=a+1,c=a+Q,d=c+1;
   for(let n of [[a,b,d],[a,d,c]]){
    let p=n.map(k=>[10*(k%Q),10*Math.floor(k/Q)]),B=new Float64Array(18);
    for(let i=0;i<3;i++){let j=(i+1)%3,k=(i+2)%3;let gx=(p[j][1]-p[k][1])/100,gy=(p[k][0]-p[j][0])/100;
     B[i*2]=gx;B[6+i*2+1]=gy;B[12+i*2]=gy;B[12+i*2+1]=gx}
    let k=new Float64Array(36);
    for(let i=0;i<6;i++)for(let j=0;j<6;j++){
     k[i*6+j]=50*(B[i]*(matD[0]*B[j]+matD[1]*B[6+j])+B[6+i]*(matD[1]*B[j]+matD[0]*B[6+j])+B[12+i]*matD[2]*B[12+j]);
    }
    this.tris.push({B,k,idx:n.flatMap(k=>[2*k,2*k+1]),cell:y*M+x});
   }
  }
 }
 cell(x,y){return Math.min(M-1,Math.max(0,Math.floor(y/10)))*M+Math.min(M-1,Math.max(0,Math.floor(x/10)))}
 crack(u,v,len){let a=xy(u),b=xy(v),i=this.cell((a[0]+b[0])/2,(a[1]+b[1])/2);this.d[i]=Math.min(.92,this.d[i]+.09*len)}
 apply(x,out){
  out.fill(0);
  for(let t of this.tris){let scale=1-this.d[t.cell];for(let i=0;i<6;i++){let v=0;for(let j=0;j<6;j++)v+=t.k[6*i+j]*x[t.idx[j]];out[t.idx[i]]+=scale*v}}
 }
 solve(sx,sy){
  // affine boundary displacements inferred from the V2 midpoint stresses.
  let ex=(sx-NU*sy)/E,ey=(sy-NU*sx)/E;
  const u=this.u,r=new Float64Array(ND),z=new Float64Array(ND),p=new Float64Array(ND),ap=new Float64Array(ND),diag=new Float64Array(ND);
  for(let j=0;j<Q;j++)for(let i=0;i<Q;i++){let k=2*(j*Q+i);u[k]=ex*(10*i-125);u[k+1]=ey*(10*j-125)}
  this.apply(u,ap);
  for(let t of this.tris)for(let i=0;i<6;i++)diag[t.idx[i]]+=(1-this.d[t.cell])*t.k[i*6+i];
  let rz=0,rr=0;for(let i=0;i<ND;i++)if(this.free[i]){r[i]=-ap[i];z[i]=p[i]=r[i]/diag[i];rz+=r[i]*z[i];rr+=r[i]*r[i]}
  let initial=Math.sqrt(rr),tol=Math.max(1e-7,initial*1e-8),iterations=0;
  while(Math.sqrt(rr)>tol && iterations<500){
   this.apply(p,ap);let pap=0;for(let i=0;i<ND;i++)if(this.free[i])pap+=p[i]*ap[i];
   if(!(pap>0))break;
   let a=rz/pap;rr=0;let next=0;
   for(let i=0;i<ND;i++)if(this.free[i]){u[i]+=a*p[i];r[i]-=a*ap[i];rr+=r[i]*r[i];z[i]=r[i]/diag[i];next+=r[i]*z[i]}
   let b=next/rz;for(let i=0;i<ND;i++)if(this.free[i])p[i]=z[i]+b*p[i];
   rz=next;iterations++;
  }
  if(Math.sqrt(rr)>tol)throw Error('局部有限元未收敛');
  this.residual=Math.sqrt(rr);this.iterations=iterations;this.cells=new Float64Array(M*M*3);
  for(let t of this.tris){let q=stress(t.B,t.idx.map(k=>u[k]),1-this.d[t.cell]);for(let i=0;i<3;i++)this.cells[t.cell*3+i]+=q[i]/2}
  this.base=[sx,sy];return this.cells
 }
 at(x,y){
  // bilinear reconstruction from cell centers; retain the resolved redistribution
  let a=Math.max(0,Math.min(M-1,x/10-.5)),b=Math.max(0,Math.min(M-1,y/10-.5)),i=Math.floor(a),j=Math.floor(b),u=a-i,v=b-j;
  let c=this.cells,read=(k,l,m)=>c[(Math.min(M-1,l)*M+Math.min(M-1,k))*3+m];
  return [0,1,2].map(m=>(1-v)*((1-u)*read(i,j,m)+u*read(i+1,j,m))+v*((1-u)*read(i,j+1,m)+u*read(i+1,j+1,m)))
 }
}
const steps=dirs.concat([[2,1],[2,-1],[-2,1],[-2,-1],[1,2],[1,-2],[-1,2],[-1,-2]]);
const cross=(a,b,c)=>(b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);
function clear(m,u,i,j){
 const [x,y]=xy(u),a=x+i,b=y+j;
 if(a<0||b<0||a>=N||b>=N||m[u]===2||m[b*N+a]===2)return false;
 if(!i||!j)return true;
 if(Math.abs(i*j)===1)return m[u+i]!==2&&m[u+j*N]!==2;
 let h=Math.abs(i)===2?Math.sign(i):N*Math.sign(j);
 return m[u+h]!==2&&m[b*N+a-h]!==2;
}
class Evolution{
 constructor(mat,getField,options){
  Object.assign(this,{mat,getField,options:{maxSeeds:3,...options},time:0,length:0,branches:0,roots:0,joins:0,edges:[],tip:[],events:[],history:[],damage:new Map,broken:new Set,owner:new Map,elastic:new ElasticPatch,sites:[],blocked:new Set});
  // One weak representative per 10 mm cell, chosen independently of current loading.
  let rank=new Float64Array(625).fill(Infinity);
  for(let y=1;y<250;y++)for(let x=1;x<250;x++){
   let u=y*N+x,k=this.elastic.cell(x,y);if(mat[u]===2)continue;
   let r=(1-mat[u])*100+(x%10-5)**2+(y%10-5)**2;
   if(r<rank[k]){rank[k]=r;this.sites[k]=u}
  }
  this.update({});
 }
 update(p={}){
  Object.assign(this.options,p);let o=this.options;
  let sig=JSON.stringify([o.pressure,o.asym,o.angle,o.stressmode,o.patch,o.tau,o.branch]);
  if(this.sig===sig)return;
  this.sig=sig;this.field=this.getField(o);this.rebalance();
  this.events.push({type:'load',timeSec:this.time,pressure:o.pressure,asym:o.asym,angle:o.angle,stressmode:o.stressmode,tau:o.tau,branch:o.branch});this.record();
 }
 rebalance(){
  this.elastic.solve(...this.field[125]);this.pending=null;
  this.maxStress=-Infinity;for(let k=0;k<625;k++)this.maxStress=Math.max(this.maxStress,this.elastic.cells[k*3]);
 }
 edge(u,i,j,t){
  if(!clear(this.mat,u,i,j))return null;
  let [x,y]=xy(u),v=u+i+N*j,id=key(u,v),hit=this.owner.get(v);
  if(this.broken.has(id)||hit&&(!t||hit===t.root))return null;
  let a=[x,y],b=xy(v);
  if(i&&j)for(let h of this.edges){
   if(Math.abs(h.from[0]-x)>4||Math.abs(h.from[1]-y)>4)continue;
   if(cross(a,b,h.from)*cross(a,b,h.to)<0&&cross(h.from,h.to,a)*cross(h.from,h.to,b)<0)return null
  }
  let z=this.elastic.at(x+i/2,y+j/2),f=this.field[Math.round(x+i/2)],c=this.field[125],l=Math.hypot(i,j);
  let normal=((z[0]+f[0]-c[0])*j*j+(z[1]+f[1]-c[1])*i*i-2*z[2]*i*j)/(l*l);
  let r=Math.max(0,normal)/(4-(this.mat[u]+this.mat[v])/2);
  let g=((this.mat[u]?this.options.gi:this.options.gm)+(this.mat[v]?this.options.gi:this.options.gm))/2;
  let rate=180/g*Math.max(0,r-1)**2/(this.options.tau*l);
  return {u,v,i,j,l,r,rate,id,t,hit}
 }
 candidates(){
  if(this.pending)return this.pending;
  let list=new Map,add=e=>{if(e&&e.rate>0&&!list.has(e.id))list.set(e.id,e)};
  for(let t of this.tip){
   let n=0,driven=0;
   for(let [i,j] of steps){
    if(i*t.i+j*t.j<0)continue;
    let e=this.edge(t.u,i,j,t);if(!e)continue;n++;if(e.rate>0)driven++;add(e)
   }
   let [x,y]=xy(t.u);
   t.reason=driven?'累积中':n?'拉应力未达阈值':(x===0||x===250||y===0||y===250)?'到达边界':'几何或已有裂缝阻挡';
  }
  if(this.roots<this.options.maxSeeds)for(let u of this.sites){
   if(u===undefined||this.blocked.has(u))continue;
   for(let [i,j] of dirs)add(this.edge(u,i,j,null))
  }
  this.pending=[...list.values()];return this.pending
 }
 add(e,root){
  let from=xy(e.u),to=xy(e.v);
  this.edges.push({from,to,timeSec:this.time,root,ratio:e.r});this.owner.set(e.u,root);if(!e.hit)this.owner.set(e.v,root);
  this.broken.add(e.id);this.damage.delete(e.id);this.length+=e.l;
  if(this.roots<this.options.maxSeeds)for(let u of this.sites)if(u!==undefined&&Math.hypot(u%N-to[0],Math.floor(u/N)-to[1])<30)this.blocked.add(u);
  this.elastic.crack(e.u,e.v,e.l);
  if(e.hit){this.joins++;this.events.push({type:'join',root,other:e.hit,timeSec:this.time});this.tip=this.tip.filter(t=>t.u!==e.v)}
  else this.tip.push({u:e.v,i:e.i,j:e.j,root});
 }
 fire(e,ready){
  if(!e.t){
   let root=++this.roots;
   this.tip.push({u:e.u,i:-e.i,j:-e.j,root});this.add(e,root);
   this.events.push({type:'initiation',root,timeSec:this.time,at:xy(e.u)})
  }else{
   this.tip=this.tip.filter(t=>t!==e.t);
   this.add(e,e.t.root);
   let q=ready.find(b=>b.t===e.t&&!b.hit&&b.v!==e.v&&(b.i*e.i+b.j*e.j)/(b.l*e.l)<=Math.SQRT1_2);
   if(this.options.branch&&q&&!e.hit&&this.branches<4){
    this.add(q,e.t.root);this.branches++;this.events.push({type:'branch',root:e.t.root,timeSec:this.time})
   }
  }
  this.rebalance()
 }
 step(p={},dt=1){
  if(!Number.isFinite(dt)||dt<=0)throw Error('无效时间步');
  this.update(p);let end=this.time+dt,count=this.edges.length;
  while(this.time<end){
   let a=this.candidates(),wait=Infinity;
   for(let e of a)wait=Math.min(wait,Math.max(0,1-(this.damage.get(e.id)||0))/e.rate);
   let span=Math.min(wait,end-this.time);
   for(let e of a)this.damage.set(e.id,Math.min(1,(this.damage.get(e.id)||0)+span*e.rate));
   let fire=wait<=end-this.time;
   this.time=fire?Math.min(end,this.time+span):end;
   if(!fire)break;
   let ready=a.filter(e=>this.damage.get(e.id)>=1-1e-9).sort((a,b)=>b.rate-a.rate||a.id-b.id);
   if(!ready.length)throw Error('事件时间精度不足，请核查参数');
   this.fire(ready[0],ready)
  }
  this.record();return this.edges.length-count
 }
 record(){
  let maxD=0,a=this.candidates();for(let d of this.damage.values())if(d<1)maxD=Math.max(maxD,d);
  let o=this.options;
  this.status=(this.roots?'已起裂 '+this.roots+' 处':'尚未起裂')+' · '+(a.length?'损伤累积中':o.pressure===0?'已卸载，损伤保持':'无满足阈值的候选边');
  let h={timeSec:this.time,lengthMm:this.length,edgeCount:this.edges.length,roots:this.roots,branches:this.branches,joins:this.joins,maxPendingDamage:maxD,maxHoopMPa:this.maxStress,pressure:o.pressure,asym:o.asym,angle:o.angle,stressmode:o.stressmode,tau:o.tau,branch:o.branch};
  if(this.history.at(-1)?.timeSec===this.time)this.history.pop();
  this.history.push(h)
 }
 snapshot(){return {version:'3.1',timeSec:this.time,options:{...this.options},edges:this.edges,history:this.history,events:this.events,lengthMm:this.length,branches:this.branches,roots:this.roots,joins:this.joins,damageEdges:[...this.damage.entries()],cellDamage:Array.from(this.elastic.d),cellStressMPa:Array.from(this.elastic.cells),tips:this.tip}}
}
root.ElasticPatch=ElasticPatch;root.Evolution=Evolution;
})(typeof module==='object'?module.exports:globalThis);
