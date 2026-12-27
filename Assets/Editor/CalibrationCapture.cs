using System;
using System.IO;
using UnityEngine;

// Editor-only paired renders. Visibility differences supply training masks, never inference.
public static class CalibrationCapture
{
    public static void Run(ThreeDayReplay replay)
    {
        var rig=replay.Rig;
        var dir=Path.GetFullPath(Path.Combine(Application.dataPath,"../LocalData/TTD"));
        Directory.CreateDirectory(dir);
        var rng=new System.Random(2601);
        float Range(float lo,float hi)=>lo+(hi-lo)*(float)rng.NextDouble();
        replay.Show(2,0);
        replay.Bridge.SetCrackLabEnabled(true);
        rig.Enter();
        var hair=replay.Bridge.CrackLabView.transform;
        var water=replay.water;
        var baseScale=water.transform.localScale;
        var tex=new Texture2D(256,256,TextureFormat.RGB24,false);
        var old=RenderTexture.active;
        byte[] Capture(Camera cam)
        {
            cam.Render();
            RenderTexture.active=cam.targetTexture;
            tex.ReadPixels(new Rect(352,142,256,256),0,0);
            tex.Apply();
            return tex.GetRawTextureData();
        }
        // Disjoint vehicle positions across splits. Exclude the final 22 m and 30 m fixtures.
        using(var stream=new BinaryWriter(File.Create(Path.Combine(dir,"pairs.bin"))))
        for(int i=0;i<900;i++)
        {
            int split=i<630?0:i<765?1:2;
            int kind=i%3;
            float z=split==0?Range(2,13):split==1?Range(34,39):Range(41,46);
            replay.Seek((i%2+1)*ReplayGrowth.Day+z/InspectionRig.Speed);
            var cam=rig.Feed(kind==0 && i%2==0?1:2);
            cam.fieldOfView=Range(60,68);
            replay.crack.enabled=false;
            hair.gameObject.SetActive(false);
            water.enabled=false;
            var background=Capture(cam);
            hair.position=new Vector3(hair.position.x,Range(3.15f,4.05f),z+Range(-.86f,.86f));
            hair.localScale=Vector3.one*Range(1.25f,1.95f);
            hair.rotation=Quaternion.Euler(0,90,0)*Quaternion.Euler(0,0,Range(-22,22));
            hair.gameObject.SetActive(kind==1);
            water.transform.position=new Vector3(water.transform.position.x,Range(2.95f,4.15f),z+Range(-.78f,.78f));
            water.transform.localScale=baseScale*Range(.75f,1.3f);
            water.enabled=kind==2;
            var image=Capture(cam);
            stream.Write((byte)split);
            stream.Write((byte)kind);
            stream.Write(image);
            for(int j=0;j<image.Length;j+=3)
            {
                int delta=background[j]-image[j];
                stream.Write((byte)(delta>=(kind==1?24:7)?kind:0));
            }
        }
        RenderTexture.active=old;
        UnityEngine.Object.Destroy(tex);
        rig.Leave();
        Debug.Log("CALIBRATION_CAPTURE_OK");
    }
}
