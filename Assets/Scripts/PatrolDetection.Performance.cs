using System;
using System.Buffers;
using System.IO;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.Rendering;

public sealed partial class PatrolDetection
{
    static bool ReferenceReady(string folder)
    {
        string custom = Environment.GetEnvironmentVariable("YUETU_WALL_REF_DIR");
        string root = !string.IsNullOrEmpty(custom) ? custom : Path.Combine(folder, "../LocalData/WallReference");
        for (int cam = 1; cam <= 2; cam++)
            for (int i = 0; i <= 96; i++)
                if (!File.Exists(Path.Combine(root, $"2-{cam}-{i}.png"))) return false;
        return true;
    }

    Task evidenceJob;
    static Task WriteImages(string dir, Sample first, Sample second)
    {
        Directory.CreateDirectory(dir);
        return Task.Run(()=>{
            void Write(string kind, Sample sample)
            {
                for(int i=0;i<3;i++)
                {
                    byte[] png=ImageConversion.EncodeArrayToPNG(sample.rgb[i],
                        UnityEngine.Experimental.Rendering.GraphicsFormat.R8G8B8_UNorm,960,540,960*3);
                    if(png==null || png.Length==0)throw new IOException("PNG encoding failed");
                    File.WriteAllBytes(Path.Combine(dir,kind+"-"+Names[i]+".png"),png);
                }
                File.WriteAllText(Path.Combine(dir,kind+".json"),JsonUtility.ToJson(sample,true));
            }
            Write("trigger",first);
            Write("stopped",second);
        });
    }

    double cost, fpsStart;
    int fpsFrames, fps;
    bool syncOnly;
    bool AsyncCapture => !syncOnly && SystemInfo.supportsAsyncGPUReadback;
    public string Performance => !Running ? $"{fps} FPS" : Latest==null ?
        $"{fps} FPS   ·   检测准备中" :
        $"{fps} FPS   {Latest.result.device}   推理 {Latest.result.ms:F0} ms   总计 {(Latest.detectedAt-Latest.capturedAt)*1000:F0} ms";

    void TickFps()
    {
        double now=Time.realtimeSinceStartupAsDouble;
        if(fpsStart==0)fpsStart=now;
        fpsFrames++;
        if(now-fpsStart<.5)return;
        fps=(int)Math.Round(fpsFrames/(now-fpsStart));
        fpsStart=now;
        fpsFrames=0;
    }

    Task CaptureFeeds(Sample sample)
    {
        var previous=RenderTexture.active;
        var reads=new Task[3];
        try
        {
            for(int i=0;i<3;i++)
            {
                var cam=rig.Feed(i);
                sample.poses[i]=new Pose {camera=Names[i],position=cam.transform.position,
                    rotation=cam.transform.rotation,projection=cam.projectionMatrix};
                cam.Render();
                if(AsyncCapture)
                    reads[i]=ReadFeed(sample,i,cam.targetTexture);
                else
                {
                    RenderTexture.active=cam.targetTexture;
                    scratch.ReadPixels(new Rect(0,0,960,540),0,0,false);
                    sample.rgb[i]=scratch.GetRawTextureData();
                    reads[i]=Task.CompletedTask;
                }
            }
        }
        finally {RenderTexture.active=previous;}
        return Task.WhenAll(reads);
    }

    Task ReadFeed(Sample sample,int channel,RenderTexture rt)
    {
        var ready=new TaskCompletionSource<byte[]>(TaskCreationOptions.RunContinuationsAsynchronously);
        AsyncGPUReadback.Request(rt,0,TextureFormat.RGBA32,request=>{
            if(request.hasError)
            {
                syncOnly=true;
                ready.TrySetException(new InvalidOperationException("Async readback failed. Retrying with synchronous capture."));
                return;
            }
            var data=request.GetData<byte>();
            if(data.Length!=960*540*4)
            {
                syncOnly=true;
                ready.TrySetException(new InvalidOperationException("Unexpected camera layout"));
                return;
            }
            var bytes=ArrayPool<byte>.Shared.Rent(data.Length);
            Unity.Collections.NativeArray<byte>.Copy(data,bytes,data.Length);
            ready.TrySetResult(bytes);
        });
        return PackRgb(ready.Task,sample,channel);
    }

    static async Task PackRgb(Task<byte[]> source,Sample sample,int channel)
    {
        var rgba=await source.ConfigureAwait(false);
        try
        {
            var rgb=new byte[960*540*3];
            for(int a=0,b=0;b<rgb.Length;a+=4,b+=3)
            {
                rgb[b]=rgba[a];
                rgb[b+1]=rgba[a+1];
                rgb[b+2]=rgba[a+2];
            }
            sample.rgb[channel]=rgb;
        }
        finally {ArrayPool<byte>.Shared.Return(rgba);}
    }
}
