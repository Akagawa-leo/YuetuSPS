from __future__ import annotations

import json
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from PIL import Image

from inspection_video.assets import build_index, resolve
from inspection_video.avatar import DisabledAvatar, LocalAlphaAvatarRenderer, SilentTimelineAudio
from inspection_video.contracts import VideoContractError, atomic_json, digest, validate_handoff, validate_storyboard
from inspection_video.handoff import export_handoff
from inspection_video.llm_planner import generate_storyboard_with_log
from inspection_video.planner import plan
from inspection_video.selection import choose, reshoot_action
from inspection_video.supplement import discover_gaps, supplement
from inspection_video.timeline import finalize, finalize_v2
from inspection_video.jobs import run as run_job


class VideoPipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.assets = self.root / "archive"
        for oid, day in (("obs1", "2026-01-02"), ("obs2", "2026-01-03")):
            folder = self.assets / f"obs-{oid}"
            folder.mkdir(parents=True)
            Image.new("RGB", (160, 120), (25, 65, 85)).save(folder / "photo.png")
            (folder / "record.json").write_text("{}", encoding="utf-8")
        self.report = self._report()

    def tearDown(self):
        self.temp.cleanup()

    def _obs(self, oid, day, value, decision):
        return {
            "id": oid, "task": "T1", "day": day, "capturedSec": 86400.0, "stoppedSec": 1.0,
            "frame": "F1", "camera": "right", "category": "crack", "category_group": "crack",
            "archive": "A-1", "decision": decision, "source": "inference", "wall": None,
            "wall_inferred": "right", "xM": 6.7, "yM": 2.9, "zM": 16.2, "confidence": .7,
            "lengthMm": value, "widthMm": None, "areaCm2": None, "coverage": "right-partial",
            "coverage_state": "partial", "coverage_evidence": None, "missingReason": "partial",
            "photo": f"obs-{oid}/photo.png", "stop_id": None, "calibration_version": None,
            "length_error_mm": None, "width_error_mm": None, "area_error_cm2": None,
            "camera_status": None,
        }

    def _report(self):
        return {
            "schema_version": "1.0", "experiment_id": "exp1", "archive_id": "A-1",
            "assessment_id": "AS-1", "baseline_day": "2026-01-02", "review_day": "2026-01-03",
            "fixture": False, "status": "partial", "versions": {"rules": "r1", "model": None, "knowledge": "k1"},
            "observed_facts": [self._obs("obs1", "2026-01-02", 1618.1, "new"), self._obs("obs2", "2026-01-03", 2124.9, "matched")],
            "changes": [{
                "metric": "length", "units": "mm", "status": "raw_only_not_comparable", "comparable": False,
                "baseline_observation_id": "obs1", "review_observation_id": "obs2",
                "baseline_value": 1618.1, "review_value": 2124.9, "raw_delta": 506.8, "trend": None,
                "trend_basis": None, "trend_reasons": ["coverage_partial"],
            }],
            "missing_evidence": [{"code": "coverage_partial", "blocking": True}],
            "followup_actions": ["在完整覆盖条件下复拍。"], "sources": [{"type": "rule_bundle", "ref": "r1"}],
            "day_findings": {"review": {"execution": "unknown"}},
        }

    def handoff(self):
        return export_handoff(self.report, self.assets)

    def test_export_is_traceable_and_preserves_not_comparable(self):
        doc = self.handoff()
        validate_handoff(doc)
        self.assertEqual(doc["status"], "partial")
        changes = [c for c in doc["claims"] if c["type"] == "historical_change"]
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]["status"], "unknown")
        self.assertIn("+506.8 mm", changes[0]["text"])
        self.assertIn("不可比，不判趋势", changes[0]["text"])
        self.assertEqual(changes[0]["measurements"][0]["measurement_status"], "raw_difference_not_trend")
        self.assertIsNone(changes[0]["measurements"][0]["error"])
        self.assertEqual(len({c["claim_id"] for c in doc["claims"]}), len(doc["claims"]))
        validate_storyboard(plan(doc, target_duration_seconds=120), doc)

    def test_missing_media_fails_closed(self):
        (self.assets / "obs-obs2" / "photo.png").unlink()
        with self.assertRaisesRegex(VideoContractError, "media_unavailable"):
            self.handoff()

    def test_escape_path_rejected(self):
        self.report["observed_facts"][0]["photo"] = "../../outside/photo.png"
        with self.assertRaisesRegex(VideoContractError, "path_escape"):
            self.handoff()

    def test_truth_fields_rejected(self):
        doc = self.handoff()
        doc["hidden_state"] = {"crack": 1}
        with self.assertRaisesRegex(VideoContractError, "forbidden_truth_field"):
            validate_handoff(doc)

    def test_gap_is_routed_once_and_bounded(self):
        doc = self.handoff()
        gaps = discover_gaps(doc)
        self.assertTrue(any(g["missing_field"] == "comparable_measurement" for g in gaps))
        calls = []
        responses = {}

        def responder(request):
            calls.append(request["request_id"])
            responses["count"] = responses.get("count", 0) + 1
            return {"status": "unavailable", "remaining_missing_fields": [request["missing_field"]]}

        result = supplement(doc, responder, max_rounds=2, request_limit=8)
        self.assertEqual(len(calls), len(set(calls)))
        self.assertTrue(result["degraded"])
        self.assertEqual(result["handoff"]["assessment_revision"], doc["assessment_revision"])

    def test_stale_supplement_revision_rejected(self):
        doc = self.handoff()

        def responder(request):
            return {"status": "accepted", "handoff": doc}

        result = supplement(doc, responder, max_rounds=1)
        self.assertTrue(any(row["status"] == "unavailable" and "advance revision" in row.get("reason", "") for row in result["requests"]))

    def test_plan_is_bounded_and_never_raises_risk(self):
        doc = self.handoff()
        planned = plan(doc, target_duration_seconds=90)
        self.assertLessEqual(planned["estimated_duration_seconds"], 90)
        self.assertFalse(planned["planner"]["llm_used"])
        self.assertFalse(planned["safety"]["risk_rating_allowed"])
        text = "\n".join(s["narration"] for s in planned["segments"])
        self.assertNotIn("安全等级", text)
        self.assertIn("不可比", text)
        for segment in planned["segments"][1:]:
            self.assertTrue(segment["claim_ids"])
            for claim_id in segment["claim_ids"]:
                claim = next(c for c in doc["claims"] if c["claim_id"] == claim_id)
                self.assertTrue(set(claim["evidence_ids"]) <= set(segment["required_evidence_ids"]))

    def test_unknown_asset_or_wrong_target_is_rejected(self):
        doc = self.handoff()
        index = build_index(doc)
        with self.assertRaisesRegex(VideoContractError, "source_required"):
            resolve(index)
        request = {"shot_id": "SHOT-X", "semantic_role": "observation_detail", "scene_time": "2026-01-03", "target": {"defect_id": "A-1"}, "view_constraints": {}}
        metrics = {"visibility": .9, "semantic_match": .9, "composition": .8, "stability": 1, "sharpness": .9, "target_visible": True, "collision": False}
        good = {"asset_id": "V1", "evidence_id": "E-obs2", "defect_id": "A-1", "source_kind": "inspection_image", "sim_time": "2026-01-03", "quality_metrics": metrics, "playability": "readable"}
        wrong = {**good, "asset_id": "V2", "sim_time": "2026-01-02", "evidence_id": "E-obs1"}
        allowed = [{"asset_id": "V1"}, {"asset_id": "V2"}]
        result = choose([wrong, good], request, allowed)
        self.assertEqual(result["selected_asset_ids"], ["V1"])
        self.assertIn("scene_time_mismatch", result["candidates"][0]["rejection_reasons"])
        self.assertEqual(reshoot_action(["target_not_visible"]), "change_azimuth_and_check_occlusion")
        self.assertEqual(reshoot_action(["target_mismatch"]), "reject_do_not_substitute")

    def test_bad_source_metrics_fail_closed(self):
        doc = self.handoff()
        index = build_index(doc)
        bad = dict(index["assets"][0], hash="0" * 64)
        index["assets"] = [bad]
        with self.assertRaisesRegex(VideoContractError, "media_hash_mismatch"):
            build_index(doc, [bad])

    def test_timeline_uses_actual_duration_and_blocks_wrong_source(self):
        doc = self.handoff()
        board = plan(doc, target_duration_seconds=120)
        index = build_index(doc)
        audio = SilentTimelineAudio().synthesize(board["segments"], self.root / "audio")
        choices = {}
        for segment in board["segments"]:
            for shot in segment["shot_requests"]:
                source = index["assets"][1] if "E-obs2" in segment["required_evidence_ids"] else None
                choices[shot["shot_id"]] = {"selected_asset_ids": [source["asset_id"]] if source else []}
        final = finalize(board, audio, index, choices)
        self.assertAlmostEqual(final["duration_seconds"], sum(a["duration_seconds"] for a in audio))
        self.assertEqual(final["avatar_status"], "not_connected")
        # A different-date image cannot stand in for the wrong claim.
        wrong_choices = {k: {"selected_asset_ids": ["V-obs1"]} for k in choices}
        with self.assertRaisesRegex(VideoContractError, "claim_evidence_mismatch"):
            finalize(board, audio, index, wrong_choices)

    def test_missing_illustration_never_uses_other_clip(self):
        doc = self.handoff()
        first = doc["evidence"][0]
        with self.assertRaises(VideoContractError):
            resolve({"assets": [first]}, evidence_id="E-missing")

    def test_disabled_avatar_is_not_a_success(self):
        with self.assertRaisesRegex(VideoContractError, "avatar_not_connected"):
            DisabledAvatar().submit("讲稿", {})

    def _preset(self, enabled=True):
        path = self.root / "VideoModelPreset.json"
        path.write_text(json.dumps({"enabled": enabled, "endpoint": "https://example.invalid/v1/chat/completions", "model": "test-model", "api_key_env": "YUETU_VIDEO_API_KEY"}), encoding="utf-8")
        return path

    def _required_llm_answer(self, doc, mutate=None):
        claims = sorted(doc["claims"], key=lambda c: c["claim_id"])
        aliases = {f"C{i:03d}": claim for i, claim in enumerate(claims, 1)}
        rows = []
        for index, (alias, claim) in enumerate(aliases.items(), 2):
            if claim["priority"] not in {"report_focus", "mandatory_limitation"}:
                continue
            rows.append({"segment_id": f"S{index:03d}", "narration": claim["text"], "claim_ids": [alias], "visual_goal": "显示对应证据"})
        if mutate:
            rows = mutate(rows)
        return json.dumps({"segments": rows}, ensure_ascii=False)

    def test_llm_planner_uses_aliases_and_binds_claims(self):
        doc = self.handoff()
        seen = []

        def transport(config, messages):
            seen.append(messages)
            return self._required_llm_answer(doc)

        board, log = generate_storyboard_with_log(
            doc, target_duration_seconds=120, mode="auto", preset_path=self._preset(),
            env={"YUETU_VIDEO_API_KEY": "test-secret"}, transport=transport,
        )
        self.assertEqual(log["status"], "available")
        self.assertEqual(board["planner"]["mode"], "llm_semantic")
        self.assertTrue(board["planner"]["llm_used"])
        self.assertTrue(all(s["claim_ids"] for s in board["segments"][1:]))
        payload = json.dumps(seen[0], ensure_ascii=False)
        for private in ("A-1", "obs1", "world_position", "media_ref", "defect_id", "photo.png", "test-secret"):
            self.assertNotIn(private, payload)
        self.assertIn("C001", payload)

    def test_llm_added_number_units_or_upgrade_falls_back(self):
        doc = self.handoff()
        cases = [
            (lambda rows: [dict(rows[0], narration=rows[0]["narration"] + " 预计扩展 999.9 mm。")] + rows[1:], "model_added_number"),
            (lambda rows: [dict(rows[0], narration=rows[0]["narration"] + " 属于安全等级三。")] + rows[1:], "model_upgraded_claim"),
            (lambda rows: rows[1:], "required_claim_omitted"),
        ]
        for mutate, reason in cases:
            content = self._required_llm_answer(doc, mutate)
            board, log = generate_storyboard_with_log(
                doc, target_duration_seconds=120, mode="llm", preset_path=self._preset(),
                env={"YUETU_VIDEO_API_KEY": "test-secret"}, transport=lambda c, m, body=content: body,
            )
            self.assertEqual(log["status"], "fallback", reason)
            self.assertIn(reason, log["reason"])
            self.assertFalse(board["planner"]["llm_used"])

    def test_llm_missing_key_or_disabled_never_calls_transport(self):
        doc = self.handoff()
        calls = []
        board, log = generate_storyboard_with_log(
            doc, preset_path=self._preset(enabled=False), env={}, transport=lambda c, m: calls.append(1),
        )
        self.assertEqual(log["reason"], "disabled")
        self.assertEqual(calls, [])
        board, log = generate_storyboard_with_log(
            doc, preset_path=self._preset(enabled=True), env={}, transport=lambda c, m: calls.append(1),
        )
        self.assertEqual(log["reason"], "missing_key")
        self.assertEqual(calls, [])
        self.assertFalse(board["planner"]["llm_used"])

    def test_llm_rewording_keeps_original_qualifications(self):
        doc = self.handoff()
        claims = sorted(doc["claims"], key=lambda c: c["claim_id"])
        aliases = {f"C{i:03d}": c for i, c in enumerate(claims, 1)}
        change_alias = next(a for a, c in aliases.items() if c["type"] == "historical_change")
        rows = []
        for index, (alias, claim) in enumerate(aliases.items(), 2):
            if alias == change_alias:
                rows.append({"segment_id": f"S{index:03d}", "narration": "两期记录长度有差异。", "claim_ids": [alias], "visual_goal": "同日对照"})
            elif claim["priority"] in {"report_focus", "mandatory_limitation"}:
                rows.append({"segment_id": f"S{index:03d}", "narration": claim["text"], "claim_ids": [alias], "visual_goal": "显示证据"})
        body = json.dumps({"segments": rows}, ensure_ascii=False)
        board, log = generate_storyboard_with_log(
            doc, target_duration_seconds=120, mode="llm", preset_path=self._preset(),
            env={"YUETU_VIDEO_API_KEY": "test-secret"}, transport=lambda c, m: body,
        )
        self.assertEqual(log["status"], "available")
        change = next(s for s in board["segments"] if "两期记录长度有差异" in s["narration"])
        self.assertIn("不可比，不判趋势", change["narration"])

    def test_v11_report_directs_v2_template_and_verifies(self):
        report = dict(self.report, schema_version="1.1", overall_analysis={
            "summary": "本档案不判增长或稳定。", "recheck_conditions": ["先补拍完整覆盖。"],
            "scope": "仅所选档案，不代表全线。",
        }, future_risk={
            "disclaimer": "条件性分析，不是概率预测。",
            "branches": [{"title": "现状延续（S0）", "condition": "若后续复测无可重复变化。",
                          "trackable_conditions": ["观察重复测量。"], "recheck_conditions": ["同位置同镜头复拍。"],
                          "escalation_conditions": ["持续变化则转专业复核。"]},
                         {"title": "证据不足", "condition": "若仍存在遮挡或未标定。",
                          "trackable_conditions": ["跟踪覆盖和标定。"], "recheck_conditions": ["补齐后重新研判。"],
                          "escalation_conditions": ["无法补齐时转人工复核。"]}],
        })
        doc = export_handoff(report, self.assets)
        cards = [c["report_card"] for c in doc["claims"] if c.get("report_card")]
        self.assertEqual([c["section"] for c in cards], ["overall", "risk", "risk"])
        self.assertEqual(cards[1]["rows"][0][1], "若后续复测无可重复变化。")
        board = plan(doc, target_duration_seconds=90)
        self.assertEqual(board["schema_version"], "2.0")
        self.assertEqual(board["planner"]["mode"], "v2_director")
        self.assertTrue(board["planner"]["verifier"]["ok"])
        chapters = [s["chapter"] for s in board["segments"]]
        self.assertEqual(chapters, ["hook", "question", "first_inspection", "second_inspection", "incomparable", "judgment", "scenarios", "action", "appendix"])
        shots = [sh for s in board["segments"] for sh in s["shots"]]
        self.assertTrue(12 <= len(shots) <= 20, len(shots))
        self.assertTrue(all(sh["duration_seconds"] <= 8.0 for sh in shots))
        # two risk branches in this fixture shorten the film; the real 3-branch report lands in 72-90s
        self.assertTrue(55 <= board["estimated_duration_seconds"] <= 90, board["estimated_duration_seconds"])
        # precise value stays on screen, spoken line uses the whitelist approximation
        question = board["segments"][1]["shots"][0]
        self.assertEqual(question["on_screen_value"]["text"], "+506.8 mm")
        self.assertIn("约半米", question["narration_sentences"][0]["text"])
        self.assertNotIn("506.8", question["narration_sentences"][0]["text"])
        # internal labels masked for the audience
        scenario_titles = [sh["subtitle"]["text"] for sh in board["segments"][6]["shots"]]
        self.assertIn("情景一 · 现状延续", scenario_titles)
        self.assertTrue(any("假设情景，尚未发生" in sh["labels"] for sh in board["segments"][6]["shots"]))
        everything = json.dumps(board, ensure_ascii=False)
        for internal in ("S0_CURRENT_CONTINUATION", "conditional_unverified", "future_risk", "report_card"):
            self.assertNotIn(internal, everything)

    def _v2_handoff(self):
        report = dict(self.report, schema_version="1.1", overall_analysis={
            "summary": "本档案不判增长或稳定。", "recheck_conditions": ["先补拍完整覆盖。"], "scope": "仅所选档案，不代表全线。",
        }, future_risk={
            "disclaimer": "条件性分析，不是概率预测。",
            "branches": [{"title": "现状延续（S0）", "condition": "若后续复测无可重复变化。",
                          "trackable_conditions": ["观察重复测量。"], "recheck_conditions": ["同位置同镜头复拍。"],
                          "escalation_conditions": ["持续变化则转专业复核。"]},
                         {"title": "受力条件变化（S1，待验证路径）", "condition": "若后续出现荷载变化。",
                          "trackable_conditions": ["跟踪荷载记录。"], "recheck_conditions": ["补充受力记录。"],
                          "escalation_conditions": ["确认后转专业复核。"]},
                         {"title": "证据不足或观测缺口（保守分支）", "condition": "若仍存在遮挡或未标定。",
                          "trackable_conditions": ["跟踪覆盖和标定。"], "recheck_conditions": ["补齐后重新研判。"],
                          "escalation_conditions": ["无法补齐时转人工复核。"]}],
        })
        return export_handoff(report, self.assets)

    def test_verifier_rejects_violations(self):
        from inspection_video.director import direct
        from inspection_video.verifier import verify_storyboard
        doc = self._v2_handoff()
        board = direct(doc, target_duration_seconds=90)
        self.assertTrue(verify_storyboard(board, doc)["ok"])
        cases = [
            ("untraceable_number", lambda b: b["segments"][1]["shots"][0]["narration_sentences"][0].__setitem__("text", "原始差值约 999.9 毫米。")),
            ("banned_vocabulary", lambda b: b["segments"][2]["shots"][0].__setitem__("labels", ["future_risk 字段"])),
            ("banned_identifier", lambda b: b["segments"][2]["shots"][0]["subtitle"].__setitem__("text", "缺陷 A-d9057a64a1a531fe")),
            ("trend_assertion_locked", lambda b: b["segments"][3]["shots"][0]["narration_sentences"][0].__setitem__("text", "裂缝确认增长。")),
            ("sentence_without_claim", lambda b: b["segments"][5]["shots"][0]["narration_sentences"][0].__setitem__("claim_ids", [])),
        ]
        for reason, mutate in cases:
            import copy
            broken = copy.deepcopy(board)
            mutate(broken)
            with self.assertRaisesRegex(VideoContractError, reason):
                verify_storyboard(broken, doc)

    def test_v2_timeline_is_sentence_level_and_bounded(self):
        from inspection_video.director import direct
        doc = self._v2_handoff()
        board = direct(doc, target_duration_seconds=90)
        index = build_index(doc)
        audio = SilentTimelineAudio().synthesize(board["segments"], self.root / "audio")
        final = finalize_v2(board, audio, index)
        self.assertAlmostEqual(final["duration_seconds"], board["estimated_duration_seconds"], places=1)
        cues = [cue for segment in final["segments"] for cue in segment["subtitles"]]
        self.assertTrue(cues)
        self.assertTrue(all(cue["sync"] == "sentence_level" for cue in cues))
        self.assertTrue(all(len(cue["text"]) <= 20 for cue in cues), [c["text"] for c in cues if len(c["text"]) > 20])
        for segment in final["segments"]:
            for shot in segment["shots"]:
                for source in shot["sources"]:
                    self.assertEqual(source["source_kind"], "inspection_image")
        unity = [sh for seg in final["segments"] for sh in seg["shots"] if sh["visual_type"] == "unity_demo"]
        self.assertTrue(unity and all(sh["fallback"] == "2d_coverage_animation" for sh in unity))

    def test_v2_llm_director_rewrite_is_verified(self):
        from inspection_video.director import direct
        doc = self._v2_handoff()
        calls = []

        def fake_ask(model, messages, schema):
            calls.append(messages)
            return {"order": [s["segment_id"] for s in direct(doc)["segments"]],
                    "shot_order": {}, "rewrites": [{"shot_id": "S006-01", "sentence_index": 0, "text": "目前还不能确认裂缝是否扩展。"}]}

        board, log = generate_storyboard_with_log(doc, target_duration_seconds=90, mode="llm", qwen_ask=fake_ask)
        self.assertEqual(log["status"], "available")
        self.assertEqual(board["planner"]["mode"], "v2_director_llm")
        self.assertTrue(board["planner"]["llm_used"])
        self.assertTrue(board["planner"]["verifier"]["ok"])
        self.assertIn("目前还不能确认裂缝是否扩展。", json.dumps(board, ensure_ascii=False))
        self.assertTrue(calls)
        sent = json.dumps(calls[0], ensure_ascii=False)
        for private in ("photo.png", "A-1", "world_position"):
            self.assertNotIn(private, sent)

    def test_v2_llm_bad_rewrite_falls_back_to_template(self):
        doc = self._v2_handoff()

        def fake_ask(model, messages, schema):
            from inspection_video.director import direct as _direct
            return {"order": [s["segment_id"] for s in _direct(doc)["segments"]],
                    "shot_order": {},
                    "rewrites": [{"shot_id": "S002-01", "sentence_index": 0, "text": "原始差值约 999.9 毫米，确认增长。"}]}

        board, log = generate_storyboard_with_log(doc, target_duration_seconds=90, mode="llm", qwen_ask=fake_ask)
        self.assertEqual(log["status"], "fallback")
        self.assertEqual(log["reason"], "verify_failed")
        self.assertEqual(board["planner"]["mode"], "v2_director")
        self.assertFalse(board["planner"]["llm_used"])

    def test_v2_llm_unavailable_falls_back_without_crashing(self):
        doc = self._v2_handoff()

        def broken_ask(model, messages, schema):
            raise OSError("connection refused")

        board, log = generate_storyboard_with_log(doc, target_duration_seconds=90, mode="auto", qwen_ask=broken_ask)
        self.assertEqual(log["status"], "fallback")
        self.assertEqual(board["planner"]["mode"], "v2_director")

    def test_jobs_wires_avatar_renderer_and_refuses_overwrite(self):
        class Speech:
            name = "test-wav"
            def synthesize(self, segments, output_dir):
                return [{"segment_id": s["segment_id"], "duration_seconds": 2.0, "audio_path": str(self.root / "voice.wav"), "mode": self.name, "narration": s["narration"]} for s in segments]
        speech = Speech()
        speech.root = self.root
        config = self.root / "avatar.json"
        config.write_text(json.dumps({"command": ["true"], "width": 300, "height": 300, "timeout_seconds": 1}), encoding="utf-8")
        report = self.root / "result.json"
        report.write_text(json.dumps(self.report), encoding="utf-8")
        output = self.root / "jobs"
        with mock.patch("inspection_video.jobs.render", return_value={"video": "stub.mp4"}) as mocked:
            result = run_job(report, self.assets, output, speech=speech, avatar_renderer_config=config)
        self.assertEqual(result["status"], "complete")
        self.assertIsInstance(mocked.call_args.kwargs["avatar_renderer"], LocalAlphaAvatarRenderer)
        self.assertIn("数字人逐帧校验通过", result["limitations"][0])
        with self.assertRaisesRegex(VideoContractError, "avatar_output_exists"):
            run_job(report, self.assets, output, speech=speech, avatar_renderer_config=config)

    def test_schema_files_exist_and_parse(self):
        schemas = Path(__file__).resolve().parents[1] / "schemas"
        for path in sorted(schemas.glob("*.schema.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["$schema"], "https://json-schema.org/draft/2020-12/schema")


if __name__ == "__main__":
    unittest.main()
