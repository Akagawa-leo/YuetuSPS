// Node exercise of the exact UI algorithm with a stub DOM; no third-party dependency.
const fs=require('fs'),assert=require('assert'),path=require('path');
const base=__dirname;
const html=fs.readFileSync(path.join(base,'CrackLab_V2.html'),'utf8'),elements={view:{width:1004,height:1004,getContext:()=>new Proxy({}, {get:()=>()=>{}})}};
for(const m of html.matchAll(/id="(\w+)"[^>]* value="([\d.]+)"/g))elements[m[1]]={value:m[2],defaultValue:m[2],checkValidity:()=>true};
elements.ring=elements.view;elements.stressmode={value:'2',checkValidity:()=>true};
const document={getElementById:k=>elements[k]??={selectedIndex:0}};
eval(fs.readFileSync(path.join(base,'stress_basis.js'),'utf8')+'\n'+html.split('<script>')[1].split('</script>')[0]+`
assert(result);console.log('default stress',field[125],$('stats').innerHTML);
let u=125*N+125;let m=new Uint8Array(S);let rV=utilization(m,u,u+N,0,1),rH=utilization(m,u,u+1,1,0);
console.log('direction ratios',rV,rH);assert(rV!==rH);
$('auto').onclick();console.log('auto result',result?.lengthMm,$('info').textContent);
if(!result){$('patch').value='0';run();$('auto').onclick();console.log('alternate auto',result?.lengthMm,$('info').textContent)}
assert(result);assert(result.pathMm.every(([x,y])=>mat[y*N+x]!==2));
$('asym').value='0';run();$('auto').onclick();assert(!result);assert($('png').disabled);
$('stressmode').value='1';run();$('auto').onclick();assert(!result);
$('stressmode').value='0';run();assert(result);
let old=result.costJPerM;run();assert.strictEqual(result.costJPerM,old);
console.log('PASS')
`);
