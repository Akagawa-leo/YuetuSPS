using System;
using System.IO;
using UnityEngine;
using static WallPlacement;

public static class GrowthCheck
{
    static void Check(bool ok, string name)
    {
        if (!ok) throw new Exception("C02 FAIL "+name);
        Debug.Log("C02 PASS "+name);
    }
    static void Shot(Camera camera,string file)
    {
        var old = RenderTexture.active;
        var target = camera.targetTexture;
        var rt = RenderTexture.GetTemporary(960,540,24);
        var tex = new Texture2D(960,540,TextureFormat.RGB24,false);
        try
        {
            camera.targetTexture=rt; camera.Render(); RenderTexture.active=rt;
            tex.ReadPixels(new Rect(0,0,960,540),0,0); tex.Apply();
            File.WriteAllBytes(file+".png",tex.EncodeToPNG());
        }
        finally
        {
            camera.targetTexture=target; RenderTexture.active=old;
            RenderTexture.ReleaseTemporary(rt); UnityEngine.Object.Destroy(tex);
        }
    }
    public static void Run(ThreeDayReplay replay)
    {
        var dir = Path.GetFullPath(Path.Combine(Application.dataPath,"../LocalData/验证记录/C02"));
        Directory.CreateDirectory(dir);
        var p=replay.GetComponent<WallPlacement>();
        p.Select(false,1); p.DelayWater(true);
        Check(p.Coordinates(Surface.Right,"18","3.2"),"manual crack");
        p.Select(true,2);
        Check(p.Coordinates(Surface.Right,"19","3.2"),"day 2 wet patch");
        p.Select(false,3); p.DelayWater(false);
        Check(p.Coordinates(Surface.Crown,"18","1"),"day 3 crown crack");
        p.Coordinates(Surface.Right,"18","3.2",true);
        var a = p.transform.Find("M001"); var damp = p.transform.Find("M001-wet");
        var b = p.transform.Find("M002"); var c = p.transform.Find("M003");
        replay.Seek(0);
        Vector3 Base() => a.position-a.up*a.localScale.y*.5f;
        var start = Base();
        Check(!damp.gameObject.activeSelf && !b.gameObject.activeSelf && !c.gameObject.activeSelf,"no early events");
        Shot(replay.lens,Path.Combine(dir,"01-start"));
        replay.PlayAt(1,false); replay.Advance(6);
        Check(replay.Seconds==21600 && Mathf.Abs(a.localScale.y-ReplayGrowth.At(p.Items[0].growth,21600))<.0001f,"6h interpolation");
        replay.Seek(43199); replay.Advance(10);
        Check(!replay.Playing && replay.Seconds==43199 && !damp.gameObject.activeSelf,"paused before leak");
        replay.PlayAt(0,false); replay.Advance(1);
        Check(replay.Seconds==43200 && damp.gameObject.activeSelf,"12h trigger");
        replay.Seek(86399);
        Check(!b.gameObject.activeSelf,"before day 2");
        replay.PlayAt(0,false); replay.Advance(1);
        Check(b.gameObject.activeSelf && !c.gameObject.activeSelf,"day 2 exact onset");
        var size=b.localScale.x;
        Shot(replay.lens,Path.Combine(dir,"02-day2"));
        replay.Seek(172799);
        Check(!c.gameObject.activeSelf && b.localScale.x>size,"wet patch grew before day 3");
        replay.PlayAt(0,false); replay.Advance(1);
        Check(c.gameObject.activeSelf && Vector3.Distance(start,Base())<.00001f,"day 3 onset and fixed base");
        Shot(replay.lens,Path.Combine(dir,"03-day3"));
        replay.PlayAt(3,false); replay.Advance(3);
        Check(!replay.Playing && replay.Seconds==ReplayGrowth.End && c.localScale.y>p.Items[2].growth[0].fraction,"growth through last day");
        replay.Seek(0); replay.PlayAt(3,false); replay.Advance(2);
        Check(Math.Abs(b.localScale.x-size)<.00001f && !c.gameObject.activeSelf,"seek and fast play agreement");
        replay.Seek(0); replay.PlayAt(3,true); replay.Advance(1);
        Check(replay.Seconds==900,"slow near event");
        replay.Seek(43200);
        Check(p.Confirm(dir),"save evolution");
        var reader=p.gameObject.AddComponent<WallPlacement>();
        Check(reader.LoadLatest(dir) && reader.Locked && reader.Count==3,"reload locked configuration");
        reader.DisplayTime(0);
        var last = reader.transform.GetChild(reader.transform.childCount-3);
        Check(last.name=="M001-wet" && !last.gameObject.activeSelf,"reload rewind");
        reader.DisplayTime(43200);
        Check(last.gameObject.activeSelf,"reload onset");
        string path = p.Offline(dir);
        Check(File.Exists(path) && replay.Seconds==43200,"offline output does not move clock");
        Debug.Log("C02_OK "+path);
    }
}
