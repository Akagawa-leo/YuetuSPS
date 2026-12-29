using System;
using System.IO;
using UnityEngine;

/// <summary>
/// A04 zero-leakage paired training/validation/test capture for the upgraded RGB side-wall neural segmenter.
/// Renders 384x384 native RGB tiles across BOTH Left (cable-tray) and Right tunnel walls covering:
/// - Hard clean negatives (pipes, brackets, ring joints, bolts, off-grid shifts)
/// - A01 SiteCrackMesh real curved/branched cracks (diverse seeds, early to mature)
/// - CrackLabView hairline cracks
/// - Seepage patches (tiny early-onset M002/W001 scale up to mature, warped & unwarped)
/// - A02 coupled crack + seepage rendered simultaneously with multi-label occlusion-aware ground-truth masks.
/// Strictly disjoint spatial splits exclude fixed evaluation zones (16m, 22m, 30m, 36m).
/// </summary>
public static class A04TrainingCapture
{
    public const int TileSize = 384;
    public const int CropLeft = (960 - TileSize) / 2; // 288
    public const int CropTop = (540 - TileSize) / 2;  // 78

    static readonly float[][] TrainRanges =
    {
        new[] { 2.5f, 13.2f },
        new[] { 18.6f, 19.7f },
        new[] { 24.3f, 27.6f },
        new[] { 32.4f, 33.7f },
        new[] { 41.5f, 43.8f },
    };

    static Mesh MakeWarpedQuad(float bend, float phase, bool mirror)
    {
        const int n = 20;
        var verts = new Vector3[(n + 1) * 2];
        var uvs = new Vector2[(n + 1) * 2];
        var tris = new int[n * 6];
        for (int j = 0; j <= n; j++)
        {
            float v = j / (float)n;
            float shift = bend * Mathf.Sin(v * 8f + phase);
            float warp = 1f + 0.13f * Mathf.Cos(v * 9f + phase);
            for (int k = 0; k < 2; k++)
            {
                verts[j * 2 + k] = new Vector3((k - 0.5f) * warp + shift, v - 0.5f, 0f);
                uvs[j * 2 + k] = new Vector2(mirror ? 1f - k : k, v);
            }
            if (j < n)
            {
                int a = 2 * j, t = j * 6;
                tris[t] = a; tris[t + 1] = a + 2; tris[t + 2] = a + 1;
                tris[t + 3] = a + 1; tris[t + 4] = a + 2; tris[t + 5] = a + 3;
            }
        }
        var m = new Mesh();
        m.SetVertices(verts);
        m.SetUVs(0, uvs);
        m.SetTriangles(tris, 0);
        m.RecalculateNormals();
        m.RecalculateBounds();
        return m;
    }

    public static void Run(ThreeDayReplay replay)
    {
        string dir = Path.GetFullPath(Path.Combine(Application.dataPath, "../LocalData/A04"));
        Directory.CreateDirectory(dir);
        string outPath = Path.Combine(dir, "train_pairs.bin");

        var rig = replay.Rig;
        var placement = replay.GetComponent<WallPlacement>();
        var rng = new System.Random(202604);
        float Range(float lo, float hi) => lo + (hi - lo) * (float)rng.NextDouble();

        // Pre-solve a diverse bank of 12 real CrackLabV4 morphologies (6 dry + 6 coupled) with independent z/height seeds.
        var dryBank = new SiteEvolution.Result[6];
        var cplBank = new SiteEvolution.Result[6];
        float[] bankZ = { 5.3f, 11.7f, 19.1f, 25.4f, 33.1f, 40.9f };
        float[] bankH = { 2.7f, 3.5f, 4.1f, 2.9f, 3.8f, 3.1f };
        for (int b = 0; b < 6; b++)
        {
            dryBank[b] = SiteEvolution.SolveDetailed(b % 2, bankZ[b], bankH[b], 0, false, 1f, false);
            cplBank[b] = SiteEvolution.SolveDetailed(b % 2, bankZ[b] + 0.37f, bankH[b] - 0.25f, 0, false, 1f, true);
        }
        Debug.Log("A04_BANK_READY dry=6 coupled=6");

        // Temporary procedural defect actors (destroyed cleanly on exit).
        var crackGo = new GameObject("A04TrainCrack");
        crackGo.AddComponent<MeshFilter>();
        var crackRend = crackGo.AddComponent<MeshRenderer>();
        var crackMesh = SiteCrackMesh.Attach(crackRend, dryBank[0].morphology);

        var cplWetGo = new GameObject("A04TrainCoupledWet");
        cplWetGo.AddComponent<MeshFilter>();
        var cplWetRend = cplWetGo.AddComponent<MeshRenderer>();
        var cplWetMesh = SiteSeepageMesh.Attach(cplWetRend, cplBank[0].morphology, cplBank[0].coupling, cplBank[0].seed);

        var patchGo = new GameObject("A04TrainSeepagePatch");
        var patchFilter = patchGo.AddComponent<MeshFilter>();
        var patchRend = patchGo.AddComponent<MeshRenderer>();
        var baseQuadMesh = replay.water.GetComponent<MeshFilter>().sharedMesh;
        patchFilter.sharedMesh = baseQuadMesh;
        patchRend.sharedMaterial = replay.water.sharedMaterial;

        var warpedMeshes = new Mesh[4];
        for (int i = 0; i < warpedMeshes.Length; i++)
            warpedMeshes[i] = MakeWarpedQuad(Range(-0.14f, 0.14f), Range(0f, 6.28f), i % 2 == 1);

        replay.Show(2, 0);
        replay.SuppressFixedDefects = true;
        replay.Bridge.SetCrackLabEnabled(true);
        rig.Enter();

        var hair = replay.Bridge.CrackLabView;
        var hairTr = hair.transform;
        var tex = new Texture2D(TileSize, TileSize, TextureFormat.RGB24, false);
        var oldRt = RenderTexture.active;

        byte[] Capture(Camera cam)
        {
            cam.Render();
            RenderTexture.active = cam.targetTexture;
            // RenderTexture ReadPixels y=0 is bottom; center crop (288, 78, 384, 384) is symmetric vertically too!
            tex.ReadPixels(new Rect(CropLeft, CropTop, TileSize, TileSize), 0, 0);
            tex.Apply();
            return tex.GetRawTextureData();
        }

        float PickZ(int split, int kind, bool left)
        {
            if (split == 0)
            {
                // Oversample Left-wall metallic cable-bracket zone (z ~ 5.5..9.5m) on clean negatives
                // so the network learns to reject metallic bracket reflections with zero seepage FP.
                if (kind == 0 && left && rng.NextDouble() < 0.35)
                    return Range(5.2f, 9.5f);
                var r = TrainRanges[rng.Next(TrainRanges.Length)];
                return Range(r[0], r[1]);
            }
            if (split == 1)
            {
                // Disjoint validation spans both clean concrete (44.2..47.8m) and unseen bracket #3 (38.2..41.2m).
                if (kind == 0 && left && rng.NextDouble() < 0.40)
                    return Range(38.2f, 41.2f);
                return Range(44.2f, 47.8f);
            }
            return Range(48.2f, 52.0f);
        }

        // 1600 total: 1200 train, 200 val, 200 test.
        // Kind distribution (cycle of 20): 6 clean(0), 5 A01 crack(1), 2 hairline(2), 4 seepage(3), 3 coupled(4).
        int[] kindCycle = { 0, 1, 3, 4, 0, 1, 2, 3, 0, 1, 4, 3, 0, 1, 2, 0, 3, 4, 1, 0 };
        int totalSamples = 1600;
        int[] counts = new int[5];

        try
        {
            using var stream = new BinaryWriter(File.Create(outPath));
            var mask = new byte[TileSize * TileSize];
            for (int i = 0; i < totalSamples; i++)
            {
                int split = i < 1200 ? 0 : i < 1400 ? 1 : 2;
                int kind = kindCycle[i % kindCycle.Length];
                bool left = (i / 2) % 2 == 1;
                float z = PickZ(split, kind, left);
                float fov = Range(55f, 64f);

                replay.Seek(ReplayGrowth.Day + z / InspectionRig.Speed);
                var cam = rig.Feed(left ? 1 : 2);
                cam.fieldOfView = fov;

                // Clean background render first
                crackGo.SetActive(false);
                cplWetGo.SetActive(false);
                patchGo.SetActive(false);
                hair.gameObject.SetActive(false);
                var bg = Capture(cam);

                byte[] finalImg = bg;
                Array.Clear(mask, 0, mask.Length);

                if (kind != 0)
                {
                    float targetZ = Mathf.Clamp(z + Range(-0.95f, 0.95f), 1.5f, 54.0f);
                    float targetY = Range(2.55f, 4.25f);
                    var surface = left ? WallPlacement.Surface.Left : WallPlacement.Surface.Right;
                    bool resolved = placement.Resolve(surface, targetZ, targetY, out var hit);
                    if (!resolved)
                        resolved = placement.Resolve(surface, z, 3.4f, out hit);

                    if (resolved)
                    {
                        var wallRot = Quaternion.LookRotation(-hit.normal, Vector3.up);
                        if (kind == 1) // A01 SiteCrackMesh crack
                        {
                            var res = dryBank[rng.Next(dryBank.Length)];
                            float angle = Range(-20f, 20f);
                            bool mirror = rng.Next(2) == 1;
                            float bend = Range(-0.12f, 0.12f);
                            float phase = Range(0f, 6.28f);
                            float tw = Range(0.32f, 0.76f);
                            float th = Range(0.75f, 1.90f);
                            double simT = Range(0f, ReplayGrowth.End);
                            float frac = ReplayGrowth.At(res.keys, simT);
                            Vector3 centre = hit.point + hit.normal * 0.065f;

                            crackGo.SetActive(true);
                            crackGo.transform.rotation = wallRot * Quaternion.Euler(0, 0, angle);
                            crackMesh.Configure(res.morphology, mirror, bend, phase);
                            crackMesh.Render(simT, centre, tw, th, frac);

                            finalImg = Capture(cam);
                            for (int p = 0; p < mask.Length; p++)
                            {
                                int o = p * 3;
                                int dg = bg[o + 1] - finalImg[o + 1];
                                int dr = bg[o] - finalImg[o];
                                if (dg >= 10 || dr >= 10) mask[p] = 1;
                            }
                        }
                        else if (kind == 2) // CrackLabView hairline crack
                        {
                            hair.gameObject.SetActive(true);
                            hair.FollowClock(Range(40f, 180f));
                            hairTr.position = hit.point + hit.normal * 0.055f;
                            hairTr.rotation = wallRot * Quaternion.Euler(0, 0, Range(-20f, 20f));
                            float sc = Range(1.1f, 1.95f);
                            hairTr.localScale = new Vector3(sc, sc, 1f);

                            finalImg = Capture(cam);
                            for (int p = 0; p < mask.Length; p++)
                            {
                                int o = p * 3;
                                int dg = bg[o + 1] - finalImg[o + 1];
                                int dr = bg[o] - finalImg[o];
                                if (dg >= 14 || dr >= 14) mask[p] = 1;
                            }
                        }
                        else if (kind == 3) // Seepage patch (early tiny M002/W001 scale up to mature)
                        {
                            bool smallEarly = rng.NextDouble() < 0.48;
                            float sx = smallEarly ? Range(0.24f, 0.56f) : Range(0.56f, 1.48f);
                            float sy = smallEarly ? Range(0.22f, 0.52f) : Range(0.52f, 1.42f);
                            bool useWarp = rng.NextDouble() < 0.45;
                            patchFilter.sharedMesh = useWarp ? warpedMeshes[rng.Next(warpedMeshes.Length)] : baseQuadMesh;
                            patchGo.SetActive(true);
                            patchGo.transform.position = hit.point + hit.normal * 0.055f;
                            patchGo.transform.rotation = wallRot * Quaternion.Euler(0, 0, Range(-36f, 36f));
                            patchGo.transform.localScale = new Vector3(sx, sy, 1f);

                            finalImg = Capture(cam);
                            for (int p = 0; p < mask.Length; p++)
                            {
                                int o = p * 3;
                                int gain = (finalImg[o + 2] - finalImg[o]) - (bg[o + 2] - bg[o]);
                                int blue = finalImg[o + 2] - finalImg[o];
                                int dg = bg[o + 1] - finalImg[o + 1];
                                if ((gain >= 3 && blue >= 1) || (gain >= 2 && blue >= 1 && dg >= 3))
                                    mask[p] = 2;
                            }
                        }
                        else if (kind == 4) // A02 Coupled Crack + Seepage simultaneously
                        {
                            var res = cplBank[rng.Next(cplBank.Length)];
                            float angle = Range(-16f, 16f);
                            float tw = Range(0.33f, 0.65f);
                            float th = Range(0.95f, 1.85f);
                            int bt = Math.Max(3600, res.coupling.breakthroughSecond);
                            double simT = Range(bt, ReplayGrowth.End);
                            float cFrac = ReplayGrowth.At(res.keys, simT);
                            float wFrac = ReplayGrowth.At(res.seepageKeys, simT);
                            Vector3 centre = hit.point + hit.normal * 0.065f;
                            var rot = wallRot * Quaternion.Euler(0, 0, angle);

                            // Render crack-only for exact crack mask
                            crackGo.SetActive(true);
                            crackGo.transform.rotation = rot;
                            crackMesh.Configure(res.morphology, false, 0f, 0f);
                            crackMesh.Render(simT, centre, tw, th, cFrac);
                            var imgCrack = Capture(cam);

                            // Render seepage-only for exact seepage mask
                            crackGo.SetActive(false);
                            cplWetGo.SetActive(true);
                            cplWetGo.transform.rotation = rot;
                            cplWetMesh.Configure(res.morphology, res.coupling, res.seed);
                            cplWetMesh.Render(simT, centre, tw, th, wFrac,
                                new Vector3(0.88f, 0.75f, 1f), hit.normal, crackMesh, true);
                            var imgWet = Capture(cam);

                            // Render combined image with BOTH crack + seepage active
                            crackGo.SetActive(true);
                            finalImg = Capture(cam);

                            for (int p = 0; p < mask.Length; p++)
                            {
                                int o = p * 3;
                                byte m = 0;
                                if ((bg[o + 1] - imgCrack[o + 1]) >= 10 || (bg[o] - imgCrack[o]) >= 10)
                                    m |= 1;
                                int gain = (imgWet[o + 2] - imgWet[o]) - (bg[o + 2] - bg[o]);
                                int blue = imgWet[o + 2] - imgWet[o];
                                int dg = bg[o + 1] - imgWet[o + 1];
                                if ((gain >= 3 && blue >= 1) || (gain >= 2 && blue >= 1 && dg >= 3))
                                    m |= 2;
                                mask[p] = m;
                            }
                        }
                    }
                    else
                    {
                        kind = 0;
                    }
                }

                counts[kind]++;
                stream.Write((byte)split);
                stream.Write((byte)kind);
                stream.Write(finalImg);
                stream.Write(mask);

                if ((i + 1) % 400 == 0)
                    Debug.Log($"A04_CAPTURE progress={i + 1}/{totalSamples}");
            }
        }
        finally
        {
            RenderTexture.active = oldRt;
            UnityEngine.Object.Destroy(tex);
            foreach (var wm in warpedMeshes) UnityEngine.Object.Destroy(wm);
            UnityEngine.Object.Destroy(crackGo);
            UnityEngine.Object.Destroy(cplWetGo);
            UnityEngine.Object.Destroy(patchGo);
            replay.SuppressFixedDefects = false;
            rig.Leave();
        }
        Debug.Log($"A04_TRAIN_CAPTURE_OK total={totalSamples} clean={counts[0]} a01={counts[1]} hair={counts[2]} seep={counts[3]} coupled={counts[4]} path={outPath}");
    }
}
