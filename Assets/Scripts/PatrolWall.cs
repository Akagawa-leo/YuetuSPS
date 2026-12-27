using UnityEngine;
using static PatrolDetection;

public static class PatrolWall
{
    static bool Cast(Sample s,int channel,Box box,float u,float v,out RaycastHit hit)
    {
        return Pixel(s,channel,box.x+box.w*u,box.y+box.h*v,out hit);
    }
    public static bool Pixel(Sample s,int channel,float px,float py,out RaycastHit hit)
    {
        var pose=s.poses[channel];
        float x=2*px/s.width-1+pose.projection.m02;
        float y=1-2*py/s.height+pose.projection.m12;
        var dir=pose.rotation*new Vector3(x/pose.projection.m00,y/pose.projection.m11,1).normalized;
        return Physics.Raycast(pose.position,dir,out hit,90,Physics.DefaultRaycastLayers,QueryTriggerInteraction.Ignore)
            && hit.collider.name.StartsWith("suizaobi_",System.StringComparison.Ordinal);
    }
    // Retain the raw prediction even when it cannot justify an automatic stop.
    public static bool Span(Sample sample,int channel,Box box,out Vector3 lower,out Vector3 upper)
    {
        lower=upper=default;
        if(box.wall=="crown" || !Cast(sample,channel,box,.5f,.98f,out var bottom)
            || !Cast(sample,channel,box,.5f,.02f,out var top)) return false;
        lower=bottom.point;
        upper=top.point;
        return upper.y>lower.y && Mathf.Sign(lower.x)==Mathf.Sign(box.point.x)
            && Mathf.Sign(upper.x)==Mathf.Sign(box.point.x);
    }
    // Compare vertical projections on the same wall, even if only part of the line
    // survived the second segmentation. Used for long-run crack observations only.
    public static bool SharedSpan(Vector3 lo,Vector3 hi,Vector3 bottom,Vector3 top)
    {
        float shorter=Mathf.Min(hi.y-lo.y,top.y-bottom.y);
        return shorter>.25f && Mathf.Min(hi.y,top.y)-Mathf.Max(lo.y,bottom.y)>=.70f*shorter;
    }
    public static bool RepeatedCrack(Sample prev,Sample now,int channel,Box b)
    {
        if(channel==0 || b.method!="v2-strict" || b.label!="crack" || b.gate!="weak" ||
           prev?.result==null || prev.day!=now.day || prev.frame+1!=now.frame ||
           prev.returning!=now.returning || Mathf.Abs(prev.metres-now.metres)<.1f ||
           !Span(now,channel,b,out var lo,out var hi)) return false;
        foreach(var a in prev.result.feeds[channel].boxes)
        {
            if(a.method==b.method && a.label==b.label && a.wall==b.wall &&
               (a.gate=="weak" || a.gate=="wall") && Mathf.Max(a.score,b.score)>=.5f &&
               Mathf.Abs(a.point.z-b.point.z)<.15f && Vector3.Distance(a.point,b.point)<.25f &&
               Span(prev,channel,a,out var bottom,out var top) && SharedSpan(lo,hi,bottom,top)) return true;
        }
        return false;
    }

    public static void Classify(Sample s,int channel,Box b)
    {
        b.gate="non-wall";
        if(RandomMonth.Active && b.method=="wall-change" && channel!=0)
        {
            // A pipe may hide the centre of a changed region. Project onto the wall
            // behind it only after the image comparison has found visible pixels.
            var p=s.poses[channel];
            float cx=b.x+b.w*.5f,cy=b.y+b.h*.5f;
            var ray=p.rotation*new Vector3((2*cx/s.width-1+p.projection.m02)/p.projection.m00,
                (1-2*cy/s.height+p.projection.m12)/p.projection.m11,1);
            float nearest=14;
            foreach(var hit in Physics.RaycastAll(p.position,ray,14,Physics.DefaultRaycastLayers,QueryTriggerInteraction.Ignore))
            {
                if(!hit.collider.name.StartsWith("suizaobi_",System.StringComparison.Ordinal) || hit.distance>=nearest) continue;
                b.point=hit.point;
                nearest=hit.distance;
                b.wall=b.point.x<0?"left":"right";
                b.gate=Mathf.Abs(cx-s.width*.5f)<=56?"wall":"weak";
            }
            return;
        }
        if(!Cast(s,channel,b,.5f,.5f,out var centre) || centre.point.y<0) return;
        b.point=centre.point;
        b.wall=b.point.y>9?"crown":b.point.x<0?"left":"right";
        var pose=s.poses[channel];
        float depth=Vector3.Dot(b.point-pose.position,pose.rotation*Vector3.forward);
        if(2*depth*b.w/(s.width*pose.projection.m00)>3f)
        { b.gate="wide-structure"; return; }
        if(b.x<=3 || b.y<=3 || b.x+b.w>=s.width-3 || b.y+b.h>=s.height-3)
        { b.gate="clipped"; return; }
        // A rail or pipe may cover much of a box even if the middle ray passes through a gap.
        int supported=0;
        for(int k=0;k<4;k++)
        {
            float u=k<2?.5f:(k==2?.15f:.85f),v=k>=2?.5f:(k==0?.15f:.85f);
            if(Cast(s,channel,b,u,v,out var edge) && Vector3.Distance(centre.point,edge.point)<1.5f) supported++;
        }
        if(supported<3) { b.gate="poor-support"; return; }
        // Oblique side views amplify parallax and aliasing of subpixel details.
        // Edge views may corroborate an existing stop but cannot start a new one.
        bool sideYolo=ThreeDayReplay.Long && channel!=0 && b.method=="yolo";
        bool peripheral=(sideYolo || b.method=="fine-line" || b.method=="stain") &&
            Mathf.Abs(b.x+b.w*.5f-s.width*.5f)>s.width/6f;
        // TTD masks have already passed class-specific thresholds and area checks.
        // A one- or two-row speck cannot independently justify a vehicle stop.
        if(b.method=="ttd-sim" && b.h<4){ b.gate="insufficient-pixels";return; }
        // Photo candidates may corroborate a stationary wall hit only.
        b.gate=b.method=="v2-strict" || (b.method!="ttd-sim" && b.score<.55f) || peripheral?"weak":"wall";
    }
}
