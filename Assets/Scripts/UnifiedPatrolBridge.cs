using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using UnityEngine;
using Yuetu.Inspection;
using Yuetu.SimulationTime;

/// <summary>
/// Stage-1 unified coordinator connecting:
/// A (CrackLab V3.1 evolution on shared clock + human-only OperatorAnnotations projection + optional FullTunnel),
/// B (Yuetu.Inspection.Archive, ComparisonPanel, and post-hoc Report CSV exports),
/// C (ThreeDayReplay, WallPlacement, InspectionRig, PatrolDetection, PatrolArchive, CrackLength, Announcements).
/// </summary>
public sealed class UnifiedPatrolBridge : MonoBehaviour
{
    public const float CrackLabMileageM = 22f;
    public const float CrackLabHeightM = 3.6f;
    public const float CrackLabPatchM = 1.6f;
    public static readonly DateTime BaseDate = new DateTime(2026, 1, 1);

    ThreeDayReplay replay;
    InspectionRig rig;
    PatrolDetection detector;
    WallPlacement placement;

    // A: CrackLab V3.1 wall evolution on the shared simulation clock.
    public CrackHistoryView CrackLabView { get; private set; }
    public bool CrackLabEnabled { get; private set; }
    public bool ShowAnnotations { get; set; }
    public int LastRenderedAnnotationCount { get; private set; }
    FullTunnelLodBridge fullTunnel;
    double crackDuration = 180.0;
    public int FirstCrackSecond { get; private set; } = -1;

    // B: Yuetu.Inspection local archive, comparison panel, and post-hoc report.
    public Archive InspectionStore { get; private set; }
    public ComparisonPanel ArchiveComparison { get; private set; }
    public bool ViewingArchiveComparison => ArchiveComparison && ArchiveComparison.visible;
    public string LastReportStatus { get; private set; } = "";
    public string LastExportDirectory { get; private set; } = "";
    public IReadOnlyCollection<PatrolTaskRecord> CompletedTasks => completed.Values;
    string storeExperiment;
    double firstCrackHistorySec = -1;
    readonly Dictionary<string, string> archiveIdMap = new Dictionary<string, string>(StringComparer.Ordinal);
    readonly Dictionary<string, PatrolTaskRecord> completed = new Dictionary<string, PatrolTaskRecord>();
    readonly Vector3[] quadCorners = new Vector3[4];

    public string StoreBase => Path.Combine(detector.Root, "Inspection");

    static bool IsUnifiedBatch => Array.IndexOf(Environment.GetCommandLineArgs(), "-checkUnified") >= 0;

    void Awake()
    {
        replay = GetComponent<ThreeDayReplay>();
        rig = GetComponent<InspectionRig>();
        detector = GetComponent<PatrolDetection>();
        placement = GetComponent<WallPlacement>();
        InitCrackLab();
    }

    void InitCrackLab()
    {
        var demo = Resources.Load<TextAsset>("CrackLab/DemoHistory");
        if (!demo) return;
        CrackLabView = CrackHistoryView.Create(transform);
        CrackLabView.Load(demo.text);
        CrackLabView.transform.position =
            SimulationRuntime.ComputeDecalWorldPosition(CrackLabMileageM, CrackLabHeightM) - Vector3.right * 0.255f;
        CrackLabView.transform.rotation = Quaternion.Euler(0, 90, 0);
        CrackLabView.transform.localScale = new Vector3(CrackLabPatchM, CrackLabPatchM, 1f);
        var parsed = CrackHistory.Parse(demo.text);
        double activeSpan = parsed.Count > 0 ? parsed[parsed.Count - 1].Seconds : parsed.Duration;
        crackDuration = activeSpan > 0 ? activeSpan : (parsed.Duration > 0 ? parsed.Duration : 180.0);
        if (parsed.Count > 0)
        {
            firstCrackHistorySec = parsed[0].Seconds;
            FirstCrackSecond = ReplayPlan.FirstVisible(firstCrackHistorySec, crackDuration, replay ? replay.UsesLongCurve : ThreeDayReplay.Long);
        }
        // Default ON in interactive mode and unified integration check; OFF during legacy C05-only batch tests
        // so legacy C05 strict single-stop assertions remain deterministic.
        SetCrackLabEnabled(!Application.isBatchMode || IsUnifiedBatch);
    }

    public void RefreshCrackLabSchedule()
    {
        if (!CrackLabView) return;
        bool longCurve = replay ? replay.UsesLongCurve : ThreeDayReplay.Long;
        if (firstCrackHistorySec >= 0)
            FirstCrackSecond = ReplayPlan.FirstVisible(firstCrackHistorySec, crackDuration, longCurve);
        if (!longCurve)
            CrackLabView.transform.localScale = new Vector3(CrackLabPatchM, CrackLabPatchM, 1f);
        if (CrackLabEnabled && replay) SyncTime(replay.Seconds);
    }

    public void SetCrackLabEnabled(bool enabled)
    {
        CrackLabEnabled = enabled;
        if (!CrackLabView) return;
        CrackLabView.gameObject.SetActive(enabled);
        if (enabled && replay) SyncTime(replay.Seconds);
    }

    public void ToggleFullTunnel()
    {
        if (fullTunnel)
        {
            Destroy(fullTunnel.gameObject);
            fullTunnel = null;
            return;
        }
        fullTunnel = new GameObject("Full Tunnel LOD (A)").AddComponent<FullTunnelLodBridge>();
        fullTunnel.DockRight = true;
    }

    public bool FullTunnelActive => fullTunnel != null;

    public void SyncTime(double simulationSeconds)
    {
        if (!CrackLabView || !CrackLabEnabled) return;
        bool longCurve = replay ? replay.UsesLongCurve : ThreeDayReplay.Long;
        double progress = ReplayPlan.CrackProgress(simulationSeconds, longCurve);
        if (longCurve)
        {
            float p = (float)progress;
            float size = CrackLabPatchM * (1 + .10f * (p - .34f));
            CrackLabView.transform.localScale = new Vector3(size, size, 1);
        }
        else
        {
            CrackLabView.transform.localScale = new Vector3(CrackLabPatchM, CrackLabPatchM, 1);
        }
        CrackLabView.FollowClock(progress * crackDuration);
    }

    public static string VirtualDay(int dayNumber)
    {
        int clamped = Math.Max(1, dayNumber);
        return BaseDate.AddDays(clamped - 1).ToString("yyyy-MM-dd");
    }

    static string SanitizeKey(string raw, string fallback)
    {
        string clean = Regex.Replace(raw ?? "", @"[^A-Za-z0-9_-]", "_");
        if (string.IsNullOrEmpty(clean)) clean = fallback;
        return clean.Length > 80 ? clean.Substring(0, 80) : clean;
    }

    public Archive EnsureStore(string experimentKey)
    {
        string safeExp = SanitizeKey(experimentKey, "exp");
        if (InspectionStore != null && storeExperiment == safeExp &&
            InspectionStore.Root.StartsWith(StoreBase, StringComparison.OrdinalIgnoreCase))
            return InspectionStore;
        storeExperiment = safeExp;
        completed.Clear();
        string tasks=Path.Combine(detector.Root,"tasks");
        if(Directory.Exists(tasks))
        foreach(string path in Directory.GetFiles(tasks,"T*.json"))
        {
            try
            {
                var entry=JsonUtility.FromJson<PatrolTaskRecord>(File.ReadAllText(path));
                if(entry!=null && entry.experiment==experimentKey && entry.day>=2 &&
                   entry.taskId==Path.GetFileNameWithoutExtension(path)) completed[entry.taskId]=entry;
            }
            catch(ArgumentException e){ Debug.LogWarning("Invalid task "+path+" "+e.Message); }
        }
        archiveIdMap.Clear();
        InspectionStore = new Archive(StoreBase, safeExp);
        // Rebuild C-archive -> B-archive mapping from any previously committed rows.
        foreach (var existing in InspectionStore.All())
        {
            if (string.IsNullOrEmpty(existing.archive)) continue;
            string cKey = PatrolArchive.Group(existing.category) == "water" ? "W-" + existing.id : "C-" + existing.id;
            if (!archiveIdMap.ContainsKey(cKey)) archiveIdMap[cKey] = existing.archive;
        }
        return InspectionStore;
    }

    public void ResetSession(string experimentKey)
    {
        LastReportStatus = "";
        CloseArchiveComparison();
        EnsureStore(experimentKey);
    }

    /// <summary>
    /// Synchronously mirrors committed C06/C07 observations + PNGs into B's Yuetu.Inspection.Archive.
    /// Any I/O or validation failure propagates to PatrolDetection.CommitEvidence so retry/hold rules apply.
    /// </summary>
    public void SyncStop(PatrolDetection.StopRecord record, PatrolArchive.Batch batch, string folder, string taskId)
    {
        if (record == null || !record.automatic || batch == null || batch.rows.Count == 0) return;
        var store = EnsureStore(record.experiment);
        string safeTask = SanitizeKey(string.IsNullOrEmpty(taskId) ? "day" + record.day : taskId, "task");
        double stoppedSec = record.savedAt > record.stationaryAt ? Math.Round(record.savedAt - record.stationaryAt, 3) : 0.0;

        foreach (var row in batch.rows)
        {
            string photoPath = Path.Combine(folder, row.photo);
            byte[] png = File.ReadAllBytes(photoPath);
            string cam = row.channel == 0 ? "front" : row.channel == 1 ? "left" : "right";
            Decision decision = Decision.Review;
            string bArchive = null;
            if ((row.decision == "matched" || row.decision == "manual") && !string.IsNullOrEmpty(row.archive) &&
                archiveIdMap.TryGetValue(row.archive, out var existingBArchive))
            {
                decision = Decision.Matched;
                bArchive = existingBArchive;
            }
            else if (row.decision == "new" ||
                ((row.decision == "matched" || row.decision == "manual") && !string.IsNullOrEmpty(row.archive)))
            {
                decision = Decision.New;
            }

            double? lengthMm = null;
            string coverage = row.wall + "-" + cam;
            string missingReason = null;
            if (row.label == "crack")
            {
                if (row.length != null && row.length.millimetres > 0)
                {
                    lengthMm = Math.Round(row.length.millimetres, 1);
                    if (row.length.status == "partial") coverage = row.wall + "-" + cam + "-partial";
                    missingReason = row.length.reason;
                }
                else
                {
                    missingReason = row.length != null && !string.IsNullOrEmpty(row.length.reason)
                        ? row.length.reason : "未测量";
                }
            }

            var bObs = new Yuetu.Inspection.Observation
            {
                id = SanitizeKey(row.observation, "obs"),
                task = safeTask,
                day = VirtualDay(row.day),
                frame = "F" + row.frame,
                camera = cam,
                category = row.label,
                archive = bArchive,
                decision = decision,
                source = Source.Inference,
                capturedSec = Math.Max(0.0, row.seconds),
                stoppedSec = stoppedSec,
                xM = Math.Round(row.point.x, 4),
                yM = Math.Round(row.point.y, 4),
                zM = Math.Round(row.point.z, 4),
                confidence = Math.Round(row.confidence, 4),
                lengthMm = lengthMm,
                coverage = coverage,
                missingReason = missingReason
            };

            var saved = SaveEvidence(store,bObs,png);
            if (!string.IsNullOrEmpty(row.archive) && !string.IsNullOrEmpty(saved.archive))
                archiveIdMap[row.archive] = saved.archive;
        }
    }

    // B deduplicates by archive/day. Keep a second task's different observation
    // as review evidence instead of silently attributing the earlier task's ID.
    public static Yuetu.Inspection.Observation SaveEvidence(Archive store,Yuetu.Inspection.Observation row,byte[] png)
    {
        var saved=store.Save(row,png);
        if(saved.id==row.id) return saved;
        row.decision=Decision.Review;
        row.archive=null;
        return store.Save(row,png);
    }

    public void RecordTaskCompleted(PatrolTaskRecord task)
    {
        if (task == null) return;
        EnsureStore(task.experiment);
        completed[task.taskId]=task;
        ExportInspectionReports();
    }

    /// <summary>
    /// Post-hoc evaluation only (never supplies ground truth to AI).
    /// Produces B's observations.csv, evaluation.csv, and summary.csv.
    /// </summary>
    public string ExportInspectionReports(string experimentKey=null)
    {
        var store = EnsureStore(experimentKey ?? (placement ? placement.PatrolKey : "draft"));
        var savedRows = store.All().Where(r => r.source == Source.Inference).ToList();
        var opportunities = new List<Opportunity>();

        // Day 1 is evolution-only (not inspected).
        opportunities.Add(new Opportunity
        {
            task = "day1-not-run",
            day = VirtualDay(1),
            target = (replay && replay.Month != null) || RandomMonth.Active ? "random-baseline" : "C001",
            executed = false,
            source = Source.Inference,
            onsetSec = 0
        });

        foreach (var entry in completed.Values.OrderBy(t=>t.day).ThenBy(t=>t.taskId))
        {
            int day=entry.day;
            string dayStr = VirtualDay(day);
            string taskId = entry.taskId;
            var dayObs = savedRows.Where(r => r.task == taskId && r.day == dayStr).ToList();
            var used = new HashSet<string>(StringComparer.Ordinal);

            void AddTarget(string targetId, string category, float zMetres, double onsetSec, RandomMonth.Site site=null)
            {
                var match = dayObs.FirstOrDefault(o =>
                    !used.Contains(o.id) &&
                    PatrolArchive.Group(o.category) == category &&
                    o.zM.HasValue && Math.Abs(o.zM.Value - zMetres) <= (site==null?1.5:.5) &&
                    (site==null || (o.xM.HasValue && o.yM.HasValue &&
                        (site.wall=="crown"?o.yM.Value>9:site.wall=="left"?o.xM.Value<0:o.xM.Value>0) &&
                        Math.Abs(o.yM.Value-site.height)<site.size*.5+.15)) &&
                    o.capturedSec >= onsetSec);
                if (match != null) used.Add(match.id);
                opportunities.Add(new Opportunity
                {
                    task = taskId,
                    day = dayStr,
                    target = targetId,
                    observation = match?.id,
                    executed = true,
                    source = Source.Inference,
                    onsetSec = onsetSec
                });
            }

            if(replay.Month!=null)
            {
                var seenIds = new HashSet<string>(StringComparer.Ordinal);
                foreach(var site in replay.Month.sites)
                {
                    seenIds.Add(site.id);
                    if(site.FirstVisible<=(day-1)*ReplayGrowth.Day)
                        AddTarget(site.id,site.category,site.z,site.FirstVisible,site);
                }
                if (placement && placement.Locked && placement.PatrolKey == entry.experiment)
                {
                    foreach (var item in placement.Items)
                    {
                        if (seenIds.Contains(item.id)) continue;
                        void ManualCoexist(string id, bool wet, ReplayGrowth.Key[] track)
                        {
                            if (track == null || track.Length == 0 || track[0].second > (day - 1) * ReplayGrowth.Day) return;
                            var target = new RandomMonth.Site
                            {
                                wall = item.wall == "左墙" ? "left" : item.wall == "顶部" ? "crown" : "right",
                                height = item.position.y,
                                size = wet ? .75f : 1f
                            };
                            AddTarget(id, wet ? "water" : "crack", item.metres, track[0].second, target);
                        }
                        ManualCoexist(item.id, item.type == "渗水", item.growth);
                        ManualCoexist(item.id + "-wet", true, item.seepage);
                    }
                }
                continue;
            }
            // Include locked manual sites only in their own experiment, never in detector inputs.
            if(placement && placement.Locked && placement.PatrolKey==entry.experiment)
            foreach(var item in placement.Items)
            {
                void Manual(string id,bool wet,ReplayGrowth.Key[] track)
                {
                    if(track==null || track.Length==0 || track[0].second>(day-1)*ReplayGrowth.Day) return;
                    var target=new RandomMonth.Site {wall=item.wall=="左墙"?"left":item.wall=="顶部"?"crown":"right",
                        height=item.position.y,size=wet?.75f:1f};
                    AddTarget(id,wet?"water":"crack",item.metres,track[0].second,target);
                }
                Manual(item.id,item.type=="渗水",item.growth);
                Manual(item.id+"-wet",true,item.seepage);
            }
            // Built-in three-day fixture ground truth (post-hoc audit only).
            AddTarget("C001", "crack", 16f, 0);
            if (replay.FixedCrackCoupled && replay.FixedCrackSeepage != null && replay.FixedCrackSeepage.Length > 0 &&
                replay.FixedCrackSeepage[0].second <= (day - 1) * ReplayGrowth.Day)
                AddTarget("C001-wet", "water", 16f, replay.FixedCrackSeepage[0].second);
            if (replay.FixedWater != null && replay.FixedWater.Length > 0 &&
                replay.FixedWater[0].second <= (day - 1) * ReplayGrowth.Day)
                AddTarget("W001", "water", 30f, replay.FixedWater[0].second);

            if (entry.targetsRecorded ? entry.crackLabVisible :
                CrackLabEnabled && CrackLabView && CrackLabView.DisplayedEdges > 0)
                AddTarget("CL-001", "crack", CrackLabMileageM, 0);
        }

        Report.Export(store, opportunities, includeUnfinished:true);
        LastExportDirectory = store.Root;
        LastReportStatus = "已导出 B 核验 CSV（observations / evaluation / summary）";
        return store.Root;
    }

    public void OpenArchiveComparison()
    {
        if (detector.Saving) return;
        replay.Pause();
        var store = EnsureStore(placement ? placement.PatrolKey : "draft");
        if (!ArchiveComparison)
        {
            ArchiveComparison = gameObject.AddComponent<ComparisonPanel>();
            ArchiveComparison.visible = false;
        }
        var all = store.All().Where(r => r.source == Source.Inference && !string.IsNullOrEmpty(r.archive)).ToList();
        var grouped = all.GroupBy(r => r.archive)
            .OrderByDescending(g => g.Select(r => r.day).Distinct().Count())
            .ThenByDescending(g => g.Max(r => r.capturedSec))
            .Select(g=>g.First()).ToArray();

        int total = replay ? Math.Max(1, replay.TotalDays) : 3;
        ArchiveComparison.basePath = StoreBase;
        ArchiveComparison.labelFont = replay.labelFont;
        ArchiveComparison.experiment = storeExperiment;
        ArchiveComparison.source = Source.Inference;
        ArchiveComparison.archive = grouped.Length>0 ? grouped[0].archive : "A-none";
        ArchiveComparison.earlier = VirtualDay(Math.Min(2, total));
        ArchiveComparison.later = VirtualDay(Math.Max(Math.Min(3, total), Math.Min(2, total) + (total >= 2 ? 0 : 0)));
        if (total == 2) { ArchiveComparison.earlier = VirtualDay(1); ArchiveComparison.later = VirtualDay(2); }
        else if (total >= 3) { ArchiveComparison.earlier = VirtualDay(2); ArchiveComparison.later = VirtualDay(3); }
        ArchiveComparison.completedDays = completed.Values.Select(t=>t.day).Distinct().OrderBy(d=>d).Select(VirtualDay).ToArray();
        ArchiveComparison.SetChoices(grouped);
        ArchiveComparison.onClose = CloseArchiveComparison;
        ArchiveComparison.visible = true;
        ArchiveComparison.Refresh();
    }

    public void CloseArchiveComparison()
    {
        if (ArchiveComparison) ArchiveComparison.visible = false;
    }

    /// <summary>
    /// Human-only operator annotation overlay using A's OperatorAnnotations.TryProject.
    /// Drawn solely in OnGUI on Display 1; camera RenderTextures used by YOLO stay 100% clean.
    /// </summary>
    public void DrawOperatorOverlay(Camera activeCamera, Rect? target=null)
    {
        LastRenderedAnnotationCount = 0;
        if (!ShowAnnotations || !activeCamera || Event.current.type != EventType.Repaint) return;
        overlayRect=target ?? new Rect(0,0,Screen.width,Screen.height);
        if(replay.Month!=null)
        {
            foreach(var s in replay.Month.sites)
                if(s.surface.enabled) DrawRendererAnnotation(activeCamera,s.surface,$"{s.id} · {s.category} · {s.z:F1} m",Color.yellow);
            return;
        }
        DrawRendererAnnotation(activeCamera, replay.crack, "裂缝 · C001 · 16 m", new Color(1f, 0.81f, 0.30f));
        if (replay.FixedCrackCoupled && replay.FixedCrackDamp && replay.FixedCrackDamp.enabled)
            DrawRendererAnnotation(activeCamera, replay.FixedCrackDamp, "联动渗水 · C001-wet · 16 m", new Color(0.34f, 0.87f, 1f));
        DrawRendererAnnotation(activeCamera, replay.water, "渗水 · W001 · 30 m", new Color(0.34f, 0.87f, 1f));
        if (CrackLabEnabled && CrackLabView)
        {
            var mr = CrackLabView.GetComponent<MeshRenderer>();
            if (mr && mr.enabled)
                DrawRendererAnnotation(activeCamera, mr, $"CrackLab · CL-001 · {CrackLabMileageM:0.#} m", new Color(1f, 0.56f, 0.25f));
        }
    }

    Rect overlayRect;
    void DrawRendererAnnotation(Camera cam, Renderer rend, string label, Color color)
    {
        if (!rend || !rend.enabled || !rend.gameObject.activeInHierarchy) return;
        var mf = rend.GetComponent<MeshFilter>();
        if (!mf || !mf.sharedMesh) return;
        var b = mf.sharedMesh.bounds;
        var tr = mf.transform;
        quadCorners[0] = tr.TransformPoint(b.min.x, b.min.y, b.center.z);
        quadCorners[1] = tr.TransformPoint(b.max.x, b.min.y, b.center.z);
        quadCorners[2] = tr.TransformPoint(b.max.x, b.max.y, b.center.z);
        quadCorners[3] = tr.TransformPoint(b.min.x, b.max.y, b.center.z);
        if (!OperatorAnnotations.TryProject(cam, quadCorners, new Rect(0, 0, 1, 1), out Rect box)) return;

        float x = overlayRect.x + box.xMin * overlayRect.width;
        float y = overlayRect.y + (1f - box.yMax) * overlayRect.height;
        float w = box.width * overlayRect.width;
        float h = box.height * overlayRect.height;
        var prev = GUI.color;
        GUI.color = color;
        GUI.DrawTexture(new Rect(x, y, w, 2), Texture2D.whiteTexture);
        GUI.DrawTexture(new Rect(x, y + h - 2, w, 2), Texture2D.whiteTexture);
        GUI.DrawTexture(new Rect(x, y, 2, h), Texture2D.whiteTexture);
        GUI.DrawTexture(new Rect(x + w - 2, y, 2, h), Texture2D.whiteTexture);
        GUI.color = new Color(0.05f, 0.08f, 0.10f, 0.88f);
        float labelY = y >= 24 ? y - 22 : y + 2;
        GUI.DrawTexture(new Rect(x, labelY, Mathf.Max(140, w), 22), Texture2D.whiteTexture);
        GUI.color = color;
        GUI.Label(new Rect(x + 4, labelY, Mathf.Max(220, w), 22), label);
        GUI.color = prev;
        LastRenderedAnnotationCount++;
    }
}
