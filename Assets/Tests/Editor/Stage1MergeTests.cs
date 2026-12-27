using System;
using System.Collections.Generic;
using System.IO;
using NUnit.Framework;
using UnityEngine;
using Yuetu.Inspection;

public sealed class Stage1MergeTests
{
    [Test]
    public void RetryDoesNotCreateAnotherArchiveOrLoseAnotherTasksEvidence()
    {
        var store=new Archive(Path.Combine(Application.dataPath,"../LocalData/MergeChecks"),Guid.NewGuid().ToString("N"));
        var tex=new Texture2D(2,2,TextureFormat.RGB24,false);
        var png=tex.EncodeToPNG();
        UnityEngine.Object.DestroyImmediate(tex);
        Observation Row(string id,string day,double t,string key=null)=>new Observation {
            id=id,task="task-"+id,day="2026-01-"+day,frame="F1",camera="left",category="crack",
            source=Source.Inference,capturedSec=t,decision=key==null?Decision.New:Decision.Matched,archive=key};
        var first=store.Save(Row("one","02",86400),png);
        var second=store.Save(Row("two","03",172800,first.archive),png);
        Assert.AreEqual(first.archive,second.archive);
        for(int retry=0;retry<2;retry++)
        {
            var saved=UnifiedPatrolBridge.SaveEvidence(store,Row("three","03",172810,first.archive),png);
            Assert.AreEqual("three",saved.id);
            Assert.AreEqual(Decision.Review,saved.decision);
            Assert.IsTrue(File.Exists(store.Photo(saved.id)));
        }
        Assert.AreEqual(3,store.All().Count);
        Action<Archive,IEnumerable<Opportunity>> legacy=Report.Export;
        legacy(store,Array.Empty<Opportunity>());
        string csv=Path.Combine(store.Root,"summary.csv");
        Assert.AreEqual(1,File.ReadAllLines(csv).Length);
        Report.Export(store,Array.Empty<Opportunity>(),includeUnfinished:true);
        Assert.AreEqual(4,File.ReadAllLines(csv).Length);
        StringAssert.Contains("incomplete",File.ReadAllText(csv));
    }

    [Test]
    public void LongTimelineCanRewindAndDoesNotFreezeAfterDayThree()
    {
        var early=MonthEvolution.At(48*3600);
        var late=MonthEvolution.At(719*3600);
        Assert.Greater(late.progress,early.progress);
        Assert.Greater(late.water,early.water);
        Assert.AreEqual(early,MonthEvolution.At(48*3600));
    }
}
