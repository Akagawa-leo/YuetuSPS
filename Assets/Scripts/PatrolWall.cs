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
    public static void Classify(Sample s,int channel,Box b)
    {
        b.gate="non-wall";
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
        b.gate=b.score<.55f?"weak":"wall";
    }
}
