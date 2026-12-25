using System;
using System.IO;
using UnityEngine;
using static InspectionRig;

public static class CartCheck
{
    static string Dir => Path.GetFullPath(Path.Combine(Application.dataPath,"../LocalData/验证记录/C03"));
    static void Assert(bool ok,string test)
    {
        if(!ok) throw new Exception("C03 FAIL "+test);
        Debug.Log("C03 PASS "+test);
    }
    static void Save(RenderTexture rt,string name)
    {
        var old=RenderTexture.active;
        var tex=new Texture2D(rt.width,rt.height,TextureFormat.RGB24,false);
        try
        {
            RenderTexture.active=rt;
            tex.ReadPixels(new Rect(0,0,rt.width,rt.height),0,0);
            tex.Apply();
            var bytes=tex.EncodeToPNG();
            Assert(bytes.Length>13000,name+" image");
            File.WriteAllBytes(Path.Combine(Dir,name+".png"),bytes);
        }
        finally { RenderTexture.active=old;UnityEngine.Object.Destroy(tex); }
    }
    static void Snap(Camera cam,string name)
    {
        var prior=cam.targetTexture;
        var rt=RenderTexture.GetTemporary(960,540,24);
        try {cam.targetTexture=rt; cam.Render(); Save(rt,name);}
        finally {cam.targetTexture=prior; RenderTexture.ReleaseTemporary(rt);}
    }
    public static void Run(ThreeDayReplay r)
    {
        Directory.CreateDirectory(Dir);
        var rig=r.Rig;
        for(int i=0;i<3;i++) Save(rig.Feed(i).targetTexture,"Live"+((View)i));
        r.Seek(25);
        Assert(!rig.Scheduled && rig.Metres==0,"day 1 no dispatch");
        rig.Enter();
        Assert(rig.Active && r.Day==2 && rig.Scheduled && rig.Metres==0,"day 2 departure");
        var rot=rig.Cart.rotation;
        r.ResumePatrol();r.Advance(16/1.5);
        Assert(Mathf.Abs(rig.Metres-16)<.001f,"simulation time to distance");
        r.Pause();double t=r.Seconds;r.Advance(10);
        Assert(r.Seconds==t,"pause");
        var targets=new RenderTexture[3];
        for(int i=0;i<3;i++)
        {
            var cam=rig.Feed(i);
            targets[i]=cam.targetTexture;
            Assert(cam.isActiveAndEnabled && targets[i].IsCreated() &&
                Vector3.Dot(cam.transform.forward,new[]{Vector3.forward,Vector3.left,Vector3.right}[i])>.999f,"mount "+i);
            cam.Render(); Save(targets[i],((View)i).ToString());
        }
        Assert(targets[0]!=targets[1] && targets[1]!=targets[2] && targets[0]!=targets[2],"independent feeds");
        foreach(View v in Enum.GetValues(typeof(View)))
        {
            rig.Switch(v);
            for(int i=0;i<3;i++)
                if(!rig.Feed(i).isActiveAndEnabled || rig.Feed(i).targetTexture!=targets[i]) throw new Exception("feed interrupted");
            if((int)v>=3) Snap(r.lens,v.ToString());
        }
        Assert(r.Seconds==t,"switch isolation");
        rig.Compare(2);
        Assert(r.Seconds==t && rig.Feed(2).targetTexture==targets[2],"comparison restore");
        Save(rig.Comparison(0),"Day2");Save(rig.Comparison(1),"Day3");
        rig.Switch(View.Follow);
        var offset=r.lens.transform.position-rig.Cart.position;
        rig.Scrub(32);
        Assert(rig.Metres==48 && rig.Returning,"endpoint");
        r.ResumePatrol();r.Advance(12);
        Assert(rig.Metres==30 && rig.Cart.rotation==rot && rig.Returning,"reverse without turning");
        Assert(Vector3.Distance(offset,r.lens.transform.position-rig.Cart.position)<.001f,"follow offset");
        r.Advance(22);
        Assert(!r.Playing && rig.Metres==0 && rig.Elapsed==64,"arrival and stop");
        r.Seek(2*86400+20);
        Assert(rig.Scheduled && !rig.Returning && rig.Metres==30,"day 3 at 30 m");
        rig.Switch(View.Overhead);rig.Leave();
        Assert(!r.lens.orthographic && !rig.Active && !r.Playing,"return to replay");
        Debug.Log("C03_OK");
    }
}
