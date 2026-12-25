using UnityEditor;
using UnityEngine;
using System.Collections.Generic;

public static class InspectionCartBuilder
{
    const string Folder="Assets/Resources/InspectionCart";
    static readonly Dictionary<string,Material> paints=new Dictionary<string,Material>();
    static void Paint(string id,string hex,float metal=.2f)
    {
        var path=Folder+"/"+id+".mat";
        var mat=AssetDatabase.LoadAssetAtPath<Material>(path);
        if (!mat)
        {
            mat=new Material(Shader.Find("Standard"));
            AssetDatabase.CreateAsset(mat,path);
        }
        ColorUtility.TryParseHtmlString("#"+hex,out var col);
        mat.color=col;
        mat.SetFloat("_Metallic",metal);
        mat.SetFloat("_Glossiness",.42f);
        EditorUtility.SetDirty(mat);
        paints[id]=mat;
    }
    static Transform Part(Transform parent,string name,Vector3 p)
    {
        var tr=new GameObject(name).transform;
        tr.SetParent(parent,false);
        tr.localPosition=p;
        return tr;
    }
    static void Shape(Transform parent,string color,Vector3 p,Vector3 size,bool round=false)
    {
        var g=GameObject.CreatePrimitive(round?PrimitiveType.Cylinder:PrimitiveType.Cube);
        Object.DestroyImmediate(g.GetComponent<Collider>());
        g.name=color;
        g.transform.SetParent(parent,false);
        g.transform.localPosition=p;
        g.transform.localScale=size;
        if(round) g.transform.localRotation=Quaternion.Euler(0,0,90);
        g.GetComponent<MeshRenderer>().sharedMaterial=paints[color];
    }
    public static void Build()
    {
        if(!AssetDatabase.IsValidFolder("Assets/Resources")) AssetDatabase.CreateFolder("Assets","Resources");
        if(!AssetDatabase.IsValidFolder(Folder)) AssetDatabase.CreateFolder("Assets/Resources","InspectionCart");
        Paint("Aluminium","CFD9DE",.45f); Paint("Cabinet","EAECE6");
        Paint("Rubber","15191C",0); Paint("Graphite","303C45");
        Paint("Amber","FFAF18"); Paint("Lens","20798F"); Paint("Red","F04528");
        var body=Part(null,"VirtualCart",Vector3.zero);
        var frame=Part(body,"Chassis",Vector3.zero);
        foreach(int s in new[]{-1,1})
        {
            Shape(frame,"Aluminium",new Vector3(1.34f*s,.28f,0),new Vector3(.11f,.14f,1.46f));
            Shape(frame,"Graphite",new Vector3(0,.31f,.68f*s),new Vector3(2.76f,.19f,.11f));
            Shape(frame,"Amber",new Vector3(0,.33f,.741f*s),new Vector3(2.65f,.09f,.02f));
            for(int j=-4;j<=4;j++)
                Shape(frame,"Rubber",new Vector3(.29f*j,.33f,.755f*s),new Vector3(.1f,.092f,.01f));
            Shape(frame,"Aluminium",new Vector3(0,.215f,s*.53f),new Vector3(.105f,1.5f,.105f),true);
            foreach(int z in new[]{-1,1})
            {
                var wheel=Part(body,"Wheel",new Vector3(s*1.5f,.215f,z*.53f));
                Shape(wheel,"Rubber",Vector3.zero,new Vector3(.43f,.094f,.43f),true);
                Shape(wheel,"Aluminium",Vector3.zero,new Vector3(.26f,.10f,.26f),true);
                Shape(wheel,"Amber",new Vector3(.104f*s,.062f,0),new Vector3(.012f,.11f,.035f));
            }
        }
        Shape(frame,"Aluminium",new Vector3(0,.4f,0),new Vector3(2.74f,.055f,1.35f));
        var box=Part(body,"ControlBox",new Vector3(.77f,.69f,0));
        Shape(box,"Cabinet",Vector3.zero,new Vector3(.89f,.52f,1.11f));
        Shape(box,"Graphite",new Vector3(0,.22f,0),new Vector3(.91f,.028f,1.13f));
        for(int i=-6;i<=6;i++) Shape(box,"Graphite",new Vector3(i*.052f,0,-.558f),new Vector3(.021f,.19f,.009f));
        Shape(box,"Red",new Vector3(.29f,.3f,-.36f),new Vector3(.12f,.08f,.12f));
        Shape(frame,"Graphite",new Vector3(-.8f,.56f,0),new Vector3(.72f,.28f,.84f));
        var mast=Part(body,"Mast",Vector3.zero);
        foreach(int s in new[]{-1,1})
        {
            Shape(mast,"Aluminium",new Vector3(s*.19f,1.66f,0),new Vector3(.078f,2.48f,.1f));
            Shape(mast,"Graphite",new Vector3(s*.19f,.52f,0),new Vector3(.16f,.19f,.3f));
            Shape(mast,"Amber",new Vector3(s*1.12f,3.03f,0),new Vector3(.26f,.16f,.14f));
        }
        for(int i=0;i<4;i++) Shape(mast,"Aluminium",new Vector3(0,.81f+i*.57f,0),new Vector3(.39f,.055f,.07f));
        Shape(mast,"Rubber",new Vector3(.12f,1.66f,-.05f),new Vector3(.033f,2.48f,.035f));
        Shape(mast,"Aluminium",new Vector3(0,2.87f,0),new Vector3(3.15f,.095f,.27f));
        foreach(int s in new[]{0,-1,1})
        {
            var mount=Part(body,s==0?"Front":s<0?"Left":"Right",new Vector3(s*1.48f,3.06f,0));
            mount.localRotation=Quaternion.Euler(0,90*s,0);
            Shape(mount,"Graphite",new Vector3(0,-.13f,0),new Vector3(.085f,.16f,.09f));
            Shape(mount,"Cabinet",Vector3.zero,new Vector3(.2f,.19f,.36f));
            Shape(mount,"Cabinet",new Vector3(0,.102f,.03f),new Vector3(.225f,.025f,.43f));
            Shape(mount,"Rubber",new Vector3(0,0,.186f),new Vector3(.18f,.16f,.024f));
            Shape(mount,"Lens",new Vector3(0,0,.204f),new Vector3(.084f,.084f,.018f));
            Part(mount,"OpticalCentre",new Vector3(0,0,.22f));
        }
        AssetDatabase.SaveAssets();
        if(!PrefabUtility.SaveAsPrefabAsset(body.gameObject,Folder+"/VirtualCart.prefab")) throw new System.Exception("Cart prefab failed");
        Object.DestroyImmediate(body.gameObject);
        Debug.Log("C03_PREFAB_OK");
    }
}
