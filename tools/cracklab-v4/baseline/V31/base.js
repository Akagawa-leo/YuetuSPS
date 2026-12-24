const N=251,S=N*N;
function stressField(p){
 const f=[];
 for(let x=0;x<N;x++){
  let theta=p.patch*Math.PI/180+(x-125)*.001/3;
  let angle=p.angle*Math.PI/180;
  let c=[p.pressure,p.pressure*p.asym*Math.cos(2*angle),p.pressure*p.asym*Math.sin(2*angle)];
  let i=((theta/(2*Math.PI)*384)%384+384)%384,k=Math.floor(i),t=i-k;
  let lam=-2*3.3**2/(3.3**2-3**2)*p.pressure;
  let row=p.stressmode===1?[lam,.2*lam]:[0,1].map(j=>c.reduce((v,q,h)=>v+q*((1-t)*STRESS_BASIS[k][j][h]+t*STRESS_BASIS[(k+1)%384][j][h]),0));
  f.push(row)
 }
 return f
}
const xy=i=>[i%N,Math.floor(i/N)];
function material(seed,percent){
 let state=seed>>>0;
 function rnd(){state=(Math.imul(1664525,state)+1013904223)>>>0;return state/4294967296}
 const m=new Uint8Array(S),circles=[];let count=0;
 for(let t=0;t<25000&&count<S*percent/100;t++){
  const r=4+Math.floor(rnd()*10),x=r+2+Math.floor(rnd()*(N-4-2*r)),y=r+2+Math.floor(rnd()*(N-4-2*r));
  if(circles.some(o=>(x-o.x)**2+(y-o.y)**2<(r+o.r+1)**2))continue;
  circles.push({x,y,r});
  for(let j=y-r-1;j<=y+r+1;j++)for(let i=x-r-1;i<=x+r+1;i++){
   let d=(x-i)**2+(y-j)**2,k=j*N+i;
   if(d<=r*r){m[k]=2;count++}else if(d<=(r+1)**2&&!m[k])m[k]=1;
  }
 }
 return {m,circles,count};
}
