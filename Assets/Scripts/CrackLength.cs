using System;
using System.Collections.Generic;
using UnityEngine;
using static PatrolDetection;

// The detector selects one region. Temporal anchors must also belong to the current registered foreground.
[Serializable]
public sealed class CrackLength
{
    [Serializable] public struct Segment
    {
        public Vector2 a,b;
        public Vector3 from,to;
    }
    public string version="C07-5",status="unavailable",reason;
    public float millimetres=-1,rawMM=-1;
    public bool anchored;
    [Serializable] public class Evidence
    {
        public int x,y,w,h,width,height;
        public string mask,spine;
        public PatrolDetection.Pose pose;
    }
    public Evidence evidence;

    static Evidence Capture(Sample s,int channel,Box box,bool[] thin,bool[] support,int stride,int x0,int y0)
    {
        var packed=new byte[(box.w*box.h+7)/8];
        var kept=new byte[packed.Length];
        for(int i=0;i<box.w*box.h;i++)
        {
            int at=(box.y-y0+1+i/box.w)*stride+box.x-x0+1+i%box.w;
            if(thin[at]) packed[i>>3]|=(byte)(128>>(i&7));
            if(support[at]) kept[i>>3]|=(byte)(128>>(i&7));
        }
        return new Evidence{x=box.x,y=box.y,w=box.w,h=box.h,width=s.width,height=s.height,
            mask=Convert.ToBase64String(kept),spine=Convert.ToBase64String(packed),pose=s.poses[channel]};
    }

    // Require strict containment. Even a single lost foreground pixel cancels
    // the constraint, e.g. if a pipe, crop or a real retreat hides the tip.
    static bool[] Anchors(Evidence old,Sample s,int channel,Box box,bool[] support,int stride,int x0,int y0)
    {
        var p=s.poses[channel];
        if(old?.pose==null || old.width!=s.width || old.height!=s.height ||
            !old.pose.position.Equals(p.position) || !old.pose.rotation.Equals(p.rotation) ||
            !old.pose.projection.Equals(p.projection) || old.pose.camera!=p.camera ||
            old.w<=0 || old.h<=0 || old.w>box.w || old.h>box.h ||
            old.x<box.x || old.y<box.y || old.x>box.x+box.w-old.w || old.y>box.y+box.h-old.h ||
            string.IsNullOrEmpty(old.mask) || string.IsNullOrEmpty(old.spine)) return null;
        byte[] foreground,spine;
        try { foreground=Convert.FromBase64String(old.mask);spine=Convert.FromBase64String(old.spine); }
        catch(FormatException){return null;}
        if(foreground.Length!=(old.w*old.h+7)/8 || spine.Length!=foreground.Length) return null;
        var pins=new bool[support.Length];
        int count=0;
        for(int i=0;i<old.w*old.h;i++)
        {
            int bit=128>>(i&7);
            int at=(old.y-y0+1+i/old.w)*stride+old.x-x0+1+i%old.w;
            bool inside=(foreground[i>>3]&bit)!=0;
            if(inside && !support[at]) return null;
            if((spine[i>>3]&bit)==0) continue;
            if(!inside) return null;
            pins[at]=true;
            count++;
        }
        return count>=18?pins:null;
    }
    public static CrackLength Track(PatrolArchive.Observation row,PatrolArchive.Observation previous,
        Sample sample,Box box,byte[] rgb)
    {
        var raw=Estimate(sample,row.channel,box,rgb);
        raw.rawMM=raw.millimetres;
        var prior=previous?.length;
        if(raw.evidence==null || prior?.evidence==null || raw.millimetres<=0 || prior.millimetres<=0 ||
            row.decision!="matched" || !row.confirmed || !previous.confirmed || string.IsNullOrEmpty(row.archive) ||
            previous.archive!=row.archive || previous.experiment!=row.experiment || previous.day+1!=row.day ||
            previous.channel!=row.channel || previous.wall!=row.wall || prior.version!=raw.version ||
            raw.visiblePixels>prior.visiblePixels*1.05f || prior.status!=raw.status || prior.components!=raw.components || prior.clipped!=raw.clipped ||
            prior.occludedEnd!=raw.occludedEnd || prior.unprojected!=0 || raw.unprojected!=0) return raw;
        var result=Estimate(sample,row.channel,box,rgb,prior.evidence);
        if(!result.anchored || result.status!=raw.status || result.unprojected!=0 || result.millimetres<=0) return raw;
        result.rawMM=raw.millimetres;
        result.reason+=" · 连续配准骨架";
        return result;
    }
    public int threshold,components,skeletonPixels,unprojected;
    public bool clipped,registeredMask;
    public int visiblePixels;
    public bool occludedEnd;
    static bool Unpack(Box roi,bool[] mask,int stride,int x0,int y0)
    {
        int count=roi.w*roi.h;
        int size=(count+7)/8;
        if(roi.visibleBits.Length!=4*((size+2)/3)) return false;
        byte[] bits;
        try {bits=Convert.FromBase64String(roi.visibleBits);}
        catch(FormatException){return false;}
        if(bits.Length!=size) return false;
        int set=0;
        for(int i=0;i<count;i++)
        {
            if((bits[i>>3] & (128>>(i&7)))==0) continue;
            set++;
            mask[(roi.y-y0+1+i/roi.w)*stride+roi.x-x0+1+i%roi.w]=true;
        }
        return set>0 && set==roi.changePx;
    }
    public List<Segment> segments=new List<Segment>();

    public string Summary => millimetres>0
        ? $"可见裂缝约 {millimetres:F0} mm"+(status=="partial"?" · 仅可辨段":"")
        : "不可测 · "+reason;
    public static CrackLength Missing(string why)=>new CrackLength{reason=why};

    public static CrackLength Estimate(Sample s,int channel,Box roi,byte[] rgb,Evidence previous=null)
    {
        if(roi==null || roi.label!="crack") return Missing("无裂缝区域");
        if(s?.poses==null || channel<0 || channel>=s.poses.Length || s.poses[channel]==null)
            return Missing("缺少采集位姿");
        var p=s.poses[channel];
        if(!(p.projection.m00>0 && p.projection.m11>0 && Mathf.Abs(p.projection.m32+1)<.001f &&
            Mathf.Abs(Quaternion.Dot(p.rotation,p.rotation)-1)<.001f && float.IsFinite(p.position.sqrMagnitude)))
            return Missing("缺少有效透视标定");
        if(s.width<=0 || s.height<=0 || rgb==null || rgb.LongLength!=3L*s.width*s.height)
            return Missing("原图缺失或尺寸不符");
        if(Math.Max(roi.w,roi.h)<24 || Math.Min(roi.w,roi.h)<3) return Missing("像素不足");
        bool registered=channel!=0 && roi.method=="wall-change" && !string.IsNullOrEmpty(roi.visibleBits);
        if(registered && (roi.x<0 || roi.y<0 || roi.w>s.width || roi.h>s.height ||
            roi.x>s.width-roi.w || roi.y>s.height-roi.h)) return Missing("配准像素越界");
        int x0=Math.Max(0,roi.x-5),y0=Math.Max(0,roi.y-5);
        int w=Math.Min(s.width,roi.x+roi.w+5)-x0,h=Math.Min(s.height,roi.y+roi.h+5)-y0;
        if(w<3 || h<3) return Missing("检测框越界");
        int stride=w+2;
        var gray=new byte[(h+2)*stride];
        var hist=new int[256];
        // Unity RGB24 starts in the lower left. Box and skeleton coordinates start at the top left.
        for(int y=0;y<h;y++) for(int x=0;x<w;x++)
        {
            int i=3*((s.height-1-y-y0)*s.width+x+x0);
            byte v=(byte)((77*rgb[i]+150*rgb[i+1]+29*rgb[i+2])>>8);
            gray[(y+1)*stride+x+1]=v;
            hist[v]++;
        }
        int background=0,n=hist[0];
        while(background<255 && n<w*h*.60) n+=hist[++background];
        if(!registered && background<24) return Missing("墙面过暗");
        var output=new CrackLength{threshold=Mathf.RoundToInt(background*.61f)};
        var mask=new bool[gray.Length];
        if(registered)
        {
            if(!Unpack(roi,mask,stride,x0,y0)) return Missing("配准像素损坏");
            output.registeredMask=true;
            output.clipped=roi.cropEdge;
            // A single surviving piece can also end flush against a horizontal pipe.
            bool DarkBand(int v)
            {
                if(v<0 || v>=s.height) return false;
                int row=(v-y0+1)*stride,dark=0;
                for(int u=1;u<=w;u++) if(gray[row+u]<background*.42f) dark++;
                return dark>=w*.85f;
            }
            output.occludedEnd=(DarkBand(roi.y-1) && DarkBand(roi.y-2)) ||
                (DarkBand(roi.y+roi.h) && DarkBand(roi.y+roi.h+1));
            output.threshold=0;
            output.visiblePixels=roi.changePx;
        }
        else for(int y=1;y<=h;y++) for(int x=1;x<=w;x++)
            mask[y*stride+x]=gray[y*stride+x]<=output.threshold;
        int[] dirs={-stride,1-stride,1,1+stride,stride,stride-1,-1,-1-stride};
        var seen=new bool[mask.Length];
        for(int seed=stride;seed<mask.Length;seed++)
        {
            if(!mask[seed] || seen[seed]) continue;
            var part=new List<int>{seed};
            seen[seed]=true;
            int left=w,top=h,right=0,bottom=0;
            for(int j=0;j<part.Count;j++)
            {
                int at=part[j],x=at%stride,y=at/stride;
                left=Math.Min(left,x); right=Math.Max(right,x);
                top=Math.Min(top,y); bottom=Math.Max(bottom,y);
                foreach(var d in dirs)
                    if(mask[at+d] && !seen[at+d]){seen[at+d]=true;part.Add(at+d);}
            }
            int dx=right-left+1,dy=bottom-top+1;
            bool seam=(roi.h>roi.w*2 && dx>dy*3 && (left==1 || right==w)) ||
                (roi.w>roi.h*2 && dy>dx*3 && (top==1 || bottom==h));
            // Faint panel joints can cross the threshold at the edge of a box.
            // Keep weak edge pixels only when the same component has a dark core.
            int core=0;
            foreach(int at in part) if(gray[at]*5<=background*2) core++;
            if(registered ? part.Count<5 || Math.Max(dx,dy)<4 :
                part.Count<10 || Math.Max(dx,dy)<10 || seam || part.Count>w*h*.48 || core<3)
            {
                foreach(int at in part) mask[at]=false;
                continue;
            }
            output.components++;
            output.clipped|=left==1 || right==w || top==1 || bottom==h;
        }
        var support=registered ? (bool[])mask.Clone() : null;
        var pins=registered && previous!=null?Anchors(previous,s,channel,roi,support,stride,x0,y0):null;
        // Identical foreground: reproject the exact same skeleton, without a second thinning pass.
        bool unchanged=pins!=null && previous.x==roi.x && previous.y==roi.y && previous.w==roi.w &&
            previous.h==roi.h && previous.mask==roi.visibleBits;
        if(unchanged) Array.Copy(pins,mask,pins.Length);
        else Thin(mask,stride,dirs,pins);
        if(pins!=null && !unchanged)
        {
            // A one- or two-pixel spur can turn a recovered tip into a fork.
            // Reconsider it from the whole input on every subsequent frame.
            var added=new List<int>();
            Array.Clear(seen,0,seen.Length);
            for(int i=0;i<mask.Length;i++)
            {
                if(!mask[i] || pins[i] || seen[i]) continue;
                added.Clear();
                added.Add(i); seen[i]=true;
                bool touches=false;
                for(int j=0;j<added.Count;j++)
                foreach(int d in dirs)
                {
                    int at=added[j]+d;
                    if(pins[at]) {touches=true;continue;}
                    if(!mask[at] || seen[at]) continue;
                    seen[at]=true;
                    added.Add(at);
                }
                if(touches && added.Count<3)
                    foreach(int at in added) mask[at]=false;
            }
        }
        if(registered) output.evidence=Capture(s,channel,roi,mask,support,stride,x0,y0);
        output.anchored=pins!=null;
        var points=new Dictionary<int,Vector3>();
        var pixels=new Dictionary<int,Vector2>();
        for(int i=0;i<mask.Length;i++)
        {
            if(!mask[i]) continue;
            output.skeletonPixels++;
            var uv=new Vector2(x0+i%stride-.5f,y0+i/stride-.5f);
            if(!PatrolWall.Pixel(s,channel,uv.x,uv.y,out var hit) || hit.point.y<0 ||
               (roi.wall=="right" && hit.point.x<=0) || (roi.wall=="left" && hit.point.x>=0))
            { output.unprojected++;continue; }
            points.Add(i,hit.point); pixels.Add(i,uv);
        }
        if(points.Count<18 || points.Count<output.skeletonPixels*.65f)
        {
            output.reason=output.skeletonPixels<18?"可辨骨架不足 18 像素":"有效墙面交点不足";
            return output;
        }
        output.Trace(points,pixels,stride,dirs,support,mask,s,channel,roi.wall);
        if(output.segments.Count==0) return Missing("无法连成可测线段");
        double length=0;
        foreach(var e in output.segments) length+=Vector3.Distance(e.from,e.to);
        if(!(length>0)) return Missing("无有效投影");
        output.millimetres=(float)(length*1000);
        output.status=output.clipped || output.occludedEnd || output.components>1 || output.unprojected>0?"partial":"estimated";
        output.reason=output.clipped?"画面或配准边界截断":output.unprojected>0?"部分墙面投影无效":
            output.occludedEnd?"端点紧邻管线遮挡":output.components>1?"断段或遮挡，仅累加可见段":registered?"配准变化骨架墙面投影":"单帧骨架墙面投影估算";
        return output;
    }

    static void Thin(bool[] mask,int stride,int[] dirs,bool[] pins)
    {
        // Zhang-Suen thinning, two simultaneous deletion passes per iteration.
        var remove=new List<int>();
        bool changed;
        do
        {
            changed=false;
            for(int pass=0;pass<2;pass++)
            {
                remove.Clear();
                for(int i=stride;i<mask.Length-stride;i++)
                {
                    if(!mask[i] || (pins!=null && pins[i])) continue;
                    int neighbours=0,transitions=0;
                    for(int k=0;k<8;k++)
                    {
                        if(!mask[i+dirs[k]]) continue;
                        neighbours++;
                        if(!mask[i+dirs[(k+1)%8]]) transitions++;
                    }
                    if(neighbours<2 || neighbours>6 || transitions!=1) continue;
                    bool n=mask[i-stride],e=mask[i+1],s=mask[i+stride],w=mask[i-1];
                    if(pass==0 ? (e && s && (n || w)) : (n && w && (e || s))) continue;
                    remove.Add(i);
                }
                foreach(int i in remove) mask[i]=false;
                changed|=remove.Count>0;
            }
        }while(changed);
    }

    void Trace(Dictionary<int,Vector3> world,Dictionary<int,Vector2> uv,int stride,int[] dirs,bool[] support,
        bool[] skeleton,Sample sample,int channel,string wall)
    {
        var graph=new Dictionary<int,List<int>>();
        foreach(int i in world.Keys) graph[i]=new List<int>();
        foreach(int i in world.Keys)
        for(int d=0;d<4;d++)
        {
            int j=i+dirs[d];
            if(!world.ContainsKey(j)) continue;
            // A diagonal across an existing right-angle turn is not an extra branch.
            if(d%2!=0 && (world.ContainsKey(i+dirs[d-1]) || world.ContainsKey(i+dirs[d+1]))) continue;
            if(Vector3.Distance(world[i],world[j])>.10f){unprojected++;continue;}
            graph[i].Add(j);graph[j].Add(i);
        }
        // Thinning retracts rounded branch tips. Follow the terminal tangent only
        // inside the original registered component, after the quality checks.
        void RestoreTip(int end,int inner)
        {
            if(support==null || graph[end].Count!=1) return;
            var axis=uv[end]-uv[inner];
            if(axis.sqrMagnitude<4) return;
            axis.Normalize();
            int at=end;
            var origin=uv[end];
            var from=world[end];
            for(int step=0;step<3;step++)
            {
                int next=-1;
                float best=.7f;
                Vector2 target=origin;
                foreach(int d in dirs)
                {
                    int j=at+d;
                    if(!support[j] || skeleton[j]) continue;
                    var delta=new Vector2(j%stride-end%stride,j/stride-end/stride);
                    float along=Vector2.Dot(axis,delta);
                    if(along<=Vector2.Dot(axis,origin-uv[end]) || delta.sqrMagnitude>10) continue;
                    float alignment=along/delta.magnitude;
                    if(alignment<=best) continue;
                    bool clear=true;
                    foreach(int k in dirs)
                        if(j+k!=at && j+k!=end && skeleton[j+k]) {clear=false;break;}
                    if(!clear) continue;
                    best=alignment; next=j; target=uv[end]+delta;
                }
                if(next<0 || !PatrolWall.Pixel(sample,channel,target.x,target.y,out var hit) ||
                    hit.point.y<0 || (wall=="right" && hit.point.x<=0) || (wall=="left" && hit.point.x>=0) ||
                    Vector3.Distance(from,hit.point)>.10f) break;
                skeleton[next]=true;
                at=next; origin=target; from=hit.point;
            }
            if(at!=end) segments.Add(new Segment{a=uv[end],b=origin,from=world[end],to=from});
        }
        var visited=new HashSet<(int,int)>();
        bool Visit(int a,int b)=>visited.Add((Math.Min(a,b),Math.Max(a,b)));
        // Endpoints and forks first. The second pass also covers closed loops.
        for(int pass=0;pass<2;pass++)
        foreach(var pair in graph)
        {
            if(pass==0 && pair.Value.Count==2) continue;
            foreach(int next in pair.Value)
            {
                if(!Visit(pair.Key,next)) continue;
                var line=new List<int>{pair.Key,next};
                int prev=pair.Key,at=next;
                while(graph[at].Count==2)
                {
                    var links=graph[at];
                    int j=links[0]==prev?links[1]:links[0];
                    if(!Visit(at,j)) break;
                    line.Add(j);prev=at;at=j;
                }
                int tail=line.Count-1, span=Math.Min(4,tail);
                RestoreTip(line[0],line[span]);
                RestoreTip(line[tail],line[tail-span]);
                // Smooth pixel staircases within a branch; never bridge a break.
                int first=0;
                while(first<line.Count-1)
                {
                    int last=Math.Min(first+5,line.Count-1);
                    for(;last>first+1;last--)
                    {
                        Vector2 origin=uv[line[first]],delta=uv[line[last]]-origin;
                        bool straight=delta.sqrMagnitude>0;
                        for(int j=first+1;j<last && straight;j++)
                        {
                            var diff=uv[line[j]]-origin;
                            straight=(diff-delta*Mathf.Clamp01(Vector2.Dot(diff,delta)/delta.sqrMagnitude)).sqrMagnitude<=(registeredMask ? .3025f : 1f);
                        }
                        if(straight) break;
                    }
                    int a=line[first],b=line[last];
                    segments.Add(new Segment{a=uv[a],b=uv[b],from=world[a],to=world[b]});
                    first=last;
                }
            }
        }
    }
}
