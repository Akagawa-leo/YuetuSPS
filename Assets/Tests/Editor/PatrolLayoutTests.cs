using NUnit.Framework;
using UnityEngine;

public class PatrolLayoutTests
{
    [TestCase(360, 720)]
    [TestCase(480, 320)]
    [TestCase(640, 360)]
    [TestCase(800, 450)]
    [TestCase(1024, 768)]
    [TestCase(1280, 720)]
    [TestCase(1366, 768)]
    [TestCase(1920, 1080)]
    [TestCase(2560, 1440)]
    [TestCase(3440, 1440)]
    [TestCase(3840, 2160)]
    public void ControlsAndThreeFeedsFitSafeArea(int width, int height)
    {
        var safe = new Rect(12, 20, width, height);
        var layout = new PatrolLayout(safe, 628);
        AssertInside(safe, layout.Pixels);
        Assert.That(layout.Pixels.height, Is.GreaterThan(150 * layout.Scale));
        Assert.That(layout.FeedWidth, Is.GreaterThanOrEqualTo(84));
        for (int i=0; i<3; i++)
        {
            var feed = layout.Feed(i);
            Assert.That(feed.width / feed.height, Is.EqualTo(16f/9).Within(.001));
            feed.yMin -= layout.Scale * 30;
            AssertInside(safe, feed);
            Assert.IsFalse(layout.Pixels.Overlaps(feed));
            for (int j=0; j<i; j++) Assert.IsFalse(feed.Overlaps(layout.Feed(j)));
        }
        var main=layout.MainArea(safe,true);
        var video=PatrolLayout.FitVideo(main);
        if(main.width>=160)
        {
            AssertInside(safe,video);
            Assert.That(video.width/video.height,Is.EqualTo(16f/9).Within(.001));
            Assert.IsFalse(video.Overlaps(layout.Pixels));
            for(int i=0;i<3;i++) Assert.IsFalse(video.Overlaps(layout.Feed(i)));
        }
        var form = new PatrolLayout(safe, 640, false);
        AssertInside(safe, form.Pixels);
        Assert.GreaterOrEqual(form.Pixels.height, layout.Pixels.height);
        Assert.AreEqual(form.Panel.width, PatrolLayout.Width);
    }

    static void AssertInside(Rect outer, Rect inner)
    {
        Assert.IsTrue(outer.Contains(inner.min));
        Assert.IsTrue(outer.Contains(inner.max));
    }
}
