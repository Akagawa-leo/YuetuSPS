using System;
using System.IO;
using System.Linq;
using NUnit.Framework;
using UnityEngine;
using Obs=PatrolArchive.Observation;

public class UI07TrendTests
{
    // Synthetic calendar fixtures. No simulated target or ground truth is read by the production view.
    static Obs Crack(int d,float mm,string id="A",string status="estimated",int channel=2) => new Obs
    {
        experiment="sample",observation="o"+d,archive=id,day=d,channel=channel,wall="right",
        decision="matched",group="crack",label="crack",confirmed=true,stop="s"+d,
        length=new CrackLength{millimetres=mm,status=status}
    };
    static PatrolTrends Make(PatrolDaily data,int a,int b,TrendUnit unit,string id="") =>
        new PatrolTrends(data.Build(b,target:id),a,b,unit,id);

    [Test] public void UI08DistinctArchivesUseBestQualityAndRejectStaleValues()
    {
        var data=new PatrolDaily();
        var masked=Crack(1,33,"B");
        masked.length.occludedEnd=true;
        data.rows.AddRange(new[]{Crack(1,20),Crack(1,10,status:"partial"),masked,
            Crack(1,99,"C","unavailable"),Crack(2,0,"B","unavailable")});
        foreach(var unit in new[]{TrendUnit.Daily,TrendUnit.Weekly,TrendUnit.Monthly})
        {
            var p=Make(data,1,3,unit).periods.First();
            Assert.AreEqual(1,p.fullCount);
            Assert.AreEqual(1,p.PartialCount);
            Assert.AreEqual(1,p.UnavailableCount);
            Assert.AreEqual(p.cracks,p.fullCount+p.PartialCount+p.UnavailableCount);
        }
        var daily=Make(data,1,3,TrendUnit.Daily,"C").periods;
        Assert.AreEqual("不可测",daily[0].Quality);
        Assert.IsNull(daily[0].value);
        Assert.IsNotNull(daily[0].representative);
        Assert.IsNull(daily[1].representative);
        var week=Make(data,1,3,TrendUnit.Weekly,"B").periods.Single();
        Assert.AreSame(masked,week.representative);
        Assert.IsNull(week.value);
        Assert.IsNull(week.minimum);
    }

    [Test] public void UI08PartialAndUnavailableBreakLineWithoutChangingComparison()
    {
        var data=new PatrolDaily();
        data.rows.AddRange(new[]{Crack(1,100),Crack(2,50,status:"partial"),
            Crack(3,-1,status:"unavailable"),Crack(4,110)});
        var p=Make(data,1,4,TrendUnit.Daily,"A").periods;
        CollectionAssert.AreEqual(new[]{"完整测量","部分可见","不可测","完整测量"},p.Select(t=>t.Quality));
        Assert.AreEqual(50,p[1].value);
        Assert.IsNull(p[2].value);
        for(int i=1;i<p.Count;i++) Assert.IsFalse(PatrolTrends.Comparable(p[i-1].point,p[i].point));
        Assert.AreSame(p[0].point,p[3].days[0].prior);
    }

    [TestCase(1,TrendUnit.Daily)]
    [TestCase(31,TrendUnit.Daily)]
    [TestCase(32,TrendUnit.Weekly)]
    [TestCase(180,TrendUnit.Weekly)]
    [TestCase(181,TrendUnit.Monthly)]
    public void DefaultsRespectRange(int length,TrendUnit expected)
    {
        Assert.AreEqual(expected,PatrolTrends.Resolve(TrendUnit.Auto,length));
        Assert.AreEqual(TrendUnit.Monthly,PatrolTrends.Resolve(TrendUnit.Monthly,length));
    }

    [Test] public void ParseRangeRejectsReversedAndOutOfBoundsDates()
    {
        Assert.IsTrue(PatrolTrends.TryRange("2","2026-01-30",30,out int a,out int b));
        Assert.AreEqual(2,a);Assert.AreEqual(30,b);
        Assert.IsFalse(PatrolTrends.TryRange("3","2",30,out _,out _));
        Assert.IsFalse(PatrolTrends.TryRange("1","2026-02-01",30,out _,out _));
        Assert.IsFalse(PatrolTrends.TryRange("2026-02-29","300",365,out _,out _));
    }
    [Test] public void MondayWeeksAreClippedWithoutMovingTheQuery()
    {
        var p=Make(new PatrolDaily(),1,30,TrendUnit.Weekly).periods;
        CollectionAssert.AreEqual(new[]{1,5,12,19,26},p.Select(x=>x.from));
        CollectionAssert.AreEqual(new[]{4,11,18,25,30},p.Select(x=>x.to));
        CollectionAssert.AreEqual(new[]{true,false,false,false,true},p.Select(x=>x.clipped));
        Assert.IsTrue(p.All(x=>x.value==null));
        var m=Make(new PatrolDaily(),1,30,TrendUnit.Monthly).periods.Single();
        Assert.IsTrue(m.clipped);
        Assert.AreEqual("2026-01-30",PatrolTrends.Date(m.to));
    }
    [Test] public void CrossYearAndLeapMonthRespectCalendarEvenWithNoRecords()
    {
        var data=new PatrolDaily();
        var p=Make(data,360,400,TrendUnit.Monthly).periods;
        Assert.AreEqual(3,p.Count);Assert.AreEqual(365,p[0].to);Assert.AreEqual(396,p[1].to);
        var weeks=Make(data,362,368,TrendUnit.Weekly).periods;
        Assert.AreEqual(1,weeks.Count);Assert.IsFalse(weeks[0].clipped);
        var leap=Make(data,762,790,TrendUnit.Monthly).periods.Single();
        Assert.IsFalse(leap.clipped);Assert.AreEqual("2028-02-29",PatrolTrends.Date(leap.to));
    }
    [Test] public void OnlyCompletedEmptyTripsAreKnownZero()
    {
        var data=new PatrolDaily();
        data.done.Add(new PatrolTaskRecord{day=33,taskId="t"});
        var months=Make(data,1,91,TrendUnit.Monthly).periods;
        Assert.IsNull(months[0].value);Assert.AreEqual(0,months[1].value);
        Assert.AreEqual(1,months[1].recorded);Assert.IsNull(months[2].value);
        Assert.IsNull(Make(data,32,59,TrendUnit.Monthly,"A").periods[0].value);
    }
    [Test] public void OneArchivePerPeriodCountingFirstOutsideTheQuery()
    {
        var data=new PatrolDaily();
        data.rows.AddRange(new[]{Crack(2,100),Crack(5,110),Crack(5,130),Crack(6,120),Crack(7,70,"B")});
        var pending=Crack(7,10,"C");pending.decision="review";data.rows.Add(pending);
        data.stops["1"]=5;data.stops["2"]=5;data.stops["3"]=6;
        var p=Make(data,5,11,TrendUnit.Weekly).periods.Single();
        Assert.AreEqual(2,p.cracks);Assert.AreEqual(1,p.first);Assert.AreEqual(1,p.pending);
        Assert.AreEqual(3,p.stops);Assert.AreEqual(3,p.recorded);
        pending.decision="manual";
        Assert.AreEqual(3,Make(data,5,11,TrendUnit.Weekly).periods.Single().cracks);
    }
    [Test] public void WeeklyMeasurementIgnoresPartialAndOtherViews()
    {
        var data=new PatrolDaily();
        data.rows.AddRange(new[]{Crack(5,500,channel:1),Crack(6,110),Crack(7,80),Crack(8,60,status:"partial")});
        var p=Make(data,5,11,TrendUnit.Weekly,"A").periods.Single();
        Assert.AreEqual(7,p.point.day);Assert.AreEqual(80,p.value);
        Assert.AreEqual(80,p.minimum);Assert.AreEqual(110,p.maximum);
        var missing=Make(data,8,11,TrendUnit.Weekly,"A").periods[0];
        Assert.IsNull(missing.value);Assert.AreEqual("仅部分可见",missing.Quality);
        Assert.AreEqual(60,Make(data,8,8,TrendUnit.Daily,"A").periods[0].value);
    }

    [Test] public void LiveTaskCompletionDoesNotDuplicateData()
    {
        var d=new PatrolDaily{experiment="sample"};
        var t=new PatrolTaskRecord{taskId="T9",experiment="sample",day=7};
        d.UpdateTask(t,null);
        Assert.IsTrue(d.Build(7)[6].active);
        d.UpdateTask(null,t);
        d.UpdateTask(null,t);
        Assert.AreEqual(1,d.done.Count);
        Assert.IsTrue(d.Build(7)[6].complete);
        Assert.IsFalse(d.Build(7)[6].incomplete);
    }

    [Test] public void CsvRespectsFiltersMissingMeasurementsAndNeverOverwrites()
    {
        string path=Path.Combine(Application.temporaryCachePath,"ui07-"+Guid.NewGuid().ToString("N"));
        var data=new PatrolDaily{experiment="=sample"};
        var o=Crack(5,110);o.length.reason="a,\"b\"";
        data.rows.AddRange(new[]{Crack(4,80),o,Crack(5,345,"B"),Crack(7,700)});
        var query=Make(data,5,6,TrendUnit.Daily,"A");
        try
        {
            string dir=PatrolTrendCsv.Export(path,data,query,"sample");
            Assert.AreNotEqual(dir,PatrolTrendCsv.Export(path,data,query,"sample"));
            var raw=File.ReadAllLines(Path.Combine(dir,"观测明细.csv"));
            Assert.AreEqual(2,raw.Length);
            StringAssert.Contains("\"110.0\"",raw[1]);
            StringAssert.Contains("a,\"\"b\"\"",raw[1]);
            StringAssert.Contains("'=sample",raw[1]);
            var summary=File.ReadAllLines(Path.Combine(dir,"趋势汇总.csv"));
            Assert.AreEqual(3,summary.Length);
            StringAssert.Contains("未巡检",summary[2]);
            Assert.IsFalse(File.Exists(Path.Combine(dir,"summary.csv")));
        }
        finally { if(Directory.Exists(path)) Directory.Delete(path,true); }
    }
    [Test] public void HistorySeparatesSameKeyUnderTwoRootsWithoutStartingAReplay()
    {
        string path=Path.Combine(Application.temporaryCachePath,"ui07-"+Guid.NewGuid().ToString("N"));
        try
        {
            foreach(var sub in new[]{"set1","set2"})
            {
                var root=Directory.CreateDirectory(Path.Combine(path,sub,"tasks")).FullName;
                var t=new PatrolTaskRecord{experiment="shared",taskId="T"+sub,day=4};
                File.WriteAllText(Path.Combine(root,t.taskId+".json"),JsonUtility.ToJson(t));
                File.WriteAllText(Path.Combine(root,t.taskId+".started"),JsonUtility.ToJson(t));
            }
            var entries=PatrolHistoryIndex.Discover(path,Path.Combine(path,"set1"),out int errors);
            Assert.AreEqual(0,errors);
            Assert.AreEqual(2,entries.Count);
            Assert.IsTrue(entries.All(e=>e.Matches("shared") && e.completed.Count==1 && e.tasks.Count==1));
            Assert.AreEqual(1,entries.Count(e=>e.Matches("Tset2")));
        }
        finally { if(Directory.Exists(path)) Directory.Delete(path,true); }
    }

    [Test] public void TrendComparisonSeparatesC072AndC073AndExportsReason()
    {
        var data=new PatrolDaily{experiment="ver"};
        var oldObs=Crack(5,500); oldObs.length.version="C07-2";
        var newObs1=Crack(6,210); newObs1.length.version="C07-3"; newObs1.length.registeredMask=true; newObs1.length.reason="配准变化骨架墙面投影";
        var newPart=Crack(7,180,status:"partial"); newPart.length.version="C07-3"; newPart.length.registeredMask=true;
        newPart.length.occludedEnd=true; newPart.length.reason="端点紧邻管线遮挡";
        var newObs2=Crack(8,260); newObs2.length.version="C07-3"; newObs2.length.registeredMask=true; newObs2.length.reason="配准变化骨架墙面投影";
        Assert.IsFalse(PatrolTrends.Comparable(oldObs,newObs1));
        Assert.IsTrue(PatrolTrends.Comparable(newObs1,newObs2));
        Assert.IsFalse(PatrolTrends.Comparable(newObs1,newPart));
        data.rows.AddRange(new[]{oldObs,newObs1,newPart,newObs2});
        var period=Make(data,5,11,TrendUnit.Weekly,"A").periods.Single();
        Assert.AreEqual(8,period.point.day);
        Assert.AreEqual(260,period.value);
        Assert.AreEqual(210,period.minimum);
        Assert.AreEqual(260,period.maximum);
        string path=Path.Combine(Application.temporaryCachePath,"ui07-ver-"+Guid.NewGuid().ToString("N"));
        try
        {
            string dir=PatrolTrendCsv.Export(path,data,Make(data,5,8,TrendUnit.Daily,"A"),"ver");
            var detail=File.ReadAllText(Path.Combine(dir,"观测明细.csv"));
            StringAssert.Contains("配准变化骨架墙面投影",detail);
            StringAssert.Contains("端点紧邻管线遮挡",detail);
        }
        finally { if(Directory.Exists(path)) Directory.Delete(path,true); }
    }
}
