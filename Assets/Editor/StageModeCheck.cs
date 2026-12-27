using System;
using System.IO;
using System.Text;
using UnityEngine;

// Check real display transforms against exported, independently parsed offline samples.
public static class StageModeCheck
{
    [Serializable] class OfflineRow { public int second; public float crack,wet; }
    [Serializable] class OfflineFile { public OfflineRow[] rows; }

    public static void Run(ThreeDayReplay replay)
    {
        var p=replay.GetComponent<WallPlacement>();
        var detector=replay.Rig.Detector;
        var dir=Path.Combine(Application.dataPath,"../LocalData/验证记录/Modes");
        Directory.CreateDirectory(dir);
        string[] Files()=>Directory.Exists(detector.Root)
            ? Directory.GetFiles(detector.Root,"*",SearchOption.AllDirectories) : Array.Empty<string>();
        int before=Files().Length;
        replay.Seek(0);
        p.Select(false,1);
        p.DelayWater(true);
        if(!p.Coordinates(WallPlacement.Surface.Right,"18","3.2")) throw new Exception("placement failed");
        var crack=p.transform.Find("M001");
        var wet=p.transform.Find("M001-wet");
        var samples=JsonUtility.FromJson<OfflineFile>(File.ReadAllText(p.Offline(dir))).rows;
        if(samples.Length!=73 || replay.Seconds!=0) throw new Exception("offline clock or sample count");
        var output=new StringBuilder("rate,second,offline_crack,view_crack,offline_wet,view_wet,edges\n");
        var edgeCounts=new int[samples.Length];
        float worst=0;
        foreach(int rate in new[]{0,3})
        {
            replay.Seek(0);
            replay.PlayAt(rate,false);
            for(int i=0;i<samples.Length;i++)
            {
                var expected=samples[i];
                replay.Advance((expected.second-replay.Seconds)/(rate==0?1.0:43200.0));
                float c=crack.gameObject.activeSelf?crack.localScale.y:0;
                float w=wet.gameObject.activeSelf?Mathf.Pow(wet.localScale.x/.88f,2):0;
                worst=Mathf.Max(worst,Mathf.Abs(c-expected.crack),Mathf.Abs(w-expected.wet));
                int edges=replay.Bridge.CrackLabView.DisplayedEdges;
                if(rate==0) edgeCounts[i]=edges;
                if(Math.Abs(replay.Seconds-expected.second)>1e-5 || worst>1e-5f || edges!=edgeCounts[i] ||
                   replay.water.enabled!=(expected.second>=172800))
                    throw new Exception("state mismatch at "+expected.second+" max="+worst);
                output.AppendLine(FormattableString.Invariant($"{(rate==0?1:43200)},{expected.second},{expected.crack},{c},{expected.wet},{w},{edges}"));
            }
        }
        File.WriteAllText(Path.Combine(dir,"states.csv"),output.ToString());
        replay.Show(2,0);
        replay.Rig.Enter();
        detector.OpenHistory();
        detector.CloseHistory();
        replay.ResumePatrol();
        for(int i=0;i<64;i++) replay.Advance(1);
        if(detector.Running || detector.StopCount!=0 || Files().Length!=before ||
           replay.Playing || !replay.Rig.Vehicle.State.Finished) throw new Exception("isolation check failed");
        replay.Rig.Leave();
        Debug.Log("MODE_ISOLATION_OK samples="+samples.Length+" max="+worst);
    }
}
