using System;
using System.IO;
using UnityEngine;

public sealed partial class PatrolDetection
{
    public AnnouncementBus Announcements {get;private set;}
    PatrolTaskRecord taskRecord;
    bool arriving, detectionRetried;

    public void StartPatrolTask()
    {
        if(!Running || !rig.Active || !rig.Scheduled || ViewingArchive || rig.Elapsed>=InspectionRig.Duration) return;
        if(taskRecord!=null && taskRecord.day==replay.Day) return;
        arriving=detectionRetried=false;
        // A pause/resume retains the same task. A second trip on the same day starts clean.
        ledger=new WallLedger();
        processed=-1;
        Status="";
        taskRecord=new PatrolTaskRecord{taskId="T"+Guid.NewGuid().ToString("N"),experiment=session,day=replay.Day};
        Announcements.Send(taskRecord.Event("started","patrol_started",$"第 {replay.Day} 天巡检开始。"));
    }
    public void CancelPatrolTask()
    {
        taskRecord=null;
        arriving=detectionRetried=false;
    }
    public void Arrived()
    {
        arriving=taskRecord!=null;
        if(arriving && Latest!=null && Latest.seconds==replay.Seconds)
        {
            Evaluate(Latest);
            if(!stopping) FinishPatrolTask();
        }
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
                    // The CSV export below can retry. Queue video only on the first commit.
                    RegisterPatrolVideo(taskRecord,path,true);
                }
                if(replay.Bridge) replay.Bridge.RecordTaskCompleted(taskRecord);
                Announcements.Send(taskRecord.Event("completed","patrol_completed",
                    $"本次巡检完成，共确认并记录 {taskRecord.confirmed} 处病害。"));
                CancelPatrolTask();
                stopping=false;phase=Phase.Idle;
                return;
            }
            catch(IOException e) { Debug.LogWarning("C08 "+e.Message); }
            catch(UnauthorizedAccessException e) { Debug.LogWarning("C08 "+e.Message); }
        }
        stopping=true;phase=Phase.Hold;
        Status="任务记录保存失败 · 保持停车";
        TaskFailed("summary","任务记录保存失败，巡检已暂停。");
    }
    void TaskFailed(string suffix,string text)
    {
        if(taskRecord!=null) Announcements.Send(taskRecord.Event(suffix+"-failed","patrol_failed",text));
    }
}
