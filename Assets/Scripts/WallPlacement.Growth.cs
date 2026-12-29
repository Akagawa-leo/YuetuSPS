using System;
using System.IO;
using System.Collections.Generic;
using UnityEngine;
using static ReplayGrowth;

public sealed partial class WallPlacement
{
    bool delayed, labels = true;
    MaterialPropertyBlock mask;
    public void DelayWater(bool enabled) { if (!Locked) delayed = enabled; }
    public void CoupleWater(bool enabled) => DelayWater(enabled);
    static void SetTracks(Item r, bool leak, int planDays = 0)
    {
        int t = (r.firstDay-1)*Day;
        int wall = Array.IndexOf(sides,r.wall);
        bool wet = r.type == types[1];
        bool coupled = !wet && leak;
        var solved = SiteEvolution.SolveDetailed(wall,r.metres,r.heightOrX,t,wet,1f,coupled,planDays);
        r.growth = solved.keys;
        r.morphology = wet ? null : solved.morphology;
        r.coupling = coupled ? solved.coupling : null;
        r.seepage = coupled ? (solved.seepageKeys ?? Array.Empty<Key>()) : Array.Empty<Key>();
    }
    void Apply(Item r, double t)
    {
        float f = At(r.growth,t);
        float sz = r.sizeScale > 0.05f ? r.sizeScale : 1f;
        if (r.graphic.activeSelf != (f>0)) r.graphic.SetActive(f>0);
        Vector3 crackCentre = r.position + .035f*r.normal + r.graphic.transform.up*((1-r.growth[0].fraction)*(.5f*sz));
        if (f>0)
        {
            if (r.type == types[1]) r.graphic.transform.localScale = new Vector3(.88f*sz,.75f*sz,1)*Mathf.Sqrt(f);
            else
            {
                // Keep the centre of the initial segment on the user's hit.
                if (r.crackMesh && r.morphology != null)
                    r.crackMesh.Render(t, crackCentre, .33f*sz, 1f*sz, f);
                else
                {
                    mask ??= new MaterialPropertyBlock();
                    Reveal(r.main,mask,crackCentre,.33f*sz,1f*sz,f);
                }
            }
        }
        if (!r.damp) return;
        float w = At(r.seepage,t);
        if (r.damp.gameObject.activeSelf != (w>0)) r.damp.gameObject.SetActive(w>0);
        if (w>0)
        {
            if (r.seepageMesh && r.coupling != null && r.coupling.enabled)
            {
                bool sideWall = Mathf.Abs(r.normal.y) <= .8f;
                r.seepageMesh.Render(t, crackCentre, .33f*sz, 1f*sz, w, new Vector3(.88f*sz, .75f*sz, 1f), r.normal, r.crackMesh, sideWall);
            }
            else
            {
                float scale = Mathf.Sqrt(w);
                r.damp.transform.localScale = new Vector3(.88f*sz,.75f*sz,1)*scale;
                r.damp.transform.position = r.position + r.normal * .029f;
            }
        }
    }
    public void DisplayTime(double t)
    {
        foreach (var r in config.items) Apply(r,t);
    }
    static string Describe(Item r,double t)
    {
        float f = At(r.growth,t), w = At(r.seepage,t);
        if (f==0) return "第 "+r.firstDay+" 天出现";
        string value = r.type==types[1]
            ? "湿区 "+f.ToString("P0",Inv)
            : (r.crackMesh && r.crackMesh.VisibleSegments > 0
                ? $"裂缝 {r.crackMesh.VisibleSegments}段/{r.crackMesh.VisibleBranchSegments}分叉 ({f.ToString("P0",Inv)})"
                : "裂缝 "+f.ToString("P0",Inv));
        if (w>0)
        {
            value += r.coupling != null && r.coupling.enabled
                ? $" · 联动渗水 {w.ToString("P0",Inv)} ({r.coupling.peakPressurePa/1000f:0.0} kPa)"
                : " · 湿区 "+w.ToString("P0",Inv);
        }
        else if (r.coupling != null && r.coupling.enabled && r.coupling.breakthroughSecond >= 0)
        {
            value += " · 渗水待突破";
        }
        return value;
    }
    public void Markers()
    {
        if (!labels || Event.current.type != EventType.Repaint) return;
        var camera = replay.lens;
        foreach (var r in config.items)
        {
            if (!r.graphic.activeSelf) continue;
            var b = r.main.bounds;
            if (r.damp && r.damp.gameObject.activeSelf) b.Encapsulate(r.damp.bounds);
            var centre = camera.WorldToViewportPoint(b.center);
            if (centre.z <= 0 || centre.x < 0 || centre.x > 1 || centre.y < 0 || centre.y > 1) continue;
            if (Physics.Linecast(camera.transform.position,b.center,out var obstruction) &&
                Vector3.Distance(obstruction.point,b.center) > .08f) continue;
            Vector2 lo = new Vector2(Screen.width,Screen.height), hi = Vector2.zero;
            for (int i=0;i<8;i++)
            {
                Vector3 p = b.center + Vector3.Scale(b.extents,new Vector3((i&1)==0?-1:1,(i&2)==0?-1:1,(i&4)==0?-1:1));
                Vector3 q = camera.WorldToScreenPoint(p);
                var xy = new Vector2(q.x,Screen.height-q.y);
                lo=Vector2.Min(lo,xy); hi=Vector2.Max(hi,xy);
            }
            var old = GUI.color;
            GUI.color = new Color(.25f,1,.85f);
            float x=lo.x-4,y=lo.y-4,w=hi.x-x+4,h=hi.y-y+4;
            GUI.DrawTexture(new Rect(x,y,w,1),Texture2D.whiteTexture);
            GUI.DrawTexture(new Rect(x,y+h,w,1),Texture2D.whiteTexture);
            GUI.DrawTexture(new Rect(x,y,1,h),Texture2D.whiteTexture);
            GUI.DrawTexture(new Rect(x+w,y,1,h),Texture2D.whiteTexture);
            GUI.Label(new Rect(x,y-21,140,21),r.id+" "+r.type);
            GUI.color=old;
        }
        DrawPreviewOverlay();
    }

    public void DrawPreviewOverlay()
    {
        if (!hasPreviewMarker || Event.current.type != EventType.Repaint || !replay || !replay.lens) return;
        var camera = replay.lens;
        var vp = camera.WorldToViewportPoint(previewWorldPos);
        if (vp.z <= 0 || vp.x < 0 || vp.x > 1 || vp.y < 0 || vp.y > 1) return;
        float sx = vp.x * Screen.width;
        float sy = (1f - vp.y) * Screen.height;
        float half = 28f;
        var old = GUI.color;
        GUI.color = new Color(0.32f, 0.86f, 1f, 0.95f);
        GUI.DrawTexture(new Rect(sx - half, sy - half, half * 2, 2), Texture2D.whiteTexture);
        GUI.DrawTexture(new Rect(sx - half, sy + half - 2, half * 2, 2), Texture2D.whiteTexture);
        GUI.DrawTexture(new Rect(sx - half, sy - half, 2, half * 2), Texture2D.whiteTexture);
        GUI.DrawTexture(new Rect(sx + half - 2, sy - half, 2, half * 2), Texture2D.whiteTexture);
        GUI.DrawTexture(new Rect(sx - 8, sy - 1, 16, 2), Texture2D.whiteTexture);
        GUI.DrawTexture(new Rect(sx - 1, sy - 8, 2, 16), Texture2D.whiteTexture);
        GUI.color = new Color(0.05f, 0.11f, 0.22f, 0.9f);
        GUI.DrawTexture(new Rect(sx - 110, sy - half - 26, 260, 22), Texture2D.whiteTexture);
        GUI.color = new Color(0.62f, 0.92f, 1f, 1f);
        GUI.Label(new Rect(sx - 104, sy - half - 26, 250, 22), previewMarkerLabel);
        GUI.color = old;
    }
    public bool NearOnset(double t)
    {
        foreach (var r in config.items)
            if (Near(r.growth,t) || Near(r.seepage,t)) return true;
        return false;
    }
    static bool Near(Key[] k,double t) => k != null && k.Length>0 && Math.Abs(t-k[0].second)<1800;
    [Serializable] class Row { public string id,type; public int second; public float crack,wet; }
    [Serializable] class Report
    {
        public string experiment, source="display fractions only";
        public List<Row> rows = new List<Row>();
    }
    public string Offline(string folder)
    {
        var result = new Report { experiment = config.experiment ?? "draft" };
        int last = replay ? replay.PlanEndTime : ThreeDayReplay.EndTime;
        var times = new SortedSet<int>{last};
        for(int t=0;t<=last;t+=3600) times.Add(t);
        foreach(var r in config.items)
        {
            foreach(var key in r.growth) if(key.second<=last) times.Add(key.second);
            if(r.seepage!=null) foreach(var key in r.seepage) if(key.second<=last) times.Add(key.second);
        }
        foreach(int t in times)
            foreach(var r in config.items)
                result.rows.Add(new Row { id=r.id,type=r.type,second=t,
                    crack=r.type==types[0]?At(r.growth,t):0, wet=At(r.type==types[1]?r.growth:r.seepage,t) });
        Directory.CreateDirectory(folder);
        var path=Path.Combine(folder,"C02-"+Guid.NewGuid().ToString("N")+".json");
        File.WriteAllText(path,JsonUtility.ToJson(result,true));
        return path;
    }
}
