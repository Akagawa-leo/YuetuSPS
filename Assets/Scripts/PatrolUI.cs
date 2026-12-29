using UnityEngine;

// Physical coordinates stay separate from scaled IMGUI controls and camera projections.
public readonly struct PatrolLayout
{
    public readonly float Scale;
    public readonly Rect Panel;
    public readonly float FeedWidth;
    readonly float right, top;
    readonly bool stacked;
    public const float Width = 406;
    public Rect Pixels => new Rect(Panel.position * Scale, Panel.size * Scale);

    public PatrolLayout(Rect safe, float preferredHeight, bool feeds = true)
    {
        // safe is already in top-left coordinates.
        float gap = Mathf.Min(16, safe.width * .014f, safe.height * .02f);
        Scale = Mathf.Min(Mathf.Clamp(Mathf.Min(safe.width / 1330, safe.height / 780), .78f, 1.8f),
            (safe.width - 2 * gap) / Width);
        right = safe.xMax - gap;
        float available = safe.height - 2 * gap;
        float sideWidth = Mathf.Min(328 * Scale, safe.width * .235f,
            (available - 110 * Scale) * 16 / 27,
            safe.width - 2 * gap - (Width + 20) * Scale);
        stacked = feeds && sideWidth < 90 && available > 330 * Scale;
        FeedWidth = stacked ? Mathf.Min(210 * Scale, (safe.width - 2 * gap - 12) / 3) : Mathf.Max(0, sideWidth);
        float reserve = stacked ? FeedWidth * 9 / 16 + 40 * Scale : 0;
        top = stacked ? safe.yMax - gap - reserve + 10 * Scale : safe.y + gap;
        Panel = new Rect((safe.x + gap) / Scale, (safe.y + gap) / Scale, Width,
            Mathf.Min(preferredHeight, (available - reserve) / Scale));
    }

    public Rect Feed(int index)
    {
        float h = FeedWidth * 9 / 16;
        if (stacked)
            return new Rect(right - FeedWidth - (2-index)*(FeedWidth + 6), top + 30 * Scale, FeedWidth, h);
        return new Rect(right - FeedWidth, top + 30 * Scale + index * (h + 40 * Scale), FeedWidth, h);
    }

    public Rect MainArea(Rect safe, bool feeds)
    {
        float pad=12*Scale;
        float rightEdge=feeds && !stacked ? Feed(0).x-pad : safe.xMax-pad;
        float bottom=stacked && feeds ? Feed(0).y-36*Scale : safe.yMax-pad;
        return new Rect(Pixels.xMax+pad, Pixels.y, Mathf.Max(0,rightEdge-Pixels.xMax-pad),
            Mathf.Max(0,bottom-Pixels.y));
    }

    public static Rect FitVideo(Rect space)
    {
        float w=Mathf.Max(0,Mathf.Min(space.width,space.height*16/9));
        return new Rect(space.center.x-w/2,space.center.y-w*9/32,w,w*9/16);
    }

    public static Rect Safe
    {
        get
        {
            Rect safe=Screen.safeArea;
            if(safe.width<=0 || safe.height<=0) return new Rect(0,0,Screen.width,Screen.height);
            safe.y=Screen.height-safe.yMax;
            return safe;
        }
    }

    public static PatrolLayout Current(float height, bool feeds = false)
    {
        return new PatrolLayout(Safe, height, feeds);
    }
}

public sealed class PatrolUI
{
    GUISkin skin, previous;
    Matrix4x4 matrix;
    GUIStyle heading, badge, section, primary, feedLabel;
    readonly System.Collections.Generic.List<Texture2D> textures = new System.Collections.Generic.List<Texture2D>();
    static readonly Color Ink = new Color32(11, 24, 48, 255);
    static readonly Color Ice = new Color32(156, 197, 255, 255);
    static readonly Color Text = new Color32(235, 245, 251, 255);
    static readonly Color Muted = new Color32(181, 205, 220, 255);
    public GUIStyle Clock { get; private set; }
    public GUIStyle Caption { get; private set; }
    public GUIStyle Value { get; private set; }
    public GUIStyle Card { get; private set; }
    public GUIStyle Primary => primary;

    Texture2D Tile(Color color, int radius = 5)
    {
        var tex = new Texture2D(16, 16, TextureFormat.RGBA32, false);
        tex.hideFlags = HideFlags.HideAndDontSave;
        tex.wrapMode = TextureWrapMode.Clamp;
        for (int y = 0; y < 16; y++)
        for (int x = 0; x < 16; x++)
        {
            var delta = new Vector2(Mathf.Max(0, Mathf.Abs(x - 7.5f) - 8 + radius),
                Mathf.Max(0, Mathf.Abs(y - 7.5f) - 8 + radius));
            Color c = color;
            if (radius > 0) c.a *= Mathf.Clamp01(radius + .5f - delta.magnitude);
            tex.SetPixel(x, y, c);
        }
        tex.Apply(false, true);
        textures.Add(tex);
        return tex;
    }

    Texture2D Check(bool enabled)
    {
        // Preserve the 16 px indicator with a transparent stretchable trailing column.
        var tex = new Texture2D(18, 23, TextureFormat.RGBA32, false);
        tex.hideFlags = HideFlags.HideAndDontSave;
        tex.wrapMode = TextureWrapMode.Clamp;
        for (int y = 0; y < 23; y++)
        for (int x = 0; x < 18; x++)
        {
            float r = Mathf.Max(Mathf.Abs(x - 7.5f), Mathf.Abs(y - 11));
            Color c = Color.clear;
            if (r <= 7.5f)
            {
                c = enabled ? new Color32(29, 78, 167, 255) : r >= 6 ? Muted : Ink;
                float line = x <= 6 ? 14 - x : x + 2;
                if (enabled && x >= 3 && x <= 12 && Mathf.Abs(y-line) <= 1) c = Color.white;
            }
            tex.SetPixel(x, y, c);
        }
        tex.Apply(false, true);
        textures.Add(tex);
        return tex;
    }

    static void Paint(GUIStyleState state, Texture2D tile, Color color)
    {
        state.background = tile;
        state.scaledBackgrounds = null;
        state.textColor = color;
    }

    static GUIStyle Label(int size, Color color, TextAnchor anchor)
    {
        var style = new GUIStyle {fontSize = size, alignment = anchor, stretchWidth = true};
        style.normal.textColor = color;
        return style;
    }

    void Build(Font font)
    {
        skin = Object.Instantiate(GUI.skin);
        skin.hideFlags = HideFlags.HideAndDontSave;
        skin.font = font;
        var soft = Tile(new Color32(37, 54, 81, 255));
        var hover = Tile(new Color32(49, 77, 120, 255));
        var accent = Tile(new Color32(25, 71, 153, 255));
        var bright = Tile(new Color32(35, 90, 177, 255));
        var button = skin.button;
        button.border = new RectOffset(6,6,6,6);
        button.margin = new RectOffset(3,3,3,3);
        button.padding = new RectOffset(5,5,3,3);
        button.fontSize = 14;
        button.fixedHeight = 31;
        button.stretchWidth = true;
        Paint(button.normal, soft, Text);
        Paint(button.hover, hover, Color.white);
        Paint(button.focused, hover, Text);
        Paint(button.active, bright, Color.white);
        Paint(button.onNormal, accent, Color.white);
        Paint(button.onHover, bright, Color.white);
        Paint(button.onActive, bright, Color.white);
        Paint(button.onFocused, accent, Color.white);
        primary = new GUIStyle(button) {fontStyle = FontStyle.Bold, fixedHeight = 31};
        Paint(primary.normal, accent, Color.white);
        Paint(primary.hover, bright, Color.white);
        Paint(primary.focused, bright, Color.white);
        skin.box = new GUIStyle {
            border = new RectOffset(7,7,7,7), padding = new RectOffset(12,12,10,10),
            normal = {background = Tile(new Color32(12, 23, 43, 249), 7)}
        };
        skin.label = Label(14, Text, TextAnchor.MiddleLeft);
        skin.label.wordWrap = true;
        skin.label.margin = new RectOffset(3,3,3,3);
        skin.label.padding = new RectOffset(0,0,2,2);
        skin.toggle.fontSize = 14;
        skin.toggle.border = new RectOffset(17,0,0,0);
        skin.toggle.padding = new RectOffset(22,2,0,0);
        var off = Check(false);
        var on = Check(true);
        Paint(skin.toggle.normal, off, Muted);
        Paint(skin.toggle.hover, off, Text);
        Paint(skin.toggle.active, off, Text);
        Paint(skin.toggle.focused, off, Text);
        Paint(skin.toggle.onNormal, on, Ice);
        Paint(skin.toggle.onHover, on, Text);
        Paint(skin.toggle.onFocused, on, Text);
        Paint(skin.toggle.onActive, on, Text);
        skin.toggle.fixedHeight = 23;
        skin.toggle.alignment = TextAnchor.MiddleLeft;
        skin.textField.fontSize = 14;
        skin.textField.fixedHeight = 30;
        skin.textField.alignment = TextAnchor.MiddleLeft;
        skin.textField.padding = new RectOffset(8,8,3,3);
        skin.textField.border = new RectOffset(6,6,6,6);
        Paint(skin.textField.normal, soft, Text);
        Paint(skin.textField.focused, hover, Color.white);
        skin.horizontalSlider.normal.background = Tile(new Color32(64, 90, 134, 255), 2);
        skin.horizontalSliderThumb.normal.background = Tile(Ice);
        Clock = Label(22, Text, TextAnchor.MiddleLeft);
        Clock.fontStyle = FontStyle.Bold;
        Caption = Label(13, Muted, TextAnchor.MiddleLeft);
        Caption.wordWrap = true;
        Value = Label(13, Ice, TextAnchor.MiddleRight);
        Card = new GUIStyle(skin.box) {
            normal = {background = Tile(new Color32(21, 38, 65, 255))},
            padding = new RectOffset(9,9,6,6), margin = new RectOffset(3,3,3,3)
        };
        heading = Label(19, Text, TextAnchor.MiddleLeft);
        heading.fontStyle = FontStyle.Bold;
        badge = Label(13, Ice, TextAnchor.MiddleRight);
        section = Label(13, Ice, TextAnchor.MiddleLeft);
        section.fixedHeight = 26;
        section.margin = new RectOffset(3,3,5,1);
        feedLabel = Label(14, Text, TextAnchor.MiddleLeft);
        feedLabel.font = font;
    }

    public static void Fill(Rect rect,Color color)
    {
        var old=GUI.color;
        GUI.color=color;
        GUI.DrawTexture(rect,Texture2D.whiteTexture);
        GUI.color=old;
    }

    public void BeginSheet(Font font)
    {
        if(!skin) Build(font);
        previous=GUI.skin;
        GUI.skin=skin;
        Fill(new Rect(0,0,Screen.width,Screen.height),Ink);
    }

    public void EndSheet() => GUI.skin=previous;

    public void BeginFocus(Font font,Rect safe)
    {
        if(!skin) Build(font);
        previous=GUI.skin;
        matrix=GUI.matrix;
        GUI.skin=skin;
        float scale=Mathf.Min(1,safe.width/470);
        GUI.matrix=matrix*Matrix4x4.Scale(new Vector3(scale,scale,1));
        GUILayout.BeginArea(new Rect(safe.x/scale,safe.y/scale,safe.width/scale,58),skin.box);
        GUILayout.BeginHorizontal();
    }

    public void Begin(PatrolLayout layout, Font font, string title, string state)
    {
        if (!skin) Build(font);
        previous = GUI.skin;
        matrix = GUI.matrix;
        GUI.skin = skin;
        GUI.matrix = matrix * Matrix4x4.Scale(new Vector3(layout.Scale,layout.Scale,1));
        GUILayout.BeginArea(layout.Panel, skin.box);
        GUILayout.BeginHorizontal(GUILayout.Height(32));
        GUILayout.Label(title, heading);
        GUILayout.Label(state, badge);
        GUILayout.EndHorizontal();
        GUILayout.Space(5);
    }

    public void Section(string text) => GUILayout.Label(text, section);

    public void End()
    {
        GUILayout.EndArea();
        GUI.matrix = matrix;
        GUI.skin = previous;
    }

    public void FeedHeader(Rect image, float scale, int index, string name, bool selected)
    {
        var rect = new Rect(image.x, image.y - 30 * scale, image.width, 30 * scale);
        var saved = GUI.color;
        GUI.color = Ink;
        GUI.DrawTexture(rect, Texture2D.whiteTexture);
        GUI.color = selected ? Ice : new Color32(65, 105, 173, 255);
        GUI.DrawTexture(new Rect(rect.x,rect.y,4 * scale,rect.height),Texture2D.whiteTexture);
        GUI.color = saved;
        rect.xMin += 12 * scale;
        feedLabel.fontSize = Mathf.RoundToInt(14 * scale);
        feedLabel.normal.textColor = selected ? Ice : Text;
        GUI.Label(rect, rect.width < 124*scale ? name : $"0{index+1}    {name}镜头", feedLabel);
        if(rect.width>188*scale)
        {
            feedLabel.alignment=TextAnchor.MiddleRight;
            feedLabel.fontSize=Mathf.RoundToInt(12*scale);
            rect.xMax-=10*scale;
            GUI.Label(rect,selected?"正在主屏显示":"点击切换",feedLabel);
            feedLabel.alignment=TextAnchor.MiddleLeft;
        }
        if(selected)
        {
            var edge=new Color32(97,161,255,255);
            Fill(new Rect(image.x-2,image.y,2,image.height),edge);
            Fill(new Rect(image.xMax,image.y,2,image.height),edge);
            Fill(new Rect(image.x-2,image.yMax,image.width+4,2),edge);
        }
    }

    public void Release()
    {
        foreach (var tex in textures) Object.Destroy(tex);
        textures.Clear();
        if (skin) Object.Destroy(skin);
    }
}
