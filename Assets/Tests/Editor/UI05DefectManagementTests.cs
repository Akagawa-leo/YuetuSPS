using System;
using System.IO;
using NUnit.Framework;
using UnityEngine;

public sealed class UI05DefectManagementTests
{
    [Test]
    public void ImporterRejectsCsvImagesModelWeightsAndMalformedJson()
    {
        string dir = Path.Combine(Application.dataPath, "../LocalData/MergeChecks/UI05Import_" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        try
        {
            string csv = Path.Combine(dir, "observations.csv");
            string png = Path.Combine(dir, "trigger-Right.png");
            string onnx = Path.Combine(dir, "best.onnx");
            string badJson = Path.Combine(dir, "broken.json");
            string taskJson = Path.Combine(dir, "T001.json");
            string emptyItems = Path.Combine(dir, "empty.json");
            string badDay = Path.Combine(dir, "badday.json");
            string badCoord = Path.Combine(dir, "badcoord.json");

            File.WriteAllText(csv, "id,day\no1,2026-01-02\n");
            File.WriteAllBytes(png, new byte[] { 137, 80, 78, 71 });
            File.WriteAllBytes(onnx, new byte[] { 1, 2, 3, 4 });
            File.WriteAllText(badJson, "{ not valid json");
            File.WriteAllText(taskJson, "{\"taskId\":\"T001\",\"day\":2}");
            File.WriteAllText(emptyItems, "{\"experiment\":\"C01-empty\",\"items\":[]}");
            File.WriteAllText(badDay, "{\"experiment\":\"C01-d\",\"items\":[{\"id\":\"M001\",\"type\":\"裂缝\",\"wall\":\"右墙\",\"metres\":18,\"heightOrX\":3.2,\"firstDay\":25}]}");
            File.WriteAllText(badCoord, "{\"experiment\":\"C01-c\",\"items\":[{\"id\":\"M001\",\"type\":\"裂缝\",\"wall\":\"右墙\",\"metres\":99,\"heightOrX\":3.2,\"firstDay\":2}]}");

            Assert.IsFalse(PlanFileImporter.ValidateFile(csv, 30, null, out _, out string err));
            StringAssert.Contains("导出数据表", err);

            Assert.IsFalse(PlanFileImporter.ValidateFile(png, 30, null, out _, out err));
            StringAssert.Contains("照片", err);

            Assert.IsFalse(PlanFileImporter.ValidateFile(onnx, 30, null, out _, out err));
            StringAssert.Contains("模型权重", err);

            Assert.IsFalse(PlanFileImporter.ValidateFile(badJson, 30, null, out _, out err));
            Assert.IsNotEmpty(err);

            Assert.IsFalse(PlanFileImporter.ValidateFile(taskJson, 30, null, out _, out err));
            StringAssert.Contains("items", err);

            Assert.IsFalse(PlanFileImporter.ValidateFile(emptyItems, 30, null, out _, out err));
            StringAssert.Contains("0 处", err);

            Assert.IsFalse(PlanFileImporter.ValidateFile(badDay, 15, null, out _, out err));
            StringAssert.Contains("超出当前实验周期", err);

            Assert.IsFalse(PlanFileImporter.ValidateFile(badCoord, 30, null, out _, out err));
            StringAssert.Contains("超界", err);
        }
        finally
        {
            if (Directory.Exists(dir)) Directory.Delete(dir, true);
        }
    }

    [Test]
    public void ImporterAcceptsValidSchemeJsonWithReadablePreview()
    {
        string dir = Path.Combine(Application.dataPath, "../LocalData/MergeChecks/UI05ImportOk_" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        try
        {
            string okPath = Path.Combine(dir, "C01-20261229-120000-001-a1b2c3.json");
            File.WriteAllText(okPath,
                "{\"experiment\":\"C01-20261229-120000-001-a1b2c3\",\"evolution\":\"site-v1\",\"items\":[" +
                "{\"id\":\"M001\",\"type\":\"裂缝\",\"wall\":\"右墙\",\"metres\":18,\"heightOrX\":3.2,\"sizeScale\":1.35,\"firstDay\":2}," +
                "{\"id\":\"M002\",\"type\":\"渗水\",\"wall\":\"左墙\",\"metres\":24,\"heightOrX\":3.4,\"sizeScale\":1,\"firstDay\":5}]}");

            Assert.IsTrue(PlanFileImporter.ValidateFile(okPath, 30, null, out var preview, out string err), err);
            Assert.IsNotNull(preview);
            Assert.AreEqual(2, preview.itemCount);
            Assert.AreEqual(2, preview.itemSummaries.Count);
            StringAssert.Contains("1.35×", preview.itemSummaries[0]);
            StringAssert.Contains("左墙", preview.itemSummaries[1]);
        }
        finally
        {
            if (Directory.Exists(dir)) Directory.Delete(dir, true);
        }
    }

    [Test]
    public void RandomPreviewComputesDeterministicDistributionWithoutSceneObjects()
    {
        var a = RandomMonth.ComputePreview(null, 82631, 12, 15);
        var b = RandomMonth.ComputePreview(null, 82631, 12, 15);
        Assert.AreEqual(12, a.totalCount);
        Assert.AreEqual(6, a.leftCount);
        Assert.AreEqual(6, a.rightCount);
        Assert.AreEqual(6, a.crackCount);
        Assert.AreEqual(6, a.waterCount);
        Assert.AreEqual(a.siteLines.Count, b.siteLines.Count);
        for (int i = 0; i < a.siteLines.Count; i++)
            Assert.AreEqual(a.siteLines[i], b.siteLines[i]);
        Assert.GreaterOrEqual(a.minDay, 1);
        Assert.LessOrEqual(a.maxDay, 15);

        // Short 3-day horizon keeps random onset days inside 1..3
        var short3 = RandomMonth.ComputePreview(null, 82631, 8, 3);
        Assert.AreEqual(8, short3.totalCount);
        Assert.LessOrEqual(short3.maxDay, 3);
    }
}
