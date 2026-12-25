using System;
using System.IO;
using System.Linq;
using Yuetu.Inspection;

class Check
{
    static void Assert(bool ok, string test)
    {
        if (!ok) throw new Exception(test);
        Console.WriteLine("PASS " + test);
    }

    static Observation Row(string id, int day)
    {
        return new Observation { id=id, day="2026-01-0"+day, task="T"+day, frame=id,
            category="crack", camera="left", capturedSec=day*100, decision=Decision.New };
    }

    static void Main()
    {
        var trip = new Trip(8,2);
        trip.Advance(2);
        trip.Stop();
        trip.Advance(900);
        Assert(trip.Position == 4 && trip.Travelled == 4, "stopped");
        trip.Resume();
        trip.Advance(2);
        Assert(trip.Position == 8 && trip.Direction == -1, "reverse at end");
        trip.Advance(1);
        Assert(trip.Position == 6 && trip.Travelled == 10, "return");
        trip.Advance(100);
        Assert(trip.Position == 0 && trip.Travelled == 16 && trip.Finished, "clamped finish");
        var fast = new Trip(8,2);
        fast.Advance(5);
        Assert(fast.Position == 6, "overshoot");

        string root = Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N"));
        byte[] png = Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=");
        try
        {
            var store = new Archive(root,"demo");
            try { store.Save(Row("bad",2), new byte[0]); throw new Exception(); }
            catch (InvalidDataException) {}
            Assert(!store.All().Any(), "failed save invisible");
            var a = store.Save(Row("first",2),png);
            store.Save(Row("first",2),png);
            var b = Row("next",3);
            b.archive = a.archive;
            b.decision = Decision.Matched;
            b.widthMm = .5;
            store.Save(b,png);
            b.id = "again";
            Assert(store.Save(b,png).id == "next", "daily dedup");
            store = new Archive(root,"demo");
            Assert(store.All().Count == 2 && store.All()[1].widthMm == .5 &&
                File.ReadAllBytes(store.Photo("next")).SequenceEqual(png), "two-day offline reload");
            var pending = Row("review",3);
            pending.decision = Decision.Review;
            Assert(string.IsNullOrEmpty(store.Save(pending,png).archive), "review");
            Assert(store.Candidates("crack",301,Source.Sample).Single().id == "next" &&
                !store.Candidates("crack",301,Source.Inference).Any(), "candidate isolation");
            Assert(new Archive(root,"another").All().Count == 0, "experiment isolation");
            var month = new Archive(root,"month");
            for (int i = 1; i <= 30; ++i)
            {
                var daily = Row("day" + i,i);
                daily.day = "2026-01-" + i.ToString("00");
                daily.archive = "A-day1";
                if (i > 1) daily.decision = Decision.Matched;
                month.Save(daily,png);
                month.Save(daily,png);
            }
            Assert(month.All().Count == 30 && month.Candidates("crack",3100,Source.Sample)
                .Single().id == "day30", "30-day archive replay");

            // Synthetic fixtures only, disposed with the temporary experiment.
            foreach (var id in new[] {"hit","extra"})
            {
                var r = Row(id,2);
                r.source = Source.Inference;
                store.Save(r,png);
            }
            Report.Export(store, new[] {
                new Opportunity { task="T2",day=a.day,target="x",observation="hit",onsetSec=150,executed=true,source=Source.Inference },
                new Opportunity { task="T2",day=a.day,target="y",executed=true,source=Source.Inference },
                new Opportunity { task="T1",day="2026-01-01",target="x",source=Source.Inference },
                new Opportunity { task="T3",day=b.day,target="ignored",executed=true }
            });
            var csv = File.ReadAllLines(Path.Combine(store.Root,"observations.csv"));
            Assert(csv.Length == 6 && csv[1].Contains("\"\",\"\",\"\""), "CSV count and blanks");
            var stats = File.ReadAllLines(Path.Combine(store.Root,"evaluation.csv"));
            var summary = File.ReadAllLines(Path.Combine(store.Root,"summary.csv"));
            Assert(summary.Length == 3 && summary[1].Contains("\"not_run\",\"\",\"\",\"\",\"\"") &&
                summary[2].EndsWith("\"executed\",\"2\",\"1\",\"1\",\"1\""), "task summary");
            Assert(stats.Length == 5 && stats.Any(s => s.Contains("\"hit\",\"50\"")) &&
                stats.Any(s => s.Contains("\"miss\",\"\",\"0\",\"1\"")) &&
                stats.Any(s => s.Contains("\"false_positive\",\"\",\"1\",\"0\"")) &&
                stats.Any(s => s.Contains("\"not_run\",\"\",\"\",\"\"")), "delay, FN, FP, skipped and sample exclusion");
            File.Delete(store.Photo("next"));
            try { store.Save(b,png); throw new Exception("missing photo falsely confirmed"); }
            catch (FileNotFoundException) { Console.WriteLine("PASS missing photo"); }
        }
        finally { if (Directory.Exists(root)) Directory.Delete(root,true); }
    }
}
