'use strict';
const TAU=2*Math.PI;
const wrap=t=>((t%TAU)+TAU)%TAU;
const arc=(a,b)=>wrap(a-b+Math.PI)-Math.PI;
function number(x,min,max,name){if(!Number.isFinite(x)||x<min||x>max)throw new RangeError(`${name} must be in [${min}, ${max}]`);return x;}
function makeGrid(o={}){
  const length=number(o.length??20,.1,1e5,'length'), spacing=number(o.ringSpacing??.5,.01,length,'ringSpacing');
  const sectors=number(o.sectors??32,8,512,'sectors'); if(!Number.isInteger(sectors))throw Error('sectors must be integer');
  const innerRadius=number(o.innerRadius??3,.1,100,'innerRadius'), thickness=number(o.thickness??.3,.01,10,'thickness');
  const grade=number(o.grade??0.008,-1,1,'grade'), invertDatum=number(o.axisElevation??0,-1e6,1e6,'axisElevation');
  const spans=Math.round(length/spacing); if(spans*sectors>300000)throw Error('grid too large');
  const ringCount=spans+1,dz=length/spans,outerRadius=innerRadius+thickness,dtheta=TAU/sectors,ds=outerRadius*dtheta;
  const count=spans*sectors,nodeCount=ringCount*sectors,cellArea=dz*ds;
  const id=(r,j)=>r*sectors+((j%sectors)+sectors)%sectors;
  const area=new Float64Array(nodeCount),theta=new Float64Array(nodeCount),z=new Float64Array(nodeCount),elevation=new Float64Array(nodeCount);
  const cells=Array.from({length:count},(_,i)=>{
    const r=Math.floor(i/sectors), j=i%sectors, zz=(r+.5)*dz, a=(j+.5)*dtheta;
    return {id:i,r,j,z:zz,theta:a,y:invertDatum+grade*zz+outerRadius*Math.cos(a),area:cellArea};
  });
  for(let r=0;r<ringCount;r++) for(let j=0;j<sectors;j++){
    const i=id(r,j); z[i]=r*dz; theta[i]=j*dtheta; elevation[i]=invertDatum+grade*z[i]+outerRadius*Math.cos(theta[i]);
    area[i]=cellArea*((r===0||r===spans)?.5:1);
  }
  const cellAt=(zz,a)=>{
    if(!Number.isFinite(zz)||zz<0||zz>length||!Number.isFinite(a)) return -1;
    return id(Math.min(spans-1,Math.floor(zz/dz)),Math.floor(wrap(a)/dtheta));
  };
  return {length,spans,ringCount,dz,sectors,innerRadius,thickness,outerRadius,dtheta,ds,cellArea,cells,nodeCount,area,theta,z,elevation,id,cellAt,
    spec:{length,ringSpacing:dz,sectors,innerRadius,thickness,grade,axisElevation:invertDatum}};
}
module.exports={makeGrid,wrap,arc,number};
