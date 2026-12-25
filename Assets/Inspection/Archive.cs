using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.Serialization.Json;
using System.Text.RegularExpressions;

namespace Yuetu.Inspection
{
    public enum Decision { Review, New, Matched }
    public enum Source { Sample, Inference }

    public class Observation
    {
        public string id, task, day, frame, camera, category, archive;
        public Decision decision;
        public Source source;
        public double capturedSec, stoppedSec;
        public double? xM, yM, zM, confidence;
        public double? lengthMm, widthMm, areaCm2;
        public string coverage, missingReason;
    }

    // Supplied after inspection. One row per expected target and task.
    public class Opportunity
    {
        public string task, day, target, observation;
        public bool executed;
        public Source source;
        public double onsetSec;
        public double? lengthMm, widthMm, areaCm2;
    }

    public sealed class Archive
    {
        public readonly string Root;
        private static readonly object Gate = new object();

        static string Key(string value)
        {
            if (!Regex.IsMatch(value ?? "", @"\A[A-Za-z0-9_-]{1,80}\z"))
                throw new ArgumentException("Invalid identifier: " + value);
            return value;
        }

        internal static void CheckDay(string day)
        {
            DateTime.ParseExact(day, "yyyy-MM-dd", CultureInfo.InvariantCulture);
        }

        public Archive(string basePath, string experiment)
        {
            Root = Path.Combine(basePath, "exp-" + Key(experiment));
            Directory.CreateDirectory(Root);
        }

        string Folder(string id) { return Path.Combine(Root, "obs-" + Key(id)); }
        public string Photo(string id) { return Path.Combine(Folder(id), "photo.png"); }

        static Observation Read(string folder)
        {
            using (var file = File.OpenRead(Path.Combine(folder, "record.json")))
                return (Observation)new DataContractJsonSerializer(typeof(Observation)).ReadObject(file);
        }

        public List<Observation> All()
        {
            return Directory.GetDirectories(Root, "obs-*").Select(Read)
                .OrderBy(r => r.capturedSec).ThenBy(r => r.id).ToList();
        }

        public List<Observation> Candidates(string category, double beforeSec, Source source)
        {
            return All().Where(r => r.source == source && r.category == category &&
                r.capturedSec < beforeSec && r.decision != Decision.Review)
                .GroupBy(r => r.archive).Select(g => g.Last()).ToList();
        }

        public Observation Save(Observation row, byte[] png)
        {
            lock (Gate)
            {
                var destination = Folder(row.id);
                Key(row.task);
                CheckDay(row.day);
                if (string.IsNullOrWhiteSpace(row.category) || string.IsNullOrWhiteSpace(row.camera) ||
                    string.IsNullOrWhiteSpace(row.frame) || !(row.capturedSec >= 0) ||
                    !(row.stoppedSec >= 0) || !Enum.IsDefined(typeof(Source), row.source))
                    throw new ArgumentException("Incomplete observation");

                if (Directory.Exists(destination))
                {
                    var prior = Read(destination);
                    if (prior.id != row.id || prior.task != row.task || prior.day != row.day ||
                        prior.category != row.category || prior.source != row.source ||
                        prior.frame != row.frame || prior.camera != row.camera)
                        throw new InvalidOperationException("Observation ID conflict");
                    return Confirm(prior);
                }

                if (row.decision == Decision.Matched)
                {
                    Key(row.archive);
                    var history = All().Where(r => r.archive == row.archive && r.source == row.source &&
                        r.category == row.category && r.decision != Decision.Review).ToList();
                    var today = history.FirstOrDefault(r => r.day == row.day);
                    if (today != null) return Confirm(today);
                    if (!history.Any(r => r.capturedSec < row.capturedSec))
                        throw new ArgumentException("No matching history");
                }
                else if (row.decision == Decision.New) row.archive = "A-" + row.id;
                else if (row.decision == Decision.Review) row.archive = null;
                else throw new ArgumentException("Unknown decision");

                if (png == null || png.Length < 45 ||
                    !png.Take(8).SequenceEqual(new byte[] {137,80,78,71,13,10,26,10}) ||
                    !png.Skip(png.Length - 8).SequenceEqual(new byte[] {73,69,78,68,174,66,96,130}))
                    throw new InvalidDataException("Expected PNG photo");

                // Publish both files with one same-volume directory rename.
                string pending = Path.Combine(Root, ".pending-" + Guid.NewGuid().ToString("N"));
                Directory.CreateDirectory(pending);
                try
                {
                    File.WriteAllBytes(Path.Combine(pending, "photo.png"), png);
                    using (var file = File.Create(Path.Combine(pending, "record.json")))
                        new DataContractJsonSerializer(typeof(Observation)).WriteObject(file, row);
                    var saved = Read(pending);
                    Directory.Move(pending, destination);
                    return Confirm(saved);
                }
                finally
                {
                    if (Directory.Exists(pending)) Directory.Delete(pending, true);
                }
            }
        }

        Observation Confirm(Observation row)
        {
            if (new FileInfo(Photo(row.id)).Length == 0) throw new IOException("Missing photo");
            return row;
        }
    }
}
