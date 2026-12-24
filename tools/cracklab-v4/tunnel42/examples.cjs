'use strict';
function example(length=20,clog=false){
 const center=length/2,theta=Math.PI;
 return {grid:{length,ringSpacing:.5,sectors:length===100?64:32,innerRadius:3,thickness:.3,grade:.008},
  environment:{seed:42,externalHeadM:4,sourcePerArea:3e-6,layerConductivity:2e-5},
  water:{initial:{kind:'dry'},drains:[{z:center,theta,headM:-4,conductance:.001,capacity:.003}]},
  stepSeconds:5,physicalSecondsPerVirtualSecond:1,
  events:clog?[{id:'outlet-blockage',type:'clog',unit:'fraction',start:300,end:1200,rise:0,fall:0,z:center,theta,axialScale:2,arcScale:1,amplitude:.99}]:[]};
}
module.exports={example};
