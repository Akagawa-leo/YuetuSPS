using System;
using UnityEngine;

// Display fractions, never measurements. The first key of each track is an onset event.
public static class ReplayGrowth
{
    public const int Day = 86400, End = Day * 3 - 1;
    [Serializable] public struct Key
    {
        public int second;
        public float fraction;
        public Key(int t, float f) { second = t; fraction = f; }
    }
    public static Key[] Example(int start, bool wet) => new[] {
        new Key(start, wet ? .24f : .28f),
        new Key(start + Day/2, wet ? .52f : .47f),
        new Key(start + Day, wet ? .72f : .68f),
        new Key(start + 2*Day, 1f)
    };
    public static bool Valid(Key[] keys, int earliest)
    {
        if (keys == null || keys.Length == 0) return false;
        int prev = earliest-1;
        foreach (var k in keys)
        {
            if (k.second <= prev || !(k.fraction > 0 && k.fraction <= 1)) return false;
            prev = k.second;
        }
        return true;
    }
    public static float At(Key[] keys, double second)
    {
        if (keys == null || keys.Length == 0 || second < keys[0].second) return 0;
        for (int i=1; i<keys.Length; i++)
        {
            var a = keys[i-1]; var b = keys[i];
            if (second < b.second)
                return Mathf.Lerp(a.fraction,b.fraction,(float)((second-a.second)/(b.second-a.second)));
        }
        return keys[keys.Length-1].fraction;
    }
    public static void Reveal(Renderer renderer, MaterialPropertyBlock block, Vector3 centre,
        float width, float height, float fraction)
    {
        var tr = renderer.transform;
        tr.position = centre + tr.up * (height * (fraction - 1) * .5f);
        tr.localScale = new Vector3(width, height * fraction, 1);
        block.SetVector("_MainTex_ST",new Vector4(1,fraction,0,0));
        renderer.SetPropertyBlock(block);
    }
}
