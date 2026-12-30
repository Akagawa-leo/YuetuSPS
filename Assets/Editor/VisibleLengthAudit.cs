using System;
using System.IO;
using System.Linq;
using UnityEngine;
using static PatrolDetection;

// Editor-only comparison. Scene geometry is never supplied to CrackLength.Estimate.
public static class VisibleLengthAudit
{
    static double Visible(RandomMonth.Site site,PatrolDetection.Pose pose, double seconds,byte[] delta,out double total)
    {
        int count=site.morphology.VisibleCount(seconds);
        total=0;
        double visible=0;
        Vector3 World(float x,float y)=>site.crackMesh.LocusWorldPosition(site.centre,site.width,site.size,x,y);
        for(int i=0;i<count;i++)
        {
            var seg=site.morphology.segments[i];
            Vector3 a=World(seg.ax,seg.ay), b=World(seg.bx,seg.by);
            float length=Vector3.Distance(a,b);
            int n=Math.Max(1,Mathf.CeilToInt(length/.002f));
            total+=length*1000;
            for(int k=0;k<n;k++)
            {
                var v=Quaternion.Inverse(pose.rotation)*(Vector3.Lerp(a,b,(k+.5f)/n)-pose.position);
                var m=pose.projection;
                int x=Mathf.FloorToInt(480*(1+m.m00*v.x/v.z-m.m02))-280;
                int y=Mathf.FloorToInt(270*(1-m.m11*v.y/v.z+m.m12))-50;
                if(v.z>0 && x>=0 && x<400 && y>=0 && y<440 && delta[y*400+x]>=4) visible+=length*1000/n;
            }
        }
        return visible;
    }
    public static void Run(ThreeDayReplay replay)
    {
        string[] args=Environment.GetCommandLineArgs();
        string root=args[Array.IndexOf(args,"-auditLength")+1];
        string evidence=args[Array.IndexOf(args,"-lengthEvidence")+1];
        using var csv=new StreamWriter(Path.Combine(replay.Rig.Detector.Root,"visible.csv"));
        csv.WriteLine("day,site,wall,archive,oldStatus,oldMM,newStatus,newMM,visibleRefMM,meshMM,parts,unprojected,occludedEnd,pixels,reason,rawMM,anchored");
        int count=0;
        Physics.SyncTransforms();
        // Earlier builds sampled onset AFTER shape parameters. Restore the archived
        // parameters even for identical seeds, then cross-check the growth trace.
        var scene=JsonUtility.FromJson<RandomMonth>(File.ReadAllText(Path.Combine(root,"scenario.json")));
        var placement=replay.GetComponent<WallPlacement>();
        foreach(var saved in scene.sites.Where(s=>s.category=="crack" && s.origin=="random"))
        {
            var live=replay.Month.sites.Single(s=>s.id==saved.id);
            bool left=saved.wall=="left";
            if(!placement.Resolve(left?WallPlacement.Surface.Left:WallPlacement.Surface.Right,saved.z,saved.height,out var hit))
                throw new InvalidDataException("Cannot locate "+saved.id);
            saved.centre=hit.point+hit.normal*.085f;
            live.surface.transform.rotation=Quaternion.LookRotation(-hit.normal,Vector3.up)*Quaternion.Euler(0,0,saved.angle);
            var solution=SiteEvolution.SolveDetailed(left?1:0,saved.z,saved.height,saved.onset+1,false,saved.rate,false,30);
            saved.track=solution.keys;
            saved.morphology=solution.morphology;
            saved.crackMesh=SiteCrackMesh.Attach(live.surface,saved.morphology,saved.mirror,saved.bend,saved.phase);
        }
        foreach(string line in File.ReadLines(Path.Combine(root,"growth.csv")).Skip(1))
        {
            var fields=line.Split(',');
            var saved=scene.sites.FirstOrDefault(s=>s.id==fields[1] && s.track!=null);
            if(saved==null) continue;
            var state=saved.State(int.Parse(fields[0])*3600);
            if(Math.Abs(state.reveal-float.Parse(fields[2],System.Globalization.CultureInfo.InvariantCulture))>1e-5f)
                throw new InvalidDataException("Inconsistent reference "+line);
        }
        var history=new System.Collections.Generic.Dictionary<(string,int),PatrolArchive.Observation>();
        foreach(var dir in Directory.GetDirectories(root).OrderBy(x=>x))
        {
            string path=Path.Combine(dir,"archive.json");
            if(!File.Exists(path)) continue;
            foreach(var row in JsonUtility.FromJson<PatrolArchive.Batch>(File.ReadAllText(path)).rows.Where(r=>r.label=="crack"))
            {
                var stem=Path.Combine(evidence,row.observation);
                var sample=JsonUtility.FromJson<Sample>(File.ReadAllText(Path.Combine(dir,row.photo.Split('-')[0]+".json")));
                var box=JsonUtility.FromJson<Box>(File.ReadAllText(stem+".json"));
                var image=new Texture2D(2,2,TextureFormat.RGB24,false);
                if(!image.LoadImage(File.ReadAllBytes(Path.Combine(dir,row.photo)))) throw new Exception("bad image");
                var rgb=image.GetRawTextureData();
                if(rgb.Length!=3*sample.width*sample.height)
                {
                    var colors=image.GetPixels32();
                    rgb=new byte[colors.Length*3];
                    for(int i=0;i<colors.Length;i++){rgb[3*i]=colors[i].r;rgb[3*i+1]=colors[i].g;rgb[3*i+2]=colors[i].b;}
                }
                history.TryGetValue((row.archive,row.day-1),out var previous);
                var m=CrackLength.Track(row,previous,sample,box,rgb);
                var snapshot=JsonUtility.FromJson<PatrolArchive.Observation>(JsonUtility.ToJson(row));
                snapshot.length=m;
                history[(row.archive,row.day)]=snapshot;
                UnityEngine.Object.DestroyImmediate(image);
                if(row.length.version==m.version && (row.length.status!=m.status || Math.Abs(row.length.millimetres-m.millimetres)>.1f))
                    throw new Exception("Replay mismatch "+row.observation);
                var site=scene.sites.SingleOrDefault(s=>s.origin=="random" && s.category=="crack" && s.wall==row.wall && Mathf.Abs(s.z-row.point.z)<.5f);
                // Mixed runs include two non-random fixtures. They do not belong to this mesh reference set.
                if(site==null && RandomMonth.Mixed &&
                    ((row.wall=="right" && Mathf.Abs(row.point.z-16)<.5f) ||
                     (row.wall=="left" && Mathf.Abs(row.point.z-9)<.5f))) continue;
                if(site==null) throw new InvalidDataException("Unmatched observation "+row.observation);
                double reference=Visible(site,sample.poses[row.channel],row.seconds,File.ReadAllBytes(stem+".bin"),out double total);
                csv.WriteLine(FormattableString.Invariant($"{row.day},{site.id},{row.wall},{row.archive},{row.length.status},{row.length.millimetres:F2},{m.status},{m.millimetres:F2},{reference:F2},{total:F2},{m.components},{m.unprojected},{m.occludedEnd},{m.skeletonPixels},{m.reason},{m.rawMM:F2},{m.anchored}"));
                count++;
            }
        }
        Debug.Log("VISIBLE_AUDIT_OK "+count);
    }
}
