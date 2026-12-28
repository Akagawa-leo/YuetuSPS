using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;
using Process = System.Diagnostics.Process;

// Solve once per local material and schedule. No solver process on the render path.
public static class SiteEvolution
{
    [Serializable] class Input
    {
        public int wall, start, days;
        public float z, height, rate;
        public bool wet;
    }
    [Serializable] class Output { public ReplayGrowth.Key[] keys = null; public string engine = null; }
    static readonly Dictionary<string,ReplayGrowth.Key[]> cache = new();

    public static ReplayGrowth.Key[] Solve(int wall,float z,float height,int start,bool wet,float rate=1)
    {
        var request=JsonUtility.ToJson(new Input { wall=wall,z=z,height=height,start=start,
            days=ThreeDayReplay.Soak?30:3,wet=wet,rate=rate });
        if(cache.TryGetValue(request,out var saved)) return (ReplayGrowth.Key[])saved.Clone();
        string root=Path.GetFullPath(Path.Combine(Application.dataPath,".."));
        string node=Environment.GetEnvironmentVariable("FULL_TUNNEL_NODE");
        if(string.IsNullOrEmpty(node)) node=File.Exists(@"D:\nodejs\node.exe")?@"D:\nodejs\node.exe":"node";
        using var process=new Process { StartInfo=new System.Diagnostics.ProcessStartInfo {
            FileName=node, WorkingDirectory=root, Arguments="tools/cracklab-v4/longterm/site.cjs",
            UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,
            RedirectStandardOutput=true,RedirectStandardError=true } };
        process.Start();
        var output=process.StandardOutput.ReadToEndAsync();
        var errors=process.StandardError.ReadToEndAsync();
        process.StandardInput.WriteLine(request);
        process.StandardInput.Close();
        if(!process.WaitForExit(60000))
        {
            process.Kill();
            throw new TimeoutException("病害求解超时 "+request);
        }
        if(process.ExitCode!=0) throw new InvalidDataException(errors.Result);
        var result=JsonUtility.FromJson<Output>(output.Result);
        if(result==null || result.engine!=(wet?"tunnel42":"CrackLabV4") ||
           !ReplayGrowth.Valid(result.keys,start) || result.keys[0].second!=start ||
           result.keys[^1].second<ThreeDayReplay.EndTime)
            throw new InvalidDataException("病害求解结果无效 "+request);
        string dir=Path.Combine(root,"LocalData","SiteEvolution");
        Directory.CreateDirectory(dir);
        string path=Path.Combine(dir,Guid.NewGuid().ToString("N")+".json");
        File.WriteAllText(path,output.Result);
        Debug.Log("SITE_SOLVED "+path+" "+request);
        cache[request]=(ReplayGrowth.Key[])result.keys.Clone();
        return result.keys;
    }
}
