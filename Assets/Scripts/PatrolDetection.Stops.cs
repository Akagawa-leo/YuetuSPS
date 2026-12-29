using System;
using System.IO;
using System.Collections.Generic;
using UnityEngine;

public sealed partial class PatrolDetection
{
    [Serializable] public class StopRecord
    {
        public string taskId,id,experiment,triggerReason,regStatus;
        public int day,triggerFrame,stationaryFrame,checkRetries,saveRetries,confirmFrames;
        public bool automatic,returning;
        public double capturedAt,detectedAt,requestedAt,stationaryAt,checkedAt,savedAt,resumedAt;
        public float triggerMetres,stationaryMetres;
        public List<WallLedger.Hit> observations=new List<WallLedger.Hit>();
    }
    enum Phase { Idle, Braking, Checking, Writing, Saved, Hold }
    Phase phase,failedPhase;
    StopRecord record;
    Sample stationary;
    string destination,session;
    int brakeFrame,processed=-1;
    bool retried;
    float brakeZ;
    double resumeAfter;
    WallLedger ledger=new WallLedger();
    public PatrolArchive Archive {get;private set;}
    public bool Automatic=true;
    public int StopCount {get;private set;}
    public int DuplicateCount {get;private set;}
    public bool Held => phase==Phase.Hold;
    public StopRecord Recent {get;private set;}
    public string Status {get;private set;}="";
    public int Today => ledger.CountDay(replay.Day);
    public event Action<Sample> Classified;
#if UNITY_EDITOR
    public int TestWriteFailures,TestCheckFailures;
    public string CurrentStopId => record?.id;
#endif
    static double Now => Time.realtimeSinceStartupAsDouble;

    public void PrepareSession()
    {
        string key=GetComponent<WallPlacement>().PatrolKey;
        if(key==session) return;
        session=key;
        ledger=new WallLedger();
        confirmation.Clear();
        Archive=new PatrolArchive(key);
        StopCount=DuplicateCount=0;
        Recent=null;Status="";
        if(replay.Bridge) replay.Bridge.ResetSession(key);
        // Any saved experiment (fixed, random, or locked manual) can be reopened in another Play session.
        if(string.IsNullOrEmpty(key) || !Directory.Exists(Root)) return;
        Archive.Restore(Root,entry=>{ledger.Commit(entry.observations.FindAll(o=>o.confirmed));StopCount++;});
    }

    void Evaluate(Sample s)
    {
        if(!Automatic || !replay.Playing || stopping || s.frame==processed || !rig.Scheduled ||
           ViewingArchive || rig.Comparing || (replay.Bridge && replay.Bridge.ViewingArchiveComparison)) return;
        processed=s.frame;
        var hits=new List<WallLedger.Hit>();
        DuplicateCount+=ledger.Collect(s,hits,false);
        if(hits.Count>0) Request(true,s,hits);
    }
    void Request(bool auto,Sample source,List<WallLedger.Hit> hits)
    {
        if(stopping || !Running || !rig.Active) return;
        var issued=Now;
        replay.Pause();
        stopSecond=replay.Seconds;
        brakeZ=rig.Cart.position.z;
        brakeFrame=Time.frameCount;
        trigger=source; stationary=null; stopping=true;
        if(pending!=null) pending.frame=-1;
        string trigReason=auto && hits!=null && hits.Count>0 ? (hits[0].reason ?? hits[0].box?.reason ?? "") : "manual";
        int trigConfirm=auto && hits!=null && hits.Count>0 ? hits[0].confirmFrames : 0;
        string trigReg="";
        if(source?.result?.feeds!=null && hits!=null && hits.Count>0)
        {
            int ch=hits[0].channel;
            if(ch>=0 && ch<source.result.feeds.Length && source.result.feeds[ch]!=null)
                trigReg=source.result.feeds[ch].regStatus ?? (source.result.feeds[ch].registered?"registered":"unregistered");
        }
        record=new StopRecord{taskId=taskRecord?.taskId,automatic=auto,experiment=session,day=replay.Day,observations=hits,
            triggerReason=trigReason,regStatus=trigReg,confirmFrames=trigConfirm,
            id=DateTime.Now.ToString("yyyyMMdd-HHmmss-fff")+"-"+Guid.NewGuid().ToString("N").Substring(0,8),
            requestedAt=issued,returning=rig.Returning,stationaryMetres=brakeZ};
        destination=Path.Combine(Root,record.id);
        phase=Phase.Braking;retried=false;
        Status=auto?"发现新墙面目标 · 请求停车":"手动停车";
        notice="等待停稳";
    }
    void StartCheck()
    {
        phase=Phase.Checking;
        Status="车辆已停稳 · 三路复核";
        notice="复核并采集停稳照片";
        if(!Running) Begin();
        if(!Running) return;
#if UNITY_EDITOR
        if(TestCheckFailures>0){TestCheckFailures--;throw new IOException("Injected inference failure");}
#endif
        Submit();
    }
    void FinishCheck(Sample sample)
    {
        if(Math.Abs(sample.seconds-stopSecond)>.00001 || Math.Abs(sample.metres-brakeZ)>.001)
            throw new IOException("Vehicle moved during review");
        if(trigger==null) {trigger=sample; StartCheck();return;}
        stationary=sample;
        record.capturedAt=trigger.capturedAt;
        record.detectedAt=trigger.detectedAt;
        record.triggerFrame=trigger.frame;
        record.triggerMetres=trigger.metres;
        record.stationaryFrame=sample.frame;
        record.checkedAt=Now;
        if(record.automatic) ledger.Collect(sample,record.observations,true);
        retried=false;
        phase=Phase.Writing;
        Status="复核完成 · 保存证据";
        notice="保存中";
    }
    void CommitEvidence()
    {
        string staging=destination+".pending";
        if(!Application.isBatchMode && !retried)
        {
            evidenceJob ??= WriteImages(staging,trigger,stationary);
            if(!evidenceJob.IsCompleted)return;
            var completed=evidenceJob;
            evidenceJob=null;
            completed.GetAwaiter().GetResult();
#if UNITY_EDITOR
            if(TestWriteFailures>0){TestWriteFailures--;throw new IOException("Injected write failure");}
#endif
        }
        else
        {
            Directory.CreateDirectory(staging);
            Save(staging,"trigger",trigger);
#if UNITY_EDITOR
            if(TestWriteFailures>0){TestWriteFailures--;throw new IOException("Injected write failure");}
#endif
            Save(staging,"stopped",stationary);
        }
        if(Directory.GetFiles(staging,"*.png").Length!=6 ||
           !File.Exists(Path.Combine(staging,"trigger.json")) || !File.Exists(Path.Combine(staging,"stopped.json")))
            throw new IOException("Incomplete evidence");
        var batch=Archive.Build(record,trigger,stationary);
        PatrolArchive.Stage(batch,staging);
        record.savedAt=Now;
        File.WriteAllText(Path.Combine(staging,"stop.json"),JsonUtility.ToJson(record,true));
        if(replay.Bridge) replay.Bridge.SyncStop(record,batch,staging,taskRecord?.taskId);
        Directory.Move(staging,destination);
        Archive.Publish(batch,destination);
        replay.DailyStopSaved(record,batch);
        LastFolder=destination;
        if(record.automatic)
        {
            // D06: Failed stationary rechecks still count as actual stops and stay in review archive,
            // but only confirmed observations commit into the daily dedup ledger.
            ledger.Commit(record.observations.FindAll(o=>o.confirmed));
            StopCount++;
            confirmation.Clear();
        }
        Recent=record;
        notice="三路照片与框已保存";
        Status=record.automatic?"已保存 · 准备恢复行驶":"手动停车 · 已保存";
        resumeAfter=Now+.5;
        phase=Phase.Saved;
        var message=taskRecord?.Confirm(record);
        if(message!=null) Announcements.Send(message);
    }
    void ContinueAfterSave()
    {
        if(record.automatic && rig.Elapsed<InspectionRig.Duration)
        {
            record.resumedAt=Now;
            File.WriteAllText(Path.Combine(destination,"resume.json"),JsonUtility.ToJson(record,true));
            stopping=false;
            replay.ResumePatrol();
            Status=System.Linq.Enumerable.Any(Archive.Rows,o=>o.stop==record.id && o.decision=="review")?"已恢复 · 有目标待复核":"已归档并恢复行驶";
        }
        else stopping=false;
        phase=Phase.Idle;
        trigger=stationary=null;
        record=null;
    }
    void StopTick()
    {
        if(phase==Phase.Braking && Time.frameCount>brakeFrame)
        {
            if(replay.Playing || Math.Abs(rig.Cart.position.z-brakeZ)>.0001f)
                throw new IOException("Vehicle not stationary");
            record.stationaryAt=Now;
            StartCheck();
        }
        else if(phase==Phase.Writing) {CommitEvidence();retried=false;}
        else if(phase==Phase.Saved && Now>=resumeAfter) ContinueAfterSave();
        else if(phase==Phase.Checking && job==null) StartCheck();
    }
    void StopError(Exception e)
    {
        replay.Pause();
        if(phase==Phase.Checking || phase==Phase.Braking) ReleaseWorker();
        if(!retried)
        {
            retried=true;
            if(phase==Phase.Checking || phase==Phase.Braking) record.checkRetries++;
            else record.saveRetries++;
            Status="步骤失败 · 正在重试一次";
        }
        else
        {
            failedPhase=phase;
            phase=Phase.Hold;
            Status="重试失败 · 保持停车";
            TaskFailed(record.id+"-"+failedPhase,failedPhase==Phase.Writing?"记录保存失败，巡检已暂停。":
                failedPhase==Phase.Saved?"恢复行驶失败，巡检已暂停。":"停车复核失败，巡检已暂停。");
            TaskHeld?.Invoke(Status);
        }
        Debug.LogWarning("C05 "+Status+" "+e.Message);
    }
    public void RetryHeld()
    {
        if(!Held) return;
        replay?.Schedule?.MarkResumedFromHold();
        if(arriving){FinishPatrolTask();return;}
        phase=failedPhase;retried=true;Status="人工重试中";
    }
    public void AbortHeld()
    {
        if(!Held) return;
        CancelPatrolTask();
        stopping=false;
        phase=Phase.Idle;
        trigger=stationary=null;
        record=null;
        Status="已中止故障重试";
    }
    public void StopPanel()
    {
        Automatic=GUILayout.Toggle(Automatic,"自动停车 · 当日去重");
        if(!string.IsNullOrEmpty(Status)) GUILayout.Label("上次停车   "+Status,replay.Interface.Caption);
    }
}
