using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using Yuetu.Inspection;

public sealed partial class PatrolDetection
{
    sealed class VideoJob
    {
        public PatrolTaskRecord task;
        public DateTime saved;
        public PatrolVideoRunner runner;
        public PatrolVideoStatus status;
        public double nextPoll;

        public PatrolVideoStatus Poll()
        {
            if(status==null || Now>=nextPoll)
            {
                status=runner.ReadStatus();
                nextPoll=Now+1;
            }
            return status;
        }
    }

    readonly Dictionary<string,VideoJob> videoJobs=new Dictionary<string,VideoJob>();
    List<VideoJob> videoList;
    int selectedVideo;

    internal void RegisterPatrolVideo(PatrolTaskRecord task,string path,bool enqueue)
    {
        if(Application.isBatchMode) return;
        try
        {
            if(!videoJobs.TryGetValue(task.taskId,out var job))
            {
                job=new VideoJob {
                    task=task, saved=File.GetLastWriteTime(path),
                    runner=new PatrolVideoRunner(Path.Combine(Application.dataPath,".."),Root,task.taskId)
                };
                videoJobs.Add(task.taskId,job);
                videoList=null;
            }
            if(enqueue)
            {
                selectedVideo=0;
                job.runner.Start();
                job.status=null;
            }
        }
        catch(Exception ex)
        {
            // Video generation never changes the archive transaction or vehicle state.
            Debug.LogWarning("无法登记研判视频，"+ex.Message);
        }
    }

    VideoJob VideoAt(int index)
    {
        if(videoList==null)
            videoList=videoJobs.Values.OrderByDescending(j=>j.saved).ThenBy(j=>j.task.taskId).ToList();
        return videoList[index];
    }

    static string VideoPhase(PatrolVideoStatus state)
    {
        switch(state.State)
        {
            case "completed": return "可播放";
            case "queued": return "排队中";
            case "running": return state.Progress+"%";
            case "failed": return "生成失败";
            default: return "未生成";
        }
    }

    public void VideoButton()
    {
        if(videoJobs.Count==0) return;
        if(GUILayout.Button("研判视频 · "+VideoPhase(VideoAt(0).Poll())))
        {
            selectedVideo=0;
            OpenHistory();
        }
    }

    void VideoHistory()
    {
        if(videoJobs.Count==0) return;
        var job=VideoAt(selectedVideo);
        var state=job.Poll();
        GUILayout.BeginVertical(GUI.skin.box);
        GUILayout.BeginHorizontal();
        GUILayout.Label($"研判视频   {selectedVideo+1}/{videoJobs.Count}   ·   第 {job.task.day} 天   ·   {job.saved:yyyy-MM-dd HH:mm:ss}   ·   {VideoPhase(state)}");
        var enabled=GUI.enabled;
        GUI.enabled=enabled && selectedVideo+1<videoJobs.Count;
        if(GUILayout.Button("上一趟",GUILayout.Width(70))) selectedVideo++;
        GUI.enabled=enabled && selectedVideo>0;
        if(GUILayout.Button("下一趟",GUILayout.Width(70))) selectedVideo--;
        GUI.enabled=enabled;
        if(state.State=="completed")
        {
            if(GUILayout.Button("播放视频",GUILayout.Width(90)))
                Application.OpenURL(new Uri(state.PlaybackPath).AbsoluteUri);
            if(GUILayout.Button("更新视频",GUILayout.Width(90)))
            {
                job.runner.Start(true);
                job.status=null;
            }
        }
        else if(!state.Busy && GUILayout.Button(state.State=="missing"?"生成视频":"重试生成",GUILayout.Width(90)))
        {
            job.runner.Start();
            job.status=null;
        }
        GUILayout.EndHorizontal();
        string experiment=job.task.experiment==session?"当前实验":"其他实验 "+Short(job.task.experiment);
        GUILayout.Label($"{experiment}   ·   任务 {Short(job.task.taskId)}   ·   {state.Message}");
        GUILayout.EndVertical();
    }
}
