using System;
using System.IO;
using System.Text;
using UnityEngine;
using static PatrolDetection;

public static class LengthCheck
{
    static void Check(bool ok,string name)
    {
        if(!ok) throw new Exception("C07 FAIL "+name);
        Debug.Log("C07 PASS "+name);
    }
    public static void Run(ThreeDayReplay replay)
    {
        string dir=replay.Rig.Detector.Root;
        Directory.CreateDirectory(dir);
        var report=new StringBuilder("scene,reference_mm,estimated_mm,error_percent,status\n");
        var sample=new Sample{width=640,height=480};
        var p=sample.poses[0]=new PatrolDetection.Pose{position=new Vector3(200,3,0),rotation=Quaternion.identity,
            projection=Matrix4x4.Perspective(2*Mathf.Atan(.6f)*Mathf.Rad2Deg,640f/480, .1f,30)};
        var wall=new GameObject("suizaobi_test");
        var col=wall.AddComponent<BoxCollider>();
        col.size=new Vector3(12,6,.1f);
        col.center=new Vector3(0,0,.05f);
        wall.transform.position=p.position+Vector3.forward*4;
        var rgb=new byte[640*480*3];
        Box roi=null;
        void Begin(float yaw)
        {
            wall.transform.rotation=Quaternion.Euler(0,yaw,0);
            Physics.SyncTransforms();
            for(int i=0;i<rgb.Length;i++) rgb[i]=120;
            roi=new Box{label="crack",wall="right",x=640,y=480};
        }
        // Synthetic camera samples from fixed metre coordinates, independent of the raycast estimator.
        void Line(float x0,float y0,float x1,float y1)
        {
            for(int j=0;j<=1000;j++)
            {
                float t=j/1000f;
                var q=wall.transform.TransformPoint(Mathf.Lerp(x0,x1,t),Mathf.Lerp(y0,y1,t),0)-p.position;
                int u=Mathf.RoundToInt(320+400*q.x/q.z),v=Mathf.RoundToInt(240-400*q.y/q.z);
                for(int y=v-1;y<=v+1;y++) for(int x=u-1;x<=u+1;x++)
                {
                    if(x<0 || x>=640 || y<0 || y>=480) continue;
                    int index=3*((479-y)*640+x);
                    rgb[index]=rgb[index+1]=rgb[index+2]=10;
                    roi.x=Math.Min(roi.x,x);roi.y=Math.Min(roi.y,y);
                    roi.w=Math.Max(roi.w,x+1);roi.h=Math.Max(roi.h,y+1);
                }
            }
        }
        void Measure(string name,float known,bool partial=false)
        {
            roi.w-=roi.x;roi.h-=roi.y;
            var m=CrackLength.Estimate(sample,0,roi,rgb);
            float err=100*(m.millimetres-known)/known;
            report.AppendLine(FormattableString.Invariant($"{name},{known:F1},{m.millimetres:F1},{err:F2},{m.status}"));
            File.WriteAllText(Path.Combine(dir,"checks.csv"),report.ToString());
            Check(Mathf.Abs(err)<8 && (!partial || m.status=="partial"),name+" "+m.Summary);
        }
        Begin(0);Line(0,-.5f,0,.5f);Measure("frontal",1000);
        Begin(0);Line(0,-.5f,0,.5f);
        roi.w=345;
        for(int y=255;y<292;y++)
        {
            int i=3*((479-y)*640+340);
            rgb[i]=rgb[i+1]=rgb[i+2]=63;
        }
        Measure("panel_joint",1000);
        Begin(38);Line(-.6f,0,.6f,0);Measure("oblique",1200);
        Begin(0);Line(0,-.5f,0,.5f);Line(0,0,.5f,0);Measure("branch",1500);
        Begin(0);Line(0,-.5f,0,-.1f);Line(0,.1f,0,.5f);Measure("occlusion",800,true);
        Begin(0);Line(-3.6f,0,-2.4f,0);Measure("clipped",800,true);
        Begin(0);Line(-.4f,-.3f,.4f,.3f);Measure("diagonal",1000);
        Check(CrackLength.Estimate(sample,0,new Box{label="crack",w=10,h=2},rgb).status=="unavailable","low resolution");
        var matrix=p.projection;p.projection=default;
        Check(CrackLength.Estimate(sample,0,roi,rgb).status=="unavailable","missing projection");
        p.projection=matrix;
        Begin(0);roi.x=roi.y=40;roi.w=roi.h=80;
        Check(CrackLength.Estimate(sample,0,roi,rgb).status=="unavailable","blank region");
        // Uniform synthetic wall, known 10 mm/px, with unchanged dark structural pixels.
        p.camera="Left";
        sample.poses[1]=p;
        void Registered(string name,float expected,bool partial,bool pipe=false)
        {
            roi.w-=roi.x;roi.h-=roi.y;
            var bits=new byte[(roi.w*roi.h+7)/8];
            for(int v=0;v<roi.h;v++)
            for(int u=0;u<roi.w;u++)
            {
                int pixel=3*((479-v-roi.y)*640+roi.x+u);
                if(rgb[pixel]>=20) continue;
                int k=v*roi.w+u;
                bits[k/8]|=(byte)(128>>(k%8));
                roi.changePx++;
            }
            roi.method="wall-change";
            roi.visibleBits=Convert.ToBase64String(bits);
            int y0=pipe?roi.y-8:236;
            for(int v=y0;v<y0+8;v++)
            for(int u=250;u<390;u++)
            {
                int i=3*((479-v)*640+u);
                rgb[i]=rgb[i+1]=rgb[i+2]=4;
            }
            var result=CrackLength.Estimate(sample,1,roi,rgb);
            float error=(result.millimetres-expected)*100/expected;
            report.AppendLine(FormattableString.Invariant($"{name},{expected:F1},{result.millimetres:F1},{error:F2},{result.status}"));
            Check(result.registeredMask && Mathf.Abs(error)<8 && result.status==(partial?"partial":"estimated"),name);
            if(name=="registered_dense_forks")
            {
                PatrolArchive.Observation Row(int day)=>new PatrolArchive.Observation{
                    day=day,wall="right",archive="test",experiment="check",channel=1,confirmed=true,decision="matched"};
                var first=Row(1);
                first.length=JsonUtility.FromJson<CrackLength>(JsonUtility.ToJson(result));
                var now=Row(2);
                var repeat=CrackLength.Track(now,first,sample,roi,rgb);
                Check(repeat.anchored && Mathf.Abs(repeat.millimetres-result.millimetres)<.1f,$"same registered frame stable {repeat.anchored} {repeat.millimetres} {result.millimetres}");
                Check(!CrackLength.Track(Row(3),first,sample,roi,rgb).anchored,"day gap resets");
                now.archive="different";
                Check(!CrackLength.Track(now,first,sample,roi,rgb).anchored,"archive change resets");
                now.archive="test";
                var pose=p.position;
                p.position+=Vector3.right*.01f;
                Check(!CrackLength.Track(now,first,sample,roi,rgb).anchored,"pose change resets");
                p.position=pose;
                var cut=JsonUtility.FromJson<Box>(JsonUtility.ToJson(roi));
                var shorter=(byte[])bits.Clone();
                for(int i=0;i<12*roi.w;i++)
                {
                    int bit=128>>(i&7);
                    if((shorter[i>>3]&bit)==0) continue;
                    shorter[i>>3]^=(byte)bit;
                    cut.changePx--;
                }
                cut.visibleBits=Convert.ToBase64String(shorter);
                var lost=CrackLength.Track(now,first,sample,cut,rgb);
                Check(!lost.anchored && lost.millimetres>0 && lost.millimetres<result.millimetres-50,
                    "real visible loss remains measurable");
            }
            roi.changePx++;
            Check(CrackLength.Estimate(sample,1,roi,rgb).status=="unavailable",name+" rejects corrupt mask");
        }
        Begin(0);Line(0,-.5f,0,-.1f);Line(0,.1f,0,.5f);
        Registered("registered_gap",800,true);
        Begin(0);Line(0,-.5f,0,.5f);Registered("registered_endpoint",1000,true,true);
        Begin(0);Line(-.4f,-.3f,-.1f,-.3f);Line(-.1f,-.3f,-.1f,-.1f);
        Registered("registered_corner",500,false);
        Begin(0);Line(0,-.5f,0,.5f);
        roi.cropEdge=true;
        Registered("registered_crop_edge",1000,true);
        // Four terminal branches with a shared trunk. Count the trunk once.
        Begin(0);Line(0,-.5f,0,.5f);
        for(int j=0;j<4;j++)
        {
            float y=.15f+j*.07f;
            Line(0,y,j%2==0?.18f:-.18f,y);
        }
        Registered("registered_dense_forks",1720,false);
        File.WriteAllText(Path.Combine(dir,"checks.csv"),report.ToString());
        UnityEngine.Object.Destroy(wall);
        Debug.Log("C07_OK");
    }
}
