using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading.Tasks;

namespace Yuetu.Inspection
{
    public sealed class PatrolVideoStatus
    {
        public string State, Message, VideoPath;
        public int Progress;
        public bool Busy { get { return State == "queued" || State == "running"; } }
        public string PlaybackPath
        {
            get
            {
                if (string.IsNullOrEmpty(VideoPath)) return null;
                string page = Path.Combine(Path.GetDirectoryName(VideoPath), "index.html");
                return File.Exists(page) ? page : VideoPath;
            }
        }
    }

    // Python owns the queue, status and final MP4. Unity can exit or change scenes
    // without cancelling a render or leaving a child blocked on a redirected pipe.
    public sealed class PatrolVideoRunner
    {
        readonly string project, root, taskId, output, statusPath, videoPath;
        Task<int> launch;
        DateTime previousStatus;

        public PatrolVideoRunner(string projectRoot, string detectionRoot, string id)
        {
            if (!AssessmentCommand.IsIdentifier(id) || !id.StartsWith("T", StringComparison.Ordinal))
                throw new ArgumentException("无效的巡检任务编号", "id");
            project = Path.GetFullPath(projectRoot);
            root = Path.GetFullPath(detectionRoot);
            taskId = id;
            output = Path.Combine(project, "LocalData", "PatrolVideos");
            string folder = Path.Combine(output, id);
            statusPath = Path.Combine(folder, "status.json");
            videoPath = Path.Combine(folder, "inspection_report.mp4");
        }

        public string Arguments
        {
            get
            {
                return "-B -X utf8 -m inspection_video patrol --root " + AssessmentCommand.QuoteArgument(root)
                    + " --task-id " + taskId + " --out " + AssessmentCommand.QuoteArgument(output);
            }
        }

        public bool Start(bool refresh = false)
        {
            var status = ReadStatus();
            if (status.Busy || (!refresh && status.State == "completed")) return false;
            launch = Task.Run(() => {
                if (!File.Exists(Path.Combine(root, "tasks", taskId + ".json")))
                    throw new FileNotFoundException("未找到本次巡检记录");
                string python = AssessmentCommand.ResolvePython(project, Path.DirectorySeparatorChar == '\\');
                if (string.IsNullOrEmpty(python))
                    throw new FileNotFoundException("缺少 Python，请配置 .venv 或 YUETU_PYTHON");
                var info = new ProcessStartInfo(python, Arguments) {
                    WorkingDirectory = project, UseShellExecute = false, CreateNoWindow = true
                };
                previousStatus = File.GetLastWriteTimeUtc(statusPath);
                using (var child = Process.Start(info)) return child.Id;
            });
            return true;
        }

        static bool Alive(int pid)
        {
            if (pid <= 0) return false;
            try { using (var process = Process.GetProcessById(pid)) return !process.HasExited; }
            catch (ArgumentException) { return false; }
            catch (InvalidOperationException) { return false; }
        }

        static PatrolVideoStatus Failed(string reason)
        {
            return new PatrolVideoStatus { State = "failed", Message = reason };
        }

        public PatrolVideoStatus ReadStatus()
        {
            try
            {
                // A refresh or retry must not briefly expose the old completed
                // or failed state before Python has published its first update.
                if (launch != null)
                {
                    var waiting = new PatrolVideoStatus { State = "queued", Message = "正在启动视频生成" };
                    if (!launch.IsCompleted) return waiting;
                    if (launch.IsFaulted) return Failed(launch.Exception.GetBaseException().Message);
                    if (File.GetLastWriteTimeUtc(statusPath) == previousStatus)
                    {
                        if (!Alive(launch.Result))
                            return Failed("视频进程已退出，请检查 Python 和视频依赖");
                        return waiting;
                    }
                    launch = null;
                }
                if (!File.Exists(statusPath)) return new PatrolVideoStatus { State = "missing", Message = "尚未生成" };

                // Allow Python to replace status.json atomically on Windows.
                Dictionary<string, object> doc;
                using (var stream = File.Open(statusPath, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                using (var reader = new StreamReader(stream, Encoding.UTF8))
                    doc = AssessmentJson.Parse(reader.ReadToEnd()) as Dictionary<string, object>;
                object id, phase, message, progress, pid;
                if (doc == null || !doc.TryGetValue("status", out phase) ||
                    (doc.TryGetValue("task_id", out id) && id as string != taskId))
                    return Failed("视频状态与巡检任务不符");

                var result = new PatrolVideoStatus {
                    State = phase as string,
                    Message = doc.TryGetValue("message", out message) ? message as string : "",
                    Progress = doc.TryGetValue("progress", out progress) ?
                        Math.Max(0, Math.Min(100, Convert.ToInt32(progress))) : 0
                };
                if (result.State == "completed")
                {
                    if (!File.Exists(videoPath) || new FileInfo(videoPath).Length == 0)
                        return Failed("视频文件缺失或为空");
                    object avatar;
                    if (doc.TryGetValue("avatar_status", out avatar) && avatar as string == "patrol_atlas")
                        result.Message += " · 使用巡检员口型图集";
                    result.VideoPath = videoPath;
                    result.Progress = 100;
                    return result;
                }
                if (result.Busy && (!doc.TryGetValue("pid", out pid) || Alive(Convert.ToInt32(pid))))
                    return result;
                if (result.State == "failed") return result;
                return Failed(result.Busy ? "视频进程已中断" : "无法识别视频状态");
            }
            catch (Exception e) { return Failed("读取视频状态失败，" + e.Message); }
        }
    }
}
