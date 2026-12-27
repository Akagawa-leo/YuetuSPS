using System;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using Object = UnityEngine.Object;

// Review only. Never open the training checkpoints in a gameplay registry.
public sealed class Dacl19Review : EditorWindow
{
    [Serializable] class Catalog { public Item[] rows; }
    [Serializable] class Item { public string name; public Example[] examples; }
    [Serializable] class Example { public string stem; public bool mask_ok; }
    static string Root => Path.GetFullPath(Path.Combine(Application.dataPath, "../LocalData/Dacl19"));
    static string Output => Path.Combine(Root,"unity");

    sealed class View : IDisposable
    {
        Scene scene;
        Camera cam;
        Renderer patch;
        Material material;
        Texture2D tile, frame;
        RenderTexture target;
        public Catalog catalog;
        public void Init()
        {
            catalog=JsonUtility.FromJson<Catalog>(File.ReadAllText(Path.Combine(Root,"review.json")));
            if(catalog.rows.Length!=19) throw new InvalidDataException("Expected 19 classes");
            scene=EditorSceneManager.OpenPreviewScene("Assets/Scenes/ThreeDayReplay.unity");
            var replay=scene.GetRootGameObjects().Select(x=>x.GetComponent<ThreeDayReplay>()).First(x=>x);
            cam=replay.lens;
            cam.enabled=false;
            cam.scene=scene;
            cam.nearClipPlane=.03f;
            cam.allowHDR=false;
            cam.allowMSAA=false;
            replay.crack.enabled=false;
            patch=replay.water;
            patch.transform.SetPositionAndRotation(new Vector3(6.49f,3.25f,17f),Quaternion.Euler(0,90,0));
            patch.transform.localScale=Vector3.one*1.2f;
            material=new Material(Shader.Find("Sprites/Default")) {hideFlags=HideFlags.HideAndDontSave};
            patch.sharedMaterial=material;
            patch.SetPropertyBlock(null);
            tile=new Texture2D(128,128,TextureFormat.RGBA32,false,false) {
                hideFlags=HideFlags.HideAndDontSave,wrapMode=TextureWrapMode.Clamp,filterMode=FilterMode.Point};
            material.mainTexture=tile;
            target=new RenderTexture(800,450,24,RenderTextureFormat.ARGB32) {hideFlags=HideFlags.HideAndDontSave};
            target.Create();
            cam.targetTexture=target;
            cam.aspect=800f/450;
            frame=new Texture2D(800,450,TextureFormat.RGB24,false) {hideFlags=HideFlags.HideAndDontSave};
        }
        public Texture2D Draw(string stem,string kind,bool wide)
        {
            patch.enabled=kind!="wall";
            if(patch.enabled) {
                var bytes=File.ReadAllBytes(Path.Combine(Root,"tiles",stem+"_"+kind+".rgba"));
                if(bytes.Length!=128*128*4) throw new InvalidDataException(stem);
                tile.LoadRawTextureData(bytes);
                tile.Apply();
            }
            var pos=wide?new Vector3(1.1f,3.05f,14.1f):new Vector3(4.49f,3.25f,17f);
            cam.fieldOfView=wide?48:39;
            cam.transform.SetPositionAndRotation(pos,Quaternion.LookRotation(patch.transform.position-pos));
            var prev=RenderTexture.active;
            try {
                cam.Render();
                RenderTexture.active=target;
                frame.ReadPixels(new Rect(0,0,800,450),0,0);
                frame.Apply();
                return frame;
            } finally {RenderTexture.active=prev;}
        }
        public void Save(string stem,string kind,bool wide)
        {
            var tex=Draw(stem,kind,wide);
            File.WriteAllBytes(Path.Combine(Output,stem+"_"+kind+(wide?"_wide":"")+".png"),tex.EncodeToPNG());
        }
        public void Dispose()
        {
            if(cam) cam.targetTexture=null;
            if(scene.IsValid()) EditorSceneManager.ClosePreviewScene(scene);
            if(target) target.Release();
            foreach(var obj in new Object[]{material,tile,frame,target}) if(obj) Object.DestroyImmediate(obj);
        }
    }
    public static void Capture()
    {
        Directory.CreateDirectory(Output);
        using(var v=new View()) {
            v.Init();
            int n=0;
            foreach(bool wide in new[]{false,true}) {
                v.Save("base","wall",wide);
                foreach(var item in v.catalog.rows)
                    foreach(var ex in item.examples) {
                        v.Save(ex.stem,"model",wide);
                        v.Save(ex.stem,"ref",wide);
                        n++;
                    }
            }
            if(n!=126) throw new InvalidDataException("Incomplete views");
            Debug.Log("DACL19_CAPTURE_OK pairs="+n+" GPU="+SystemInfo.graphicsDeviceName);
        }
    }
    View view;
    int item,slot=1,mode;
    bool wide;
    Texture2D image;
    string[] names;
    [MenuItem("Tools/DACL19/Review")]
    public static void Open()
    {
        var window=GetWindow<Dacl19Review>("DACL19 验收");
        window.minSize=new Vector2(620,440);
        window.Show();
    }
    void OnDisable() {view?.Dispose();view=null;image=null;}
    void OnGUI()
    {
        if(view==null) {
            view=new View();
            try {
                view.Init();
                names=view.catalog.rows.Select((r,i)=>i.ToString("00")+"  "+r.name).ToArray();
            } catch { OnDisable();throw; }
        }
        EditorGUILayout.LabelField("DACL10K    /    19 类墙面预览    ·    仅用于验收",EditorStyles.boldLabel);
        EditorGUI.BeginChangeCheck();
        item=EditorGUILayout.Popup("类别",item,names);
        bool extra=view.catalog.rows[item].examples.Length==6;
        if(!extra) slot%=3;
        slot=GUILayout.Toolbar(slot,extra?new[]{"P25","P50","P75","隧道 P25","隧道 P50","隧道 P75"}:new[]{"面积 P25","面积 P50","面积 P75"});
        mode=GUILayout.Toolbar(mode,new[]{"模型输出",slot<3?"实拍掩膜参考":"原模拟渲染参考","空墙"});
        wide=EditorGUILayout.Toggle("隧道斜视",wide);
        var ex=view.catalog.rows[item].examples[slot];
        if(EditorGUI.EndChangeCheck() || !image)
            image=view.Draw(ex.stem,new[]{"model","ref","wall"}[mode],wide);
        EditorGUILayout.HelpBox("未批准正式显示  ·  "+ex.stem+"  ·  单样本掩膜检查"+(ex.mask_ok?"通过":"未通过，展示原始输出"),MessageType.Warning);
        GUI.DrawTexture(GUILayoutUtility.GetRect(1,10000,1,10000,GUILayout.ExpandHeight(true)),image,ScaleMode.ScaleToFit);
    }
}
