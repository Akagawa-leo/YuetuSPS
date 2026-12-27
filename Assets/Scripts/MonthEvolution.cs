using System;
using UnityEngine;

// Offline V4 + tunnel42 solver samples. Pure evaluation also supports rewind.
public static class MonthEvolution
{
    [Serializable] class Row { public int hour; public double damage, degradation, creep, wet; }
    [Serializable] class Curve { public Row[] samples; }
    static Row[] rows;
    public const int Onset = 36*3600;
    public static (float progress,float water) At(double seconds)
    {
        if(rows==null)
        {
            var asset=Resources.Load<TextAsset>("Long30");
            var curve=asset ? JsonUtility.FromJson<Curve>(asset.text) : null;
            if(curve?.samples?.Length!=721) throw new InvalidOperationException("Run longterm/month.cjs");
            for(int j=0;j<=720;j++)
                if(curve.samples[j].hour!=j) throw new InvalidOperationException("Missing solver hour "+j);
            rows=curve.samples;
        }
        double hour=Math.Clamp(seconds/3600,0,720);
        int i=Math.Min(719,(int)hour);
        double Mix(double a,double b)=>a+(b-a)*(hour-i);
        Row x=rows[i],y=rows[i+1];
        // Preserve day two visibility and distribute subsequent growth by accumulated deterioration.
        int lo=hour<24?0:24,hi=hour<24?24:720;
        Row a=rows[lo],b=rows[hi];
        double Ratio(double value,double start,double end)=>(value-start)/(end-start);
        double p=.4*Ratio(Mix(x.damage,y.damage),a.damage,b.damage)
                +.3*Ratio(Mix(x.degradation,y.degradation),a.degradation,b.degradation)
                +.3*Ratio(Mix(x.creep,y.creep),a.creep,b.creep);
        double wet=Mix(x.wet,y.wet);
        double scale=hour<=36?0:hour<48?.95*Math.Sqrt(Math.Max(0,Ratio(wet,rows[36].wet,rows[48].wet)))
            :.95+.17*Ratio(wet,rows[48].wet,rows[720].wet);
        return ((float)(lo==0?p*.34:.34+p*.66),(float)scale);
    }
}
