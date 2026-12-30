using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

namespace Yuetu.Inspection
{
    // Only report fields shown in the review panel are eligible for narration.
    public static class AssessmentSpeech
    {
        public const int Rate = 22050;

        public static string Script(AssessmentResult result, string category)
        {
            if (result == null || !result.Success) return "";
            string kind;
            switch ((category ?? "").ToLowerInvariant())
            {
                case "crack": case "裂缝": kind = "裂缝"; break;
                case "seepage": case "water": case "leak": case "leakage":
                case "渗水": case "漏水": case "渗漏": kind = "渗漏"; break;
                default: kind = "病害"; break;
            }
            var lines = new List<string>();
            if (result.Status == "partial") lines.Add("关于这处" + kind + "，目前的证据还不够充分");
            else if (result.Status == "needs_review") lines.Add("请注意，这次" + kind + "研判需要人工复核");
            else if (result.Status == "complete") lines.Add("这次" + kind + "研判已经完成");
            else return "";

            string summary = Speakable(result.Summary);
            string reason = Speakable(result.Reason);
            if (summary.Length == 0 && reason.Length == 0) return "";
            if (reason.Length > 0 && reason != summary) lines.Add(reason);
            if (summary.Length > 0) lines.Add(summary);
            foreach (string item in result.ReviewActions)
            {
                string action = Speakable(item);
                if (action.Length == 0) continue;
                if (action == "补拍完整的病害区域后再比较")
                    action = "先把这处" + kind + "拍完整，再做对比";
                lines.Add(action.StartsWith("建议") ? action : "建议" + action);
                break;
            }
            return string.Join("。", lines.ToArray()) + "。";
        }

        static string Speakable(string s)
        {
            // Skip technical diagnostics entirely; never truncate away a trend caveat.
            if (string.IsNullOrWhiteSpace(s) || s.Length > 320) return "";
            // Only expand known report phrases. A remaining slash may be a path or URL.
            s = s.Replace("（null/unknown）", "").Replace("未知/未记录", "未知或未记录")
                .Replace("未执行/失败/状态未知", "未执行、失败或状态未知")
                .Replace("任务状态为 queued/running", "任务正在排队或执行中")
                .Replace("任务状态为 failed", "任务执行失败")
                .Replace("覆盖不完整（partial）", "覆盖不完整")
                .Replace("存在断段/遮挡", "存在断段或遮挡")
                .Replace("已配置容差/标定条件", "已配置容差和标定条件")
                .Replace("误差阈值/夹具比较条件未配置", "未配置误差阈值或测试样例的比较条件");
            if (Regex.IsMatch(s, @"[\\/@]|(?i:api[_-]?key|bearer|token|secret|traceback|exception|stack\s*trace)")) return "";
            string t = s.Trim().TrimEnd('。','；','，','.')
                .Replace("基准日与复查日覆盖标记不一致，仅可查看原始记录值", "两次拍摄时，标注的覆盖范围不同")
                .Replace("在完整覆盖条件下复拍，partial 观测不用于确定变化", "补拍完整的病害区域后再比较")
                .Replace("（仅原始差值，不可比，不判趋势）", "。但两次观测不可比，不能据此判断变化趋势")
                .Replace("（仅原始差值，未配置容差，不判趋势）", "。由于未配置测量容差，不能据此判断变化趋势")
                .Replace("本报告为 P1 离线确定性简报", "本报告由本地规则生成")
                .Replace("人工复核未归入档案的 review 观测", "先由人工核对尚未归档的观测")
                .Replace("未归入档案的 review 观测", "尚未归档的观测")
                .Replace("如条件允许，补充记录宽度等补充测量", "在条件允许时，补测并记录宽度等数据")
                .Replace("未记录保持 null", "未记录的字段留空")
                .Replace("仅测试夹具配置容差", "此判断仅适用于测试样例设置的容差")
                .Replace("（", "，").Replace("）", "")
                .Replace("→", "到").Replace("mm", "毫米").Replace("cm²", "平方厘米")
                .Replace("cm2", "平方厘米").Replace("partial", "部分覆盖")
                .Replace("FMEA", "失效模式分析");
            // Translate only known assessment fields. An unknown code must never
            // silently disappear from a limitation or a recommendation.
            t = Regex.Replace(t, @"^(length|width|area)\s*(?=仅能显示原始差值)", m =>
                m.Groups[1].Value == "length" ? "长度" : m.Groups[1].Value == "width" ? "宽度" : "面积");
            t = t.Replace("仅能显示原始差值：误差容差、标定与夹具比较条件未配置",
                "只能显示原始差值。目前还没有配置测量容差、标定与夹具比较条件");
            if (t.StartsWith("档案关联检查未通过"))
            {
                t = t.Replace("archive_mismatch", "档案不一致").Replace("category_mismatch", "病害类别不一致")
                    .Replace("wall_mismatch", "墙面不一致").Replace("camera_mismatch", "相机不一致")
                    .Replace("position_conflict", "位置冲突");
                t = Regex.Replace(t, @"multiple_observations_(\d{4})-(\d{2})-(\d{2})", "$1年$2月$3日有多条观测");
            }
            if (t.StartsWith("相机状态为"))
                t = t.Replace("degraded", "性能下降").Replace("unavailable", "不可用")
                    .Replace("not_ready", "尚未就绪").Replace("failed", "故障").Replace("unknown", "未知");
            t = Regex.Replace(t, @"^长\s+", "可见长度");
            t = Regex.Replace(t, @"^宽\s+", "宽度");
            t = Regex.Replace(t, @"^(可见长度|宽度|面积)\s*(?=[+\-0-9])", "$1的原始差值是");
            t = Regex.Replace(t, @"(?<!\d)([+-])(?=\d)", m => m.Value == "+" ? "正" : "负");
            return Regex.Replace(t, @"\s+", "").TrimEnd('，');
        }

        // The 1280 x 640 patrol atlas is the only portrait in either player.
        static readonly byte[] AtlasHeader = {
            137,80,78,71,13,10,26,10, 0,0,0,13,73,72,68,82, 0,0,5,0, 0,0,2,128
        };

        internal static byte[] ReadPatrolAtlas(string project)
        {
            return ReadAtlas(Path.Combine(project, "LocalData", "AssessmentAvatar", "xiaoyou-patrol.png"))
                ?? ReadAtlas(Path.Combine(project, "tools", "avatar", "runtime", "xiaoyou-patrol.png"));
        }

        static byte[] ReadAtlas(string path)
        {
            if (!File.Exists(path)) return null;
            try
            {
                using (var file = File.OpenRead(path))
                using (var reader = new BinaryReader(file))
                {
                    if (file.Length < 57 || file.Length > 5 * 1024 * 1024) return null;
                    byte[] png = reader.ReadBytes((int)file.Length);
                    if (png.Length != file.Length) return null;
                    for (int i = 0; i < AtlasHeader.Length; i++)
                        if (png[i] != AtlasHeader[i]) return null;
                    return png;
                }
            }
            catch (IOException) { return null; }
            catch (UnauthorizedAccessException) { return null; }
        }

        // Paths are relative to LocalData/VoicePreview. A local import remains optional.
        static string RendererUrl(string project)
        {
            string tools = Path.Combine(project, "tools", "avatar");
            if (!File.Exists(Path.Combine(tools, "patrol-uniform.js"))
                || !File.Exists(Path.Combine(tools, "xiaoyou-player.js"))) return null;
            if (File.Exists(Path.Combine(project, "LocalData", "AssessmentAvatar", "xiaoyou.js")))
                return "../AssessmentAvatar/xiaoyou.js";
            return File.Exists(Path.Combine(tools, "runtime", "xiaoyou.js"))
                ? "../../tools/avatar/runtime/xiaoyou.js" : null;
        }

        internal static bool HasPatrolRenderer(string project)
        {
            return RendererUrl(project) != null;
        }

        public sealed class Recording
        {
            public readonly string Text;
            public readonly byte[] Wave;
            public readonly float[] Samples;
            public readonly string Voice;

            public Recording(string text, byte[] wav) : this(text, wav, "system") { }

            internal Recording(string text, byte[] wav, string voice)
            {
                Voice = voice;
                Text = text;
                Wave = wav;
                Samples = Decode(wav);
                if (!Array.Exists(Samples, value => Math.Abs(value) > .008f))
                    throw new InvalidDataException("Silent speech recording");
            }

            // Only write a page on an explicit browser preview request. Keep the sample
            // separate from real inspection data. Both use the exact audio heard in Unity.
            public string SavePage(string project, bool demo)
            {
                string tools = Path.Combine(project, "tools", "avatar");
                string folder = Path.Combine(project, "LocalData", "VoicePreview");
                Directory.CreateDirectory(folder);
                string output = Path.Combine(folder, demo ? "index.html" : "current.html");
                byte[] portrait = ReadPatrolAtlas(project);
                string renderer = portrait == null ? null : RendererUrl(project);
                var frames = new StringBuilder();
                for (int i = 0; i < Samples.Length; i += Rate / 25)
                    frames.Append((char)('0' + Mouth(Samples, i)));

                int first = Text.IndexOf('。');
                string title = first <= 0 ? "病害研判汇报" : Text.Substring(0, first);
                string body = first <= 0 ? Text : Text.Substring(first + 1);
                string page = File.ReadAllText(Path.Combine(tools, "preview.html"))
                    .Replace("PAGE_CONTEXT", demo ? "模拟档案" : "当前档案")
                    .Replace("PORTRAIT_MODE", portrait == null ? "voice-only" : "patrol")
                    .Replace("AVATAR_CREDIT", portrait == null ? "中文语音汇报" : "地铁巡检员小优 · 模型作者 2b")
                    .Replace("LOCAL_RENDERER", renderer != null ?
                        "<script src=\"" + renderer + "\"></script><script>" +
                        File.ReadAllText(Path.Combine(tools, "patrol-uniform.js")) + "\n" +
                        File.ReadAllText(Path.Combine(tools, "xiaoyou-player.js")) + "</script>" : "")
                    .Replace("MOUTH_FRAMES", frames.ToString())
                    .Replace("SPEECH_TITLE", System.Net.WebUtility.HtmlEncode(title))
                    .Replace("SPEECH_TEXT", System.Net.WebUtility.HtmlEncode(body))
                    .Replace("AVATAR_IMAGE", portrait == null ? "none" :
                        "url(data:image/png;base64," + Convert.ToBase64String(portrait) + ")")
                    .Replace("AUDIO_DATA", Convert.ToBase64String(Wave));
                File.WriteAllText(output, page, new UTF8Encoding(false));
                return output;
            }
        }

        static string VoiceModel(string project)
        {
            return Path.Combine(project, "LocalData", "AssessmentVoice", "kokoro-int8-multi-lang-v1_1");
        }

        public static bool HasNeuralVoice(string project)
        {
            string folder = VoiceModel(project);
            return File.Exists(Path.Combine(project, "tools", "assessment_voice.py")) &&
                File.Exists(Path.Combine(folder, "model.int8.onnx")) && File.Exists(Path.Combine(folder, "voices.bin")) &&
                File.Exists(Path.Combine(folder, "tokens.txt")) && File.Exists(Path.Combine(folder, "lexicon-zh.txt"));
        }

        public static string PreferredVoice()
        {
            string value = Environment.GetEnvironmentVariable("YUETU_VOICE");
            return value == "steady" || value == "system" ? value : "warm";
        }

        public static Recording Synthesize(string project, string script, CancellationToken cancel)
        {
            return Synthesize(project, script, PreferredVoice(), cancel);
        }

        // Run off the Unity main thread. Start the selected engine directly so Stop can
        // cancel it without leaving a child process rendering a previous assessment.
        public static Recording Synthesize(string project, string script, string voice, CancellationToken cancel)
        {
            if (string.IsNullOrWhiteSpace(script)) throw new ArgumentException("Empty assessment");
            string dir = Path.Combine(Path.GetTempPath(), "Yuetu-voice-" + Guid.NewGuid().ToString("N"));
            string input = Path.Combine(dir, "text.txt");
            string output = Path.Combine(dir, "voice.wav");
            cancel.ThrowIfCancellationRequested();
            Directory.CreateDirectory(dir);
            try
            {
                File.WriteAllText(input, script, new UTF8Encoding(false));
                if ((voice == "warm" || voice == "steady") && HasNeuralVoice(project))
                {
                    string python = AssessmentCommand.ResolvePython(project, true);
                    if (!string.IsNullOrEmpty(python))
                    {
                        var neural = new ProcessStartInfo {
                            FileName = python,
                            Arguments = "-B -X utf8 " + AssessmentCommand.QuoteArgument(
                                Path.Combine(project, "tools", "assessment_voice.py")) + " " +
                                AssessmentCommand.QuoteArgument(input) + " " +
                                AssessmentCommand.QuoteArgument(output) + " --voice " + voice,
                            UseShellExecute = false, CreateNoWindow = true
                        };
                        try { return Render(neural, script, output, voice, cancel); }
                        catch (Exception e)
                        {
                            if (!(e is IOException || e is TimeoutException || e is InvalidDataException ||
                                e is System.ComponentModel.Win32Exception)) throw;
                            // A missing dependency or unsupported text must not lose the report.
                            cancel.ThrowIfCancellationRequested();
                            File.Delete(output);
                        }
                    }
                }
                string helper = Path.Combine(project, "tools", "assessment_voice.ps1");
                var start = new ProcessStartInfo {
                    FileName = Path.Combine(Environment.SystemDirectory, "WindowsPowerShell", "v1.0", "powershell.exe"),
                    Arguments = "-NoProfile -NonInteractive -File " + AssessmentCommand.QuoteArgument(helper)
                        + " -InputPath " + AssessmentCommand.QuoteArgument(input)
                        + " -OutputPath " + AssessmentCommand.QuoteArgument(output),
                    UseShellExecute = false, CreateNoWindow = true
                };
                return Render(start, script, output, "system", cancel);
            }
            finally
            {
                try { File.Delete(input); File.Delete(output); Directory.Delete(dir); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
            }
        }

        static Recording Render(ProcessStartInfo start, string script, string output, string voice, CancellationToken cancel)
        {
            cancel.ThrowIfCancellationRequested();
            using (var process = Process.Start(start))
            {
                var timer = Stopwatch.StartNew();
                while (!process.WaitForExit(80))
                {
                    if (!cancel.IsCancellationRequested && timer.Elapsed.TotalSeconds < 30) continue;
                    if (!process.HasExited) process.Kill();
                    process.WaitForExit(1500);
                    cancel.ThrowIfCancellationRequested();
                    throw new TimeoutException("Voice synthesis timed out");
                }
                cancel.ThrowIfCancellationRequested();
                if (process.ExitCode != 0) throw new IOException("No Chinese speech output");
            }
            return new Recording(script, File.ReadAllBytes(output), voice);
        }

        public static float[] Decode(byte[] wav)
        {
            if (wav == null || wav.Length < 44 || Encoding.ASCII.GetString(wav, 0, 4) != "RIFF" ||
                Encoding.ASCII.GetString(wav, 8, 4) != "WAVE") throw new InvalidDataException("Invalid WAV");
            bool pcm = false;
            for (int pos = 12; pos <= wav.Length - 8; )
            {
                string type = Encoding.ASCII.GetString(wav, pos, 4);
                int size = BitConverter.ToInt32(wav, pos + 4);
                pos += 8;
                if (size < 0 || size > wav.Length - pos) throw new InvalidDataException("Truncated WAV");
                if (type == "fmt " && size >= 16)
                    pcm = BitConverter.ToInt16(wav, pos) == 1 && BitConverter.ToInt16(wav, pos + 2) == 1 &&
                        BitConverter.ToInt32(wav, pos + 4) == Rate && BitConverter.ToInt16(wav, pos + 14) == 16;
                if (pcm && type == "data" && size > 0 && size % 2 == 0)
                {
                    var samples = new float[size / 2];
                    for (int i = 0; i < samples.Length; i++)
                        samples[i] = BitConverter.ToInt16(wav, pos + 2 * i) / 32768f;
                    return samples;
                }
                pos += size + size % 2;
            }
            throw new InvalidDataException("Expected mono PCM16 at 22050 Hz");
        }

        public static int Mouth(float[] samples, int at)
        {
            if (samples == null || at < 0 || at >= samples.Length) return 0;
            int end = Math.Min(samples.Length, at + Rate / 24);
            double energy = 0;
            for (int i = at; i < end; i++) energy += samples[i] * samples[i];
            double rms = Math.Sqrt(energy / (end - at));
            return rms < .008 ? 0 : rms < .035 ? 1 : rms < .09 ? 2 : 3;
        }
    }
}
