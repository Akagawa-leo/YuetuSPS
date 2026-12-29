using NUnit.Framework;
using System;
using System.IO;
using UnityEngine;
using O=PatrolArchive.Observation;

public class UI06DailyTests
{
    static O Row(int day,float length,string status="estimated",int channel=2) =>
        new O{day=day,archive="C-a",group="crack",decision="matched",wall="right",channel=channel,
            length=new CrackLength{status=status,millimetres=length}};
    [Test] public void LatestFullWinsAndStopsAreIndependent()
    {
        var d=new PatrolDaily();
        d.rows.AddRange(new[]{Row(2,10),Row(2,12),Row(2,3,"partial")});
        d.stops["s1"]=2;d.stops["s2"]=2;
        var day=d.Build(3,target:"C-a")[1];
        Assert.AreEqual(1,day.cracks); Assert.AreEqual(1,day.first);
        Assert.AreEqual(2,day.stops);Assert.AreEqual(12,PatrolDaily.Mm(day.point));
        Assert.AreEqual(0,d.Build(3,"left")[1].cracks);
        Assert.AreEqual(0,d.Build(3,group:"water")[1].cracks);
    }
    [Test] public void NoInterpolationOrDeltaFromPartialOrAnotherCamera()
    {
        var d=new PatrolDaily();
        d.rows.AddRange(new[]{Row(2,10),Row(3,5,"partial"),Row(4,15,channel:1),Row(6,18)});
        var days=d.Build(6,target:"C-a");
        Assert.IsNull(days[2].prior); Assert.IsTrue(days[3].mismatch);
        Assert.IsNull(days[4].point);Assert.IsFalse(days[4].HasData);
        Assert.AreEqual(2,days[5].prior.day);Assert.AreEqual(0,days[5].first);
    }
    [Test] public void LiveCommitIgnoresManualDuplicateAndForeignStops()
    {
        var d=new PatrolDaily{experiment="x",live=2};
        var stop=new PatrolDetection.StopRecord{id="stop",experiment="y",automatic=true,taskId="Trip",day=2};
        var row=Row(2,42);row.experiment="x";row.stop=stop.id;
        var batch=new PatrolArchive.Batch();batch.rows.Add(row);
        d.AddStop(stop,batch);
        stop.experiment="x";stop.automatic=false;
        d.AddStop(stop,batch);
        Assert.AreEqual(0,d.stops.Count);
        stop.automatic=true;
        d.AddStop(stop,batch);d.AddStop(stop,batch);
        Assert.AreEqual(1,d.rows.Count);Assert.AreEqual("Trip",d.TaskFor(row));
        Assert.AreEqual(1,d.Build(3)[1].cracks);
    }
    [Test] public void ReviewAndEmptyDayAreDifferent()
    {
        var d=new PatrolDaily{live=3};
        d.done.Add(new PatrolTaskRecord{day=2,taskId="T1"});
        var o=Row(3,-1);o.decision="review"; d.rows.Add(o);
        var days=d.Build(3);
        Assert.IsFalse(days[0].HasData);Assert.IsTrue(days[1].complete);
        Assert.AreEqual(0,days[1].cracks); Assert.AreEqual(1,days[2].pending);
        Assert.AreEqual(0,days[2].cracks); Assert.IsTrue(days[2].active);
        o.decision="manual";
        var next=d.Build(3,target:"C-a")[2];
        Assert.AreEqual(1,next.cracks);Assert.AreEqual(0,next.measured);Assert.AreEqual(0,next.pending);
    }
    [Test] public void ReopeningSeparatesExperimentsAndInterruptedTrips()
    {
        string dir=Path.Combine(Application.temporaryCachePath,"daily-"+Guid.NewGuid().ToString("N"));
        var tasks=Directory.CreateDirectory(Path.Combine(dir,"tasks")).FullName;
        try
        {
            var t=new PatrolTaskRecord{day=2,taskId="T1",experiment="x"};
            File.WriteAllText(Path.Combine(tasks,"T1.started"),JsonUtility.ToJson(t));
            Assert.IsTrue(PatrolDaily.Read(dir,"x",null).Build(2)[1].incomplete);
            File.WriteAllText(Path.Combine(tasks,"T1.json"),JsonUtility.ToJson(t));
            Assert.IsFalse(PatrolDaily.Read(dir,"x",null).Build(2)[1].incomplete);
            Assert.IsFalse(PatrolDaily.Read(dir,"y",null).Build(2)[1].complete);
        }
        finally {Directory.Delete(dir,true);}
    }

    [Test] public void C073VersionSeparatesFromC072AndOccludedEndStaysPartial()
    {
        var d=new PatrolDaily();
        var oldRow=Row(2,1200); oldRow.length.version="C07-2";
        var newRow1=Row(3,1000); newRow1.length.version="C07-3"; newRow1.length.registeredMask=true;
        var partialEnd=Row(4,850,"partial"); partialEnd.length.version="C07-3";
        partialEnd.length.registeredMask=true; partialEnd.length.occludedEnd=true; partialEnd.length.reason="端点紧邻管线遮挡";
        var newRow2=Row(5,1120); newRow2.length.version="C07-3"; newRow2.length.registeredMask=true;
        d.rows.AddRange(new[]{oldRow,newRow1,partialEnd,newRow2});
        var days=d.Build(5,target:"C-a");
        Assert.IsNull(days[2].prior);
        Assert.IsTrue(days[2].mismatch);
        Assert.AreEqual("不可比",days[2].Change);
        Assert.IsTrue(PatrolDaily.Measured(days[3].point));
        Assert.IsFalse(PatrolDaily.Full(days[3].point));
        Assert.AreEqual("部分可见",days[3].Quality);
        Assert.AreEqual("—",days[3].Change);
        Assert.AreEqual(3,days[4].prior.day);
        Assert.AreEqual("较第 3 天  +120.0 mm",days[4].Change);
    }

    [Test] public void RestoringC073ArchivePreservesRegisteredLengthFields()
    {
        string dir=Path.Combine(Application.temporaryCachePath,"daily-c073-"+Guid.NewGuid().ToString("N"));
        string stopDir=Directory.CreateDirectory(Path.Combine(dir,"20261229-220000-001-abcdef01")).FullName;
        try
        {
            var stop=new PatrolDetection.StopRecord{id=Path.GetFileName(stopDir),experiment="exp-c073",automatic=true,taskId="T1",day=2,savedAt=100};
            File.WriteAllText(Path.Combine(stopDir,"stop.json"),JsonUtility.ToJson(stop));
            var obs=Row(2,912.4f,"partial",1);
            obs.experiment="exp-c073"; obs.stop=stop.id; obs.observation="obs1"; obs.wall="left"; obs.photo="trigger-Left.png";
            obs.length.version="C07-3"; obs.length.registeredMask=true; obs.length.occludedEnd=true;
            obs.length.visiblePixels=86; obs.length.reason="端点紧邻管线遮挡";
            var batch=new PatrolArchive.Batch(); batch.rows.Add(obs);
            File.WriteAllText(Path.Combine(stopDir,"archive.json"),JsonUtility.ToJson(batch));
            var daily=PatrolDaily.Read(dir,"exp-c073",null);
            Assert.AreEqual(0,daily.errors);
            Assert.AreEqual(1,daily.rows.Count);
            var loaded=daily.rows[0].length;
            Assert.AreEqual("C07-3",loaded.version);
            Assert.IsTrue(loaded.registeredMask);
            Assert.IsTrue(loaded.occludedEnd);
            Assert.AreEqual(86,loaded.visiblePixels);
            Assert.AreEqual("端点紧邻管线遮挡",loaded.reason);
        }
        finally {Directory.Delete(dir,true);}
    }
}
