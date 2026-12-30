using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;

[Serializable]
public sealed class RandomMonth
{
    public static readonly string[] Args=Environment.GetCommandLineArgs();
    public static bool Active => Array.IndexOf(Args,"-randomMonth")>=0;
    public static bool Reference => Array.IndexOf(Args,"-referenceOnly")>=0;
    public static bool Probe => Array.IndexOf(Args,"-randomProbe")>=0;
    public static int Parameter(string key,int fallback,int min,int max)
    {
        int i=Array.IndexOf(Args,key);
        if(i<0) return fallback;
        if(i+1<Args.Length && int.TryParse(Args[i+1],out int value) && value>=min && value<=max) return value;
        throw new ArgumentException(key);
    }
    public static readonly int Seed=Active?Parameter("-scenarioSeed",73127,1,int.MaxValue):0;
    public static readonly int Count=Active?Parameter("-defectCount",12,4,20):0;
    public static readonly int MixedDays = Active && Array.IndexOf(Args,"-mixedFifteen")>=0 ? 15 :
        Active && Array.IndexOf(Args,"-mixedFive")>=0 ? 5 : 0;
    public static bool Mixed => MixedDays>0;
    // Day 1 is reserved for evolution, so 15 round trips finish on day 16.
    public static bool RandomFifteen => Active && !Mixed && Array.IndexOf(Args,"-randomFifteen")>=0;
    public static int FirstDay => RandomFifteen && Array.IndexOf(Args,"-late15")>=0 ? 16 : 2;
    public static int LastDay => Mixed ? MixedDays+1 : RandomFifteen ? FirstDay+14 : 30;
    public static string Key=>(Mixed?"Mixed"+MixedDays+"-":RandomFifteen?"Random15-":"Random30-")+Seed+"-"+Count;
    public int seed=Seed;
    public int totalDays = 30;
    public int defectCount = Count;
    public List<Site> sites=new List<Site>();
    [Serializable] public class Site
    {
        public string id,wall,category;
        public float z,height,width,size,angle,bend,phase,rate;
        public bool mirror;
        public int onset;
        public int FirstVisible => track[0].second;
        public string origin="random";
        [NonSerialized] public ReplayGrowth.Key[] track;
        [NonSerialized] public SiteEvolution.Morphology morphology;
        [NonSerialized] public Renderer surface;
        [NonSerialized] public SiteCrackMesh crackMesh;
        [NonSerialized] public Vector3 centre;
        public (float reveal,float width,float height) State(double t)
        {
            bool wet=category=="water";
            float k=ReplayGrowth.At(track,t);
            float scale=wet && origin=="manual"?Mathf.Sqrt(k):k;
            return (k,width*(wet?scale:1),size*scale);
        }
    }

    public sealed class PreviewSummary
    {
        public int seed, totalCount, totalDays;
        public int leftCount, rightCount, crackCount, waterCount;
        public int minDay = 30, maxDay = 1;
        public float minCrackHeight = float.MaxValue, maxCrackHeight;
        public float minWaterWidth = float.MaxValue, maxWaterWidth;
        public List<string> siteLines = new List<string>();
    }

    public static PreviewSummary ComputePreview(WallPlacement placement, int customSeed, int customCount, int days)
    {
        int runSeed = Math.Max(1, customSeed);
        int runCount = Math.Clamp(customCount, 4, 20);
        int runDays = Math.Clamp(days, 1, 30);
        var summary = new PreviewSummary { seed = runSeed, totalCount = runCount, totalDays = runDays };
        var placed = new List<(string wall, float z)>();
        var random = new System.Random(runSeed);
        float Range(float a, float b) => Mathf.Lerp(a, b, (float)random.NextDouble());
        int offset = random.Next(4);
        for (int i = 0; i < runCount; i++)
        {
            int type = (i + offset) % 4;
            bool left = type < 2, wet = type % 2 == 1;
            string wall = left ? "left" : "right";
            bool ok = false;
            for (int trial = 0; trial < 500; trial++)
            {
                float z = Range(3, 45), height = Range(3.10f, 3.94f);
                if (i == 4 && placed.Count > 0) z = placed[0].z + (placed[0].z < 24 ? 1 : -1) * Range(1.35f, 1.65f);
                if (placed.Exists(s => s.wall == wall && Mathf.Abs(s.z - z) < 1.3f)) continue;
                if (placement && !placement.Resolve(left ? WallPlacement.Surface.Left : WallPlacement.Surface.Right, z, height, out _)) continue;
                float w = wet ? Range(.94f, 1.42f) : Range(.48f, .76f);
                float sz = wet ? Range(.92f, 1.33f) : Range(1.36f, 1.94f);
                Range(wet ? -38 : -16, wet ? 38 : 16); // angle
                Range(-.14f, .14f); // bend
                Range(0, 6.28f); // phase
                random.Next(2); // mirror
                Range(.76f, .99f); // rate
                int rawDay = i < 4 ? 0 : random.Next(5);
                int rawHour = i < 4 ? 0 : random.Next(4, 10);
                int clampedDay = runDays <= 1 ? 0 : Math.Min(rawDay, runDays - 1);
                int appearDay = 1 + (i < 4 ? 0 : clampedDay);

                placed.Add((wall, z));
                if (left) summary.leftCount++; else summary.rightCount++;
                if (wet)
                {
                    summary.waterCount++;
                    summary.minWaterWidth = Mathf.Min(summary.minWaterWidth, w);
                    summary.maxWaterWidth = Mathf.Max(summary.maxWaterWidth, w);
                }
                else
                {
                    summary.crackCount++;
                    summary.minCrackHeight = Mathf.Min(summary.minCrackHeight, sz);
                    summary.maxCrackHeight = Mathf.Max(summary.maxCrackHeight, sz);
                }
                summary.minDay = Math.Min(summary.minDay, appearDay);
                summary.maxDay = Math.Max(summary.maxDay, appearDay);
                summary.siteLines.Add($"R{i + 1:00} · {(wet ? "渗水" : "裂缝")} · {(left ? "左墙" : "右墙")} {z:0.#}m (高 {height:0.##}m) · 第 {appearDay} 天");
                ok = true;
                break;
            }
            if (!ok) break;
        }
        summary.totalCount = placed.Count;
        if (summary.minCrackHeight > 100f) summary.minCrackHeight = 0f;
        if (summary.minWaterWidth > 100f) summary.minWaterWidth = 0f;
        return summary;
    }

    public RandomMonth(ThreeDayReplay replay,WallPlacement placement)
    {
        seed = Seed;
        defectCount = Count;
        totalDays = 30;
        if(Reference) return;
        Build(replay, placement, seed, defectCount, totalDays, Mixed, isCliBatch: true);
    }

    public RandomMonth(ThreeDayReplay replay, WallPlacement placement, int customSeed, int customCount, int days)
    {
        seed = Math.Max(1, customSeed);
        defectCount = Math.Clamp(customCount, 4, 20);
        totalDays = Math.Clamp(days, 1, 30);
        Build(replay, placement, seed, defectCount, totalDays, false, isCliBatch: false);
    }

    void Build(ThreeDayReplay replay, WallPlacement placement, int runSeed, int runCount, int runDays, bool avoidFixtures, bool isCliBatch)
    {
        var random=new System.Random(runSeed);
        float Range(float a,float b)=>Mathf.Lerp(a,b,(float)random.NextDouble());
        int offset=random.Next(4);
        for(int i=0;i<runCount;i++)
        {
            int type=(i+offset)%4;
            bool left=type<2,wet=type%2==1;
            string wall=left?"left":"right";
            for(int trial=0;trial<500;trial++)
            {
                float z=Range(3,45),height=Range(3.10f,3.94f);
                // Include a close, same-wall pair in addition to independently sampled sites.
                if(i==4) z=sites[0].z+(sites[0].z<24?1:-1)*Range(1.35f,1.65f);
                if(avoidFixtures && (left ? Mathf.Abs(z-9)<3 || Mathf.Abs(z-36)<3 : Mathf.Abs(z-16)<3 || Mathf.Abs(z-30)<3)) continue;
                if(sites.Exists(s=>s.wall==wall && Mathf.Abs(s.z-z)<1.3f)) continue;
                if(!placement.Resolve(left?WallPlacement.Surface.Left:WallPlacement.Surface.Right,z,height,out var hit)) continue;
                int rawDay = i < 4 ? 0 : random.Next(5);
                int rawHour = i < 4 ? 0 : random.Next(4, 10);
                int onsetSeconds;
                if (isCliBatch)
                {
                    onsetSeconds = (i < 4 ? 0 : rawDay * 24 + rawHour) * 3600;
                }
                else
                {
                    int clampedDay = runDays <= 1 ? 0 : Math.Min(rawDay, runDays - 1);
                    onsetSeconds = i < 4 ? 0 : (clampedDay * 24 + (runDays == 1 ? Math.Min(rawHour, 12) : rawHour)) * 3600;
                }
                var site=new Site{id="R"+(i+1).ToString("00"),wall=wall,category=wet?"water":"crack",
                    z=z,height=height,width=wet?Range(.94f,1.42f):Range(.48f,.76f),
                    size=wet?Range(.92f,1.33f):Range(1.36f,1.94f),
                    angle=wet?Range(-38,38):Range(-16,16),bend=Range(-.14f,.14f),phase=Range(0,6.28f),
                    mirror=random.Next(2)==1,rate=Range(.76f,.99f),
                    onset=onsetSeconds,centre=hit.point+hit.normal*.085f};
                var solved=SiteEvolution.SolveDetailed(left?1:0,z,height,site.onset+1,wet,site.rate,false,runDays);
                site.track=solved.keys;
                site.morphology=wet?null:solved.morphology;
                var go=new GameObject(site.id);
                go.transform.SetParent(replay.transform,false);
                go.transform.SetPositionAndRotation(site.centre,Quaternion.LookRotation(-hit.normal,Vector3.up)*Quaternion.Euler(0,0,site.angle));
                if(wet)
                {
                    go.AddComponent<MeshFilter>().sharedMesh=Warp(site);
                    site.surface=go.AddComponent<MeshRenderer>();
                    site.surface.sharedMaterial=replay.water.sharedMaterial;
                }
                else
                {
                    go.AddComponent<MeshFilter>();
                    site.surface=go.AddComponent<MeshRenderer>();
                    site.crackMesh=SiteCrackMesh.Attach(site.surface,site.morphology,site.mirror,site.bend,site.phase);
                }
                sites.Add(site);
                break;
            }
            if(sites.Count!=i+1) throw new InvalidDataException("Unable to place "+i);
        }
    }

    public void EnsureHorizon(int days)
    {
        totalDays = Math.Clamp(days, 1, 30);
        int requiredEnd = totalDays * ReplayGrowth.Day - 1;
        foreach (var site in sites)
        {
            if (site.origin != "random" || site.track == null || site.track.Length == 0) continue;
            if (site.track[^1].second >= requiredEnd) continue;
            bool wet = site.category == "water";
            int wall = site.wall == "left" ? 1 : site.wall == "crown" ? 2 : 0;
            var solved = SiteEvolution.SolveDetailed(wall, site.z, site.height, site.onset + 1, wet, site.rate, false, totalDays);
            site.track = solved.keys;
            if (!wet)
            {
                site.morphology = solved.morphology;
                if (site.surface)
                    site.crackMesh = SiteCrackMesh.Attach(site.surface, site.morphology, site.mirror, site.bend, site.phase);
            }
        }
    }

    public List<Site> OutOfRangeSites(int newTotalDays)
    {
        int cutoff = Math.Clamp(newTotalDays, 1, 30) * ReplayGrowth.Day - 1;
        var list = new List<Site>();
        foreach (var s in sites)
            if (s.origin == "random" && s.track != null && s.track.Length > 0 && s.FirstVisible > cutoff)
                list.Add(s);
        return list;
    }

    public void Dispose()
    {
        foreach (var site in sites)
        {
            if (site.origin == "random" && site.surface)
                UnityEngine.Object.Destroy(site.surface.gameObject);
        }
        sites.Clear();
    }

    static Mesh Warp(Site s)
    {
        const int n=24;
        var vertices=new List<Vector3>();
        var uv=new List<Vector2>();
        var triangles=new List<int>();
        for(int j=0;j<=n;j++)
        {
            float v=j/(float)n;
            float shift=s.bend*Mathf.Sin(v*8+s.phase);
            float warp=1+.13f*Mathf.Cos(v*9+s.phase);
            for(int k=0;k<2;k++)
            {
                vertices.Add(new Vector3((k-.5f)*warp+shift,v-.5f,0));
                uv.Add(new Vector2(s.mirror?1-k:k,v));
            }
            int a=2*j;
            if(j<n) triangles.AddRange(new[]{a,a+2,a+1,a+1,a+2,a+3});
        }
        var mesh=new Mesh();
        mesh.SetVertices(vertices);mesh.SetUVs(0,uv);mesh.SetTriangles(triangles,0);
        mesh.RecalculateNormals();mesh.RecalculateBounds();
        return mesh;
    }
    readonly MaterialPropertyBlock block=new MaterialPropertyBlock();
    public void Display(double seconds)
    {
        foreach(var site in sites)
        {
            if(site.origin!="random") continue;
            var state=site.State(seconds);
            var r=site.surface;
            r.enabled=state.reveal>0;
            if(!r.enabled) continue;
            if(site.category=="crack")
            {
                if(site.crackMesh!=null)
                    site.crackMesh.Render(seconds,site.centre,site.width,site.size,state.reveal);
                else
                    ReplayGrowth.Reveal(r,block,site.centre,site.width,site.size,state.reveal);
            }
            else r.transform.localScale=new Vector3(state.width,state.height,1);
        }
    }
}
