'use strict';
const {number}=require('./grid.cjs');

// Radial-only cylindrical lining model. Nodal w is outward-positive. In-plane mid-surface
// tangential/axial displacements are constrained by this approximation, not independent shell DOFs.
function solveStructure(g, e, waterPa, o={}) {
 const n=g.nodeCount,N=g.sectors,J=g.ringCount,R=g.innerRadius+g.thickness/2,t=g.thickness;
 const E=number(o.youngPa??30e9,1e6,1e12,'youngPa'),v=number(o.poisson??.2,0,.49,'poisson');
 const pre=number(o.precompressionM??0,0,1,'precompressionM');
 const C=E/(1-v*v),D=C*t**3/12,mem=C*t/R**2;
 const q=1/(R*g.dtheta)**2,z=1/g.dz**2,m=1/(4*R*g.dtheta*g.dz);
 const area=g.area, a=new Float64Array(n),b=new Float64Array(n),c=new Float64Array(n);
 const w=new Float64Array(n),p=new Float64Array(n),r=new Float64Array(n),s=new Float64Array(n),kp=new Float64Array(n),diag=new Float64Array(n);
 const f=new Float64Array(n),ground=new Float64Array(n),offset=new Float64Array(n),contact=new Uint8Array(n);
 const foundation=new Float64Array(n),jacBase=new Float64Array(n);
 const sums={x:0,y:0,z:0,normal:0};
 for(let i=0;i<n;i++) {
  const dw=waterPa[i],rock=e.rockPressurePa[i],k=e.supportPaPerM[i],gap=e.gapM[i],gy=e.groundVerticalM[i];
  if(![dw,rock,k,gap,gy].every(Number.isFinite)||dw<0||rock<0||k<0||gap<0)throw Error('invalid nodal structure input');
  const sin=Math.sin(g.theta[i]),cos=Math.cos(g.theta[i]);
  ground[i]=gy*cos;
  offset[i]=pre-ground[i]-gap;
  foundation[i]=k*area[i];
  // Effective rock pressure already includes the reference state: only the support increment is added.
  f[i]=-(rock+dw)*area[i]+foundation[i]*pre;
  sums.normal+=dw*area[i];sums.x-=dw*area[i]*sin;sums.y-=dw*area[i]*cos;
  w[i]=-(rock+dw)/mem;
 }
 function bend(x){
  for(let j=0;j<J;j++)for(let k=0;k<N;k++){
   const i=j*N+k,l=g.id(j,k-1),h=g.id(j,k+1),interior=j>0&&j<J-1;
   a[i]=q*(x[l]+x[h]-2*x[i]);
   b[i]=interior?z*(x[i-N]+x[i+N]-2*x[i]):0;
   c[i]=interior?m*(x[h+N]-x[l+N]-x[h-N]+x[l-N]):0;
  }
 }
 for(let j=0;j<J;j++)for(let k=0;k<N;k++){
  const i=j*N+k,l=g.id(j,k-1),h=g.id(j,k+1);
  jacBase[i]+=area[i]*mem+area[i]*D*4*q*q;
  jacBase[l]+=area[i]*D*q*q;jacBase[h]+=area[i]*D*q*q;
  if(j>0&&j<J-1){
   jacBase[i]+=area[i]*D*(4*z*z+8*v*q*z);
   jacBase[i-N]+=area[i]*D*z*z;jacBase[i+N]+=area[i]*D*z*z;
   const d=area[i]*D*2*(1-v)*m*m;
   jacBase[h+N]+=d;jacBase[l+N]+=d;jacBase[h-N]+=d;jacBase[l-N]+=d;
  }
 }
 function apply(x,y){
  bend(x);
  for(let i=0;i<n;i++)y[i]=(area[i]*mem+(contact[i]?foundation[i]:0))*x[i];
  for(let j=0;j<J;j++)for(let k=0;k<N;k++){
   const i=j*N+k,l=g.id(j,k-1),h=g.id(j,k+1),f=D*area[i];
   const aa=f*q*(a[i]+v*b[i]);y[i]-=2*aa;y[l]+=aa;y[h]+=aa;
   if(j>0&&j<J-1){
    const bb=f*z*(b[i]+v*a[i]);y[i]-=2*bb;y[i-N]+=bb;y[i+N]+=bb;
    const cc=f*2*(1-v)*m*c[i];y[h+N]+=cc;y[l+N]-=cc;y[h-N]-=cc;y[l-N]+=cc;
   }
  }
 }
 let converged=false,iterations=0,passes=0,relativeResidual=Infinity,absoluteResidual;
 for(passes=1;passes<=20;passes++){
  for(let i=0;i<n;i++){contact[i]=+(offset[i]+w[i]>0&&foundation[i]>0);diag[i]=jacBase[i]+contact[i]*foundation[i];}
  apply(w,kp);
  let rz=0,normR=0,normF=0;
  const forceScale2=f.reduce((total,value)=>total+value*value,0);
  for(let i=0;i<n;i++){
   const rhs=f[i]-(contact[i]?foundation[i]*offset[i]:0);
   r[i]=rhs-kp[i];p[i]=r[i]/diag[i];rz+=r[i]*p[i];normR+=r[i]*r[i];normF+=rhs*rhs;
  }
  const tol2=Math.max(1e-16,Math.min(normF,forceScale2)*1e-18),maxIterations=o.maxIterations??1800;
  for(let count=0;normR>tol2&&count<maxIterations;count++){
   apply(p,kp);let pKp=0;for(let i=0;i<n;i++)pKp+=p[i]*kp[i];
   if(!(pKp>0)||!Number.isFinite(pKp))break;
   const alpha=rz/pKp;let next=0;normR=0;
   for(let i=0;i<n;i++){w[i]+=alpha*p[i];r[i]-=alpha*kp[i];s[i]=r[i]/diag[i];next+=r[i]*s[i];normR+=r[i]*r[i];}
   const beta=next/rz;for(let i=0;i<n;i++)p[i]=s[i]+beta*p[i];
   rz=next;iterations++;
  }
  // Evaluate the actual unilateral residual rather than the residual of the previous active set.
  apply(w,kp);normR=0;normF=0;
  let unchanged=true;
  for(let i=0;i<n;i++){
   const active=+(offset[i]+w[i]>0&&foundation[i]>0);if(active!==contact[i])unchanged=false;
   const residual=kp[i]-contact[i]*foundation[i]*w[i]+foundation[i]*Math.max(0,offset[i]+w[i])-f[i];
   normR+=residual**2;normF+=f[i]**2;
  }
  absoluteResidual=Math.sqrt(normR);relativeResidual=absoluteResidual/Math.max(1,Math.sqrt(normF));
  if(unchanged&&(relativeResidual<=2e-8||absoluteResidual<=1e-7)){converged=true;break;}
  if(unchanged)break;
 }
 bend(w);
 const innerHoopPa=[],innerAxialPa=[],innerShearPa=[],outerHoopPa=[],outerAxialPa=[],outerShearPa=[],contactPressurePa=[];
 for(let i=0;i<n;i++){
  // Positive tensile stress. Kirchhoff bending strain = -offsetAlongNormal * Hessian(w).
  const hoop=w[i]/R,sh=E/(1+v)*t*.5*c[i];
  innerHoopPa.push(C*(hoop+t*.5*(a[i]+v*b[i]))); outerHoopPa.push(C*(hoop-t*.5*(a[i]+v*b[i])));
  innerAxialPa.push(C*(v*hoop+t*.5*(b[i]+v*a[i]))); outerAxialPa.push(C*(v*hoop-t*.5*(b[i]+v*a[i])));
  innerShearPa.push(sh);outerShearPa.push(-sh);
  contactPressurePa.push(e.supportPaPerM[i]*Math.max(0,offset[i]+w[i]));
 }
 return {model:'radial-constrained-ring-grid',converged,radialM:Array.from(w),innerHoopPa,innerAxialPa,innerShearPa,outerHoopPa,outerAxialPa,outerShearPa,contactPressurePa,
  waterForceN:sums,diagnostics:{activeSetPasses:Math.min(passes,20),iterations,relativeResidual,absoluteResidualN:absoluteResidual}};
}
module.exports={solveStructure};
