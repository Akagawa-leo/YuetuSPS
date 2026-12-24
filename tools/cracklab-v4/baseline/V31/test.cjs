const fs=require('fs'),assert=require('assert'),{Evolution}=require('./evolution.js');
process.chdir(__dirname);
eval(fs.readFileSync('stress_basis.js','utf8')+'\n'+fs.readFileSync('base.js','utf8')+`
const options={pressure:.1,asym:.6,angle:0,patch:0,stressmode:2,tau:4,seed:42,frac:34,gm:180,gi:120,branch:true,maxSeeds:3};
let m=material(42,34).m;
let ref;
for(let dt of [1,.5,.25,.125]){
let s=new Evolution(m,stressField,options);for(let i=0;i<60/dt;i++)s.step({},dt);
console.log(dt,s.length,s.roots,s.branches,s.joins,s.tip.map(t=>t.reason));
let path=s.edges.map(e=>[e.from,e.to]);if(ref)assert.deepStrictEqual(path,ref);ref=path;
if(dt===1){
 assert.equal(s.roots,3);let L=s.length;let old=[...s.damage];s.update({pressure:0});assert.equal(s.history.at(-1).pressure,0);assert.equal(s.history.length,61);
 s.step({},60);assert.equal(s.length,L);assert.deepStrictEqual(old,[...s.damage]);s.step({pressure:.1},60);console.log('reload',s.length);assert(s.length>=L);s.step({pressure:.15},60);assert(s.length>L);console.log("increased pressure",s.length);
for(let e of s.edges)for(let [x,y] of [e.from,e.to])assert.notEqual(m[x+y*251],2);
}
}
let z=new Evolution(m,stressField,{...options,asym:0});z.step({},3600);assert.strictEqual(z.length,0);
let b=new Evolution(new Uint8Array(251*251),()=>Array.from({length:251},()=>[12,12]),{...options,maxSeeds:1,tau:1});b.step({},1);console.log("biaxial fixture",b.branches);assert(b.branches>0);
console.log('PASS');
`)
