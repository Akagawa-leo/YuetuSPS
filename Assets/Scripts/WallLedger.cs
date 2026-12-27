using System;
using System.Collections.Generic;
using UnityEngine;
using static PatrolDetection;

// Only observations whose evidence was committed can suppress a later stop.
public sealed class WallLedger
{
    [Serializable] public class Hit
    {
        public int day,channel,frame;
        public string id;
        public Box box;
        public bool confirmed;
        [NonSerialized] public Vector3 centre;
        public Vector3 lower,upper;
    }
    readonly List<Hit> saved=new List<Hit>();
    public int Count => saved.Count;
    public int CountDay(int day) => saved.FindAll(h=>h.day==day).Count;
    public void Commit(List<Hit> items) => saved.AddRange(items);

    static float Overlap(Box a,Box b)
    {
        int w=Math.Max(0,Math.Min(a.x+a.w,b.x+b.w)-Math.Max(a.x,b.x));
        int h=Math.Max(0,Math.Min(a.y+a.h,b.y+b.h)-Math.Max(a.y,b.y));
        return (float)(w*h)/Math.Max(1,a.w*a.h+b.w*b.h-w*h);
    }
    static bool Same(Hit h,Sample s,int channel,Box b)
    {
        if(h.day!=s.day || PatrolArchive.Group(h.box.label)!=PatrolArchive.Group(b.label) || h.box.wall!=b.wall) return false;
        float dist=Vector3.Distance(h.centre,b.point);
        if(dist<=.20f) return true;
        if(RandomMonth.Active && b.method=="wall-change" && h.box.method==b.method &&
            Mathf.Abs(h.box.point.z-b.point.z)<.35f && Mathf.Abs(h.box.point.y-b.point.y)<.43f) return true;
        if(ThreeDayReplay.Long && h.box.label=="crack" && b.label=="crack" &&
           (h.box.method=="v2-strict" || b.method=="v2-strict") &&
           Mathf.Abs(h.box.point.z-b.point.z)<.18f && dist<.55f &&
           PatrolWall.Span(s,channel,b,out var lo,out var hi) &&
           PatrolWall.SharedSpan(h.lower,h.upper,lo,hi)) return true;
        return dist<=.30f && channel==h.channel && s.frame>=h.frame &&
            s.frame-h.frame<=3 && Overlap(h.box,b)>=.5f;
    }
    public int Collect(Sample s,List<Hit> batch,bool stationary)
    {
        int repeats=0;
        foreach(var feed in s.result.feeds)
        foreach(var b in feed.boxes)
        {
            if(b.gate!="wall" && !(stationary && b.gate=="weak")) continue;
            var active=batch.Find(h=>Same(h,s,feed.channel,b));
            if(active!=null)
            {
                if(stationary) active.confirmed=true;
                continue;
            }
            if(b.gate!="wall") continue;
            var previous=saved.Find(h=>Same(h,s,feed.channel,b));
            if(previous!=null)
            {
                var origin=previous.box.point;
                previous.centre=origin+Vector3.ClampMagnitude(Vector3.Lerp(previous.centre,b.point,.4f)-origin,.12f);
                repeats++;
                continue;
            }
            Vector3 lower=default,upper=default;
            if(ThreeDayReplay.Long && b.label=="crack")
                PatrolWall.Span(s,feed.channel,b,out lower,out upper);
            batch.Add(new Hit{lower=lower,upper=upper,day=s.day,frame=s.frame,channel=feed.channel,box=b,
                centre=b.point,id=Guid.NewGuid().ToString("N"),confirmed=stationary});
        }
        return repeats;
    }
}
