// Original workwear for the fixed, waist-up assessment camera. All dimensions
// are in millimetres in Xiaoyou's rest frame. Nothing is baked into the VRM.
function fitPatrolUniform(T, humanoid) {
    function mount(name) {
        const bone = humanoid.getNormalizedBoneNode(name);
        const group = new T.Group();
        group.name = 'Patrol-' + name;
        group.position.copy(bone.getWorldPosition(new T.Vector3())).negate();
        group.scale.setScalar(.001);
        bone.add(group);
        return group;
    }
    const head = mount('head'), body = mount('upperChest');
    const paint = (color, roughness = .78, metalness = 0) =>
        new T.MeshStandardMaterial({color, roughness, metalness, side:T.DoubleSide});
    const shell = paint(0xf5faff,.34), rim = paint(0x9cb0c1,.45), teal = paint(0x008487,.44);
    const navy = paint(0x173254), denim = paint(0x264b6e), dark = paint(0x0c1a2c);
    const orange = paint(0xff6411), trim = paint(0xc74811), lime = paint(0xf4ff50);
    const tape = paint(0xe0eff1,.42,.12), metal = paint(0x8a9cad,.4,.36);
    const led = new T.MeshBasicMaterial({color:0x75ffee});
    function mesh(parent, geometry, material, x=0, y=0, z=0) {
        const item = new T.Mesh(geometry, material);
        item.position.set(x,y,z);
        parent.add(item);
        return item;
    }
    function box(parent, mat, x,y,z, w,h,d) {
        return mesh(parent, new T.BoxGeometry(w,h,d), mat, x,y,z);
    }
    function disc(parent, mat, x,y,z, r,d) {
        const obj = mesh(parent, new T.CylinderGeometry(r,r,d,32), mat, x,y,z);
        obj.rotation.x = Math.PI/2;
        return obj;
    }
    function cord(parent, mat, radius, points) {
        const line = new T.CatmullRomCurve3(points.map(p=>new T.Vector3(...p)));
        mesh(parent, new T.TubeGeometry(line,24,radius,8), mat);
    }
    function oval(parent,mat,x,y,z,rx,ry,rz) {
        const obj = mesh(parent,new T.SphereGeometry(1,24,16),mat,x,y,z);
        obj.scale.set(rx,ry,rz);
        return obj;
    }

    // Sweep elliptical sections from bottom to top. Each row describes
    // height, half width, front and back depth, then optional horizontal offset.
    function skin(parent, mat, rows, segments=40) {
        const xyz=[], indices=[];
        for (const row of rows) {
            for (let i=0;i<=segments;i++) {
                const k=xyz.length/3;
                xyz.push(...row(i/segments));
                if (i && k>segments) {
                    const a=k-segments-2;
                    indices.push(a,a+1,k, a,k,k-1);
                }
            }
        }
        const geometry = new T.BufferGeometry();
        geometry.setAttribute('position',new T.Float32BufferAttribute(xyz,3));
        geometry.setIndex(indices);
        geometry.computeVertexNormals();
        return mesh(parent,geometry,mat);
    }
    function shellOf(parent, mat, sections) {
        return skin(parent,mat,sections.map(([y,rx,front,back,cx=0])=>t=>{
            const angle=(t-.5)*Math.PI*2;
            return [cx+rx*Math.sin(angle),y,(front+back+(front-back)*Math.cos(angle))/2];
        }),64);
    }

    // Moulded hard hat, rolled brim, elastic headlamp strap and centre ridge.
    shellOf(head,shell,[
        [1542,125,119,-161],[1560,124,118,-160],[1590,118,112,-155],
        [1606,112,106,-148],[1621,103,98,-139],[1634,93,87,-128],[1645,81,74,-117],
        [1654,67,58,-103],[1660,53,43,-90],[1665,32,18,-64],[1667,0,-22,-22]
    ]);
    shellOf(head,rim,[[1534,115,112,-156],[1536,134,166,-167],[1542,134,166,-167]]);
    shellOf(head,shell,[[1537,135,167,-169],[1543,135,167,-169],[1548,125,120,-161]]);
    shellOf(head,teal,[[1552,126,121,-162],[1572,124,119,-161]]);
    for (const side of [-1,1]) {
        cord(head,shell,5,[[side*35,1572,111],[side*31,1622,94],[side*25,1655,53],[side*21,1665,-20]]);
        const clasp = box(head,dark,side*97,1562,71,14,23,7);
        clasp.rotation.y=side*.78;
        box(head,tape,side*101,1563,73,6,12,4).rotation.y=side*.78;
    }
    box(head,dark,0,1567,121,60,32,14);
    box(head,navy,0,1567,129,50,27,5);
    disc(head,dark,0,1567,135,20,16);
    disc(head,metal,0,1567,145,16,5);
    disc(head,teal,0,1567,148,13,2);
    disc(head,led,0,1567,150,10,3);
    disc(head,new T.MeshBasicMaterial({color:0xffffff}),0,1567,152,7,2);

    // Helmet-mounted communications earpiece and flexible boom.
    cord(head,dark,5,[[111,1542,24],[112,1502,28],[108,1469,36]]);
    oval(head,dark,108,1463,37,13,26,12);
    oval(head,denim,110,1465,43,10,21,10);
    box(head,led,111,1467,53,3,12,2);
    cord(head,dark,2.5,[[107,1456,46],[101,1435,57],[83,1414,66],[47,1410,92]]);
    oval(head,dark,44,1410,93,12,5.8,6);

    // Zip-neck jacket and long sleeves beneath the vest.
    for (const s of [-1,1]) {
        const sleeve = [
            [980,46,113,-51,166],[1112,51,88,-81,148],[1150,56,90,-84,141],
            [1220,54,76,-87,131],[1278,51,67,-90,123],[1310,47,47,-85,119],
            [1336,33,22,-72,112],[1346,10,0,-54,103],[1347,0,-21,-21,103]
        ].map(([y,w,f,b,x])=>[y,w,f,b,s*x]);
        shellOf(body,navy,sleeve);
        shellOf(body,teal,[[1177,56,86,-88,s*138],[1203,56,84,-89,s*134],[1205,52,78,-84,s*133]]);
        shellOf(body,tape,[[1182,57,88,-90,s*137],[1199,57,86,-91,s*134]]);
    }
    // Garment panels share the same cross-sections so that the zipper, seams
    // and reflective edging follow the curve of the chest, including on a nod.
    const torso=[
        [990,151,145,-115],[1095,148,153,-112],[1140,147,157,-111],
        [1190,147,161,-106],[1220,148,157,-105],[1250,151,139,-104],
        [1280,153,109,-101],[1305,157,85,-97],[1325,151,62,-95],
        [1342,134,42,-91],[1356,103,32,-86],[1374,65,26,-75]
    ];
    const front = ([y,w,f,b],x,d) => [x,y,(f+b)/2+(f-b)/2*Math.pow(1-(x/w)**2,.32)+d];
    const panel = (mat, rows, from, to, lift=0) =>
        skin(body,mat,rows.map(r=>t=>front(r,from(r)*(1-t)+to(r)*t,lift)),16);
    const neckCut = (y,x)=>y-Math.max(0,y-1315)*.5*Math.max(0,1-Math.abs(x)/55);
    skin(body,navy,torso.map(r=>t=>{
        const [x,y,z] = front(r,(2*t-1)*r[1],0);
        return [x,neckCut(y,x),z];
    }));
    const vest=torso.slice(0,-1);
    for (const s of [-1,1]) {
        const inside=([y])=>s*(6+Math.max(0,y-1220)*.41);
        const outside=([y,w])=>s*Math.min(w-3, 135-Math.max(0,y-1280)*.36);
        const stripe=([y])=>s*(86-Math.max(0,y-1250)*.085);
        panel(orange,vest,inside,outside,3);
        panel(trim,vest,inside,r=>inside(r)+s*4,5);
        panel(trim,vest,r=>outside(r)-s*5,outside,5);
        panel(lime,vest,r=>stripe(r)-17,r=>stripe(r)+17,6);
        panel(tape,vest,r=>stripe(r)-12,r=>stripe(r)+12,8);
        const band=torso.slice(1,3);
        panel(lime,band,inside,outside,10);
        panel(tape,[[1102,148,154,-112],[1133,147,157,-111]],inside,outside,12);
        oval(body,navy,s*47,1361,4,24,15,28);
        const flap = [
            [[3,1293,104],[9,1298,103]],[[6,1316,91],[41,1318,82]],
            [[15,1336,70],[49,1343,62]],[[29,1366,42],[56,1371,22]]
        ];
        skin(body,denim,flap.map(([a,b])=>t=>[
            s*(a[0]*(1-t)+b[0]*t),a[1]*(1-t)+b[1]*t,a[2]*(1-t)+b[2]*t+6*Math.sin(t*Math.PI)
        ]),8);
        cord(body,dark,1.8,flap.map(([a])=>[s*a[0],a[1],a[2]+1]));
    }
    panel(dark,torso.slice(0,8),()=>-5,()=>5,4);
    panel(metal,torso.slice(0,8),()=>-1.5,()=>1.5,6);
    box(body,metal,0,1298,100,10,16,8).rotation.x=-.7;
    box(body,dark,0,1297,105,4,6,3).rotation.x=-.7;

    // Embroidered unit patch and a clip-on radio.
    const label = document.createElement('canvas');
    label.width=512; label.height=184;
    const ctx=label.getContext('2d');
    ctx.fillStyle='#102942'; ctx.fillRect(0,0,512,184);
    ctx.strokeStyle='#72eee4';ctx.lineWidth=9;ctx.strokeRect(8,8,496,168);
    ctx.fillStyle='#ffffff'; ctx.textAlign='center';ctx.textBaseline='middle';
    ctx.font='bold 112px "Microsoft YaHei",sans-serif';ctx.fillText('地铁巡检',256,97);
    const map=new T.CanvasTexture(label);
    map.colorSpace=T.SRGBColorSpace;
    const patch=mesh(body,new T.PlaneGeometry(62,23),new T.MeshBasicMaterial({map}),40,1236,163);
    patch.rotation.y=.16;
    box(body,trim,42,1189,166,58,43,5).rotation.y=.13;
    box(body,orange,42,1188,168,55,38,5).rotation.y=.13;
    box(body,trim,42,1202,171,60,17,6).rotation.y=.13;
    disc(body,metal,43,1200,175,3.5,2);
    const radio=new T.Group();
    radio.position.set(-44,1210,168);
    radio.rotation.y=-.13;
    body.add(radio);
    box(radio,dark,0,0,0,40,61,15);
    box(radio,denim,0,1,8,34,53,3);
    box(radio,dark,0,13,10,29,13,3);
    box(radio,led,-3,13,12,17,4,1);
    for(let i=0;i<4;i++) box(radio,dark,0,-4-i*5,10,26,2.5,3);
    box(radio,dark,-12,49,0,5,44,6);
    box(radio,dark,10,35,0,11,10,9);
}
