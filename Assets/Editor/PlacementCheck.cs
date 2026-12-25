using System;
using System.IO;
using UnityEngine;
using static WallPlacement;

public static class PlacementCheck
{
    static void Check(bool ok, string name)
    {
        if (!ok) throw new Exception("C01 FAIL " + name);
        Debug.Log("C01 PASS " + name);
    }
    public static void Run(ThreeDayReplay replay)
    {
        var tool = replay.GetComponent<WallPlacement>();
        foreach (var side in new[]{Surface.Right,Surface.Left,Surface.Crown})
        {
            string value = side == Surface.Crown ? "1" : "3.2";
            Check(tool.Coordinates(side,"18",value,true), "focus "+side);
            var ray = replay.lens.ViewportPointToRay(new Vector3(.5f,.5f,0));
            foreach(var hit in Physics.RaycastAll(ray, 12))
                Debug.Log("C01 ray " + side + " " + hit.collider.name + " " + hit.point.ToString("F4")+" "+hit.normal);
            Check(tool.Click(ray), "click "+side);
            var a = tool.transform.GetChild(tool.transform.childCount-1).position;
            Check(tool.Remove(0), "remove "+side);
            Check(tool.Coordinates(side,"18",value), "input "+side);
            var b = tool.transform.GetChild(tool.transform.childCount-1).position;
            Check(Vector3.Distance(a,b)<.002f, "agreement "+side+" "+a.ToString("F4")+" vs "+b.ToString("F4"));
            Check(!tool.Coordinates(side,"18",value), "duplicate "+side);
            if (side!=Surface.Crown) tool.Remove(0);
        }
        Check(!tool.Coordinates(Surface.Left,"NaN","4") && !tool.Coordinates(Surface.Left,"99","3")
            && !tool.Coordinates(Surface.Left,"18","-1") && !tool.Click(new Ray(new Vector3(0,4,18), Vector3.down)), "reject invalid input and floor");
        tool.Select(true,3);
        Check(tool.Coordinates(Surface.Right,"18","3.2"), "water on day 3");
        var wet = tool.transform.GetChild(tool.transform.childCount-1);
        replay.Show(2,0);
        Check(!wet.gameObject.activeSelf, "water hidden day 2");
        replay.Show(3,0);
        Check(wet.gameObject.activeSelf, "water visible day 3");
        var dir = Path.GetFullPath(Path.Combine(Application.dataPath,"../LocalData/验证记录/C01"));
        Check(tool.Confirm(dir) && tool.Locked, "save and lock");
        Check(!tool.Remove(0) && !tool.Click(replay.lens.ViewportPointToRay(new Vector3(.5f,.5f,0))) &&
            !tool.Coordinates(Surface.Right,"20","5") && tool.Count==2, "locked edits blocked");
        var reader = tool.gameObject.AddComponent<WallPlacement>();
        Check(reader.LoadLatest(dir) && reader.Locked && reader.Count==2, "restore locked config");
        Debug.Log("C01_OK");
    }
}
