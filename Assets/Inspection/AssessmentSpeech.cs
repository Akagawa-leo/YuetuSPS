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
                case "渗水": case "漏水": kind = "渗漏"; break;
                default: kind = "病害"; break;
            }
            var lines = new List<string>();
            if (result.Status == "partial") lines.Add("本次" + kind + "研判的证据有限");
            else if (result.Status == "needs_review") lines.Add("本次" + kind + "研判需要人工复核");
            else if (result.Status == "complete") lines.Add(kind + "研判已完成");
            else return "";

            string summary = Speakable(result.Summary);
            string reason = Speakable(result.Reason);
            if (summary.Length == 0 && reason.Length == 0) return "";
            if (summary.Length > 0) lines.Add(summary);
            if (reason.Length > 0 && reason != summary) lines.Add(reason);
            foreach (string item in result.ReviewActions)
            {
                string action = Speakable(item);
                if (action.Length == 0) continue;
                lines.Add("建议" + (action.StartsWith("建议") ? action.Substring(2) : action));
                break;
            }
            return string.Join("。", lines.ToArray()) + "。";
        }

        static string Speakable(string s)
        {
            // Skip technical diagnostics entirely; never truncate away a trend caveat.
            if (string.IsNullOrWhiteSpace(s) || s.Length > 320) return "";
            s = s.Replace("（null/unknown）", "").Replace("未知/未记录", "未知或未记录")
                .Replace("未执行/失败/状态未知", "未执行、失败或状态未知");
            if (Regex.IsMatch(s, @"[\\/@]|(?i:api[_-]?key|bearer|token|secret)")) return "";
            string t = s.Trim().TrimEnd('。','；','，','.')
                .Replace("基准日与复查日覆盖标记不一致，仅可查看原始记录值", "两次拍摄的覆盖范围标记不同")
                .Replace("在完整覆盖条件下复拍，partial 观测不用于确定变化", "补拍完整的病害区域后再比较")
                .Replace("仅原始差值，不可比，不判趋势", "两次观测不可比，不能据此判断变化趋势")
                .Replace("仅原始差值，未配置容差，不判趋势", "未配置测量容差，不能据此判断变化趋势")
                .Replace("（", "，").Replace("）", "")
                .Replace("→", "到").Replace("mm", "毫米").Replace("cm²", "平方厘米")
                .Replace("cm2", "平方厘米").Replace("partial", "部分覆盖")
                .Replace("FMEA", "失效模式分析");
            t = Regex.Replace(t, @"^长\s+", "可见长度");
            t = Regex.Replace(t, @"^宽\s+", "宽度");
            t = Regex.Replace(t, @"^(可见长度|宽度|面积)\s*(?=[+\-0-9])", "$1的原始差值为");
            t = Regex.Replace(t, @"(?<!\d)([+-])(?=\d)", m => m.Value == "+" ? "正" : "负");
            return Regex.Replace(t, @"\s+", "").TrimEnd('，');
        }

        // Run off the Unity main thread. Input and output belong to one request.
        public static float[] Synthesize(string project, string script, CancellationToken cancel)
        {
            if (string.IsNullOrWhiteSpace(script)) throw new ArgumentException("Empty assessment");
            string helper = Path.Combine(project, "tools", "assessment_voice.ps1");
            string dir = Path.Combine(Path.GetTempPath(), "Yuetu-voice-" + Guid.NewGuid().ToString("N"));
            string input = Path.Combine(dir, "text.txt");
            string output = Path.Combine(dir, "voice.wav");
            cancel.ThrowIfCancellationRequested();
            Directory.CreateDirectory(dir);
            try
            {
                File.WriteAllText(input, script, new UTF8Encoding(false));
                var start = new ProcessStartInfo {
                    FileName = Path.Combine(Environment.SystemDirectory, "WindowsPowerShell", "v1.0", "powershell.exe"),
                    Arguments = "-NoProfile -NonInteractive -File " + AssessmentCommand.QuoteArgument(helper)
                        + " -InputPath " + AssessmentCommand.QuoteArgument(input)
                        + " -OutputPath " + AssessmentCommand.QuoteArgument(output),
                    UseShellExecute = false, CreateNoWindow = true
                };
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
                return Decode(File.ReadAllBytes(output));
            }
            finally
            {
                try { File.Delete(input); File.Delete(output); Directory.Delete(dir); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
            }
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
