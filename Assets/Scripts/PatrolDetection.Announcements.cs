using System;
using System.IO;
using UnityEngine;

public sealed partial class PatrolDetection
{
    public AnnouncementBus Announcements {get;private set;}
    public event Action<PatrolTaskRecord> TaskCompleted;
    public event Action<string> TaskHeld;
    public PatrolTaskRecord ActiveTask => taskRecord;
    PatrolTaskRecord taskRecord;
    bool arriving, detectionRetried;

    public void StartPatrolTask()
    {
        if(!Running || !rig.Active || !rig.Scheduled || ViewingArchive || rig.Comparing || rig.Elapsed>=InspectionRig.Duration) return;
        if(taskRecord!=null && taskRecord.day==replay.Day) return;
        arriving=detectionRetried=false;
        taskRecord=new PatrolTaskRecord{taskId="T"+Guid.NewGuid().ToString("N"),experiment=session,day=replay.Day};
        try
        {
            string dir=Path.Combine(Root,"tasks");
            Directory.CreateDirectory(dir);
            File.WriteAllText(Path.Combine(dir,taskRecord.taskId+".started"),JsonUtility.ToJson(taskRecord));
        }
        catch(Exception ex) when(ex is IOException || ex is UnauthorizedAccessException)
        { Debug.LogWarning("未保存任务开始状态 "+ex.Message); }
        replay.DailyTaskChanged(taskRecord,null);
        Announcements.Send(taskRecord.Event("started","patrol_started",$"第 {replay.Day} 天巡检开始。"));
    }
    public void CancelPatrolTask()
    {
        taskRecord=null;
        if(replay) replay.DailyTaskChanged(null,null);
        arriving=detectionRetried=false;
    }
    public void Arrived()
    {
        arriving=taskRecord!=null;
        if(arriving && Latest!=null && Latest.seconds==replay.Seconds) FinishPatrolTask();
    }
    void FinishPatrolTask()
    {
        if(!arriving || taskRecord==null || rig.Elapsed<InspectionRig.Duration || rig.Metres>.001f) return;
        for(int attempt=0;attempt<2;attempt++)
        {
            try
            {
                string dir=Path.Combine(Root,"tasks");
                Directory.CreateDirectory(dir);
                string path=Path.Combine(dir,taskRecord.taskId+".json");
                // A report export may fail after the task file is already committed.
                if(!File.Exists(path))
                {
                    var bridge=replay.Bridge;
                    taskRecord.targetsRecorded=true;
                    taskRecord.crackLabVisible=bridge && bridge.CrackLabEnabled && bridge.CrackLabView &&
                        bridge.CrackLabView.DisplayedEdges>0;
                    File.WriteAllText(path+".tmp",JsonUtility.ToJson(taskRecord,true));
                    File.Move(path+".tmp",path);
                }
                if(replay.Bridge) replay.Bridge.RecordTaskCompleted(taskRecord);
                Announcements.Send(taskRecord.Event("completed","patrol_completed",
                    $"本次巡检完成，共确认并记录 {taskRecord.confirmed} 处病害。"));
                var finished = taskRecord;
                replay.DailyTaskChanged(null,finished);
                CancelPatrolTask();
                stopping=false;phase=Phase.Idle;
                TaskCompleted?.Invoke(finished);
                return;
            }
            catch(IOException e) { Debug.LogWarning("C08 "+e.Message); }
            catch(UnauthorizedAccessException e) { Debug.LogWarning("C08 "+e.Message); }
        }
        stopping=true;phase=Phase.Hold;
        Status="任务记录保存失败 · 保持停车";
        TaskFailed("summary","任务记录保存失败，巡检已暂停。");
        TaskHeld?.Invoke(Status);
    }
    void TaskFailed(string suffix,string text)
    {
        if(taskRecord!=null) Announcements.Send(taskRecord.Event(suffix+"-failed","patrol_failed",text));
    }
}
