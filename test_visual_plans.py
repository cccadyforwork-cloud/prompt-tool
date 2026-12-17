import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import server


class VisualPlanTests(unittest.TestCase):
    def test_competitor_gallery_prefers_complete_payload_over_visible_thumbnails(self):
        app = (Path(__file__).parent / "app.js").read_text(encoding="utf-8")
        self.assertIn("const MAX_COMPETITOR_REFERENCE_IMAGES = 20;", app)
        start = app.index("function extractAmazonCompetitorImageCandidates(")
        end = app.index("function competitorVisionSupplement(", start)
        extractor = app[start:end]
        visible = 'readGallery(doc.querySelector("#altImages"));'
        hidden = "const initialGallery = amazonInitialGalleryItems(source);"
        self.assertIn(visible, extractor)
        self.assertIn(hidden, extractor)
        self.assertLess(extractor.index(hidden), extractor.index(visible))
        self.assertIn('if (!initialGallery.length) readGallery(doc.querySelector("#altImages"));', extractor)
        self.assertNotIn('readGallery(doc.querySelector("#altImages"));\n  const initialGallery', extractor)
        self.assertIn("const selectedCandidates = candidates;", app)
        self.assertIn('decision.keep === false ? "model_not_recommended"', app)
        self.assertNotIn("candidates.filter((candidate) => selectedUrls.has(candidate.url))", app)
        self.assertIn('analysisPurpose: "route02_review"', app)
        self.assertIn("applyCompetitorVisionSupplement(extractedProducts, result, targetIds, { includeVariantFields: true })", app)
        self.assertIn("async function completeAmazonCompetitorGalleryHtml(html, onProgress = null)", app)
        self.assertIn("if (remoteCount > localCount)", app)
        self.assertIn("const competitorHtml = await completeAmazonCompetitorGalleryHtml(uploadedCompetitorHtml", app)
        self.assertIn('共 <strong>${state.availableReferences.length}</strong> 张候选 · 已选 ${selectedCount}/${MAX_SELECTED_REFERENCES}', app)

    def test_four_panel_scene_images_require_short_scene_or_purpose_labels(self):
        app = (Path(__file__).parent / "app.js").read_text(encoding="utf-8")
        self.assertIn("function multiScenePanelLabelRule()", app)
        self.assertIn("exactly one concise 2-3 word English label inside each panel", app)
        self.assertIn("must name that panel's approved use scene or practical purpose", app)
        self.assertIn("horizontally centered at the bottom inside its own panel", app)
        self.assertIn("the bottom center of each upper panel, not the bottom of the overall canvas", app)
        self.assertIn("no top, corner, side, or floating label placement", app)
        self.assertIn("Use four distinct labels", app)
        self.assertNotIn("no scene title labels", app)

    def test_analysis_diagnostics_show_image_model_and_cache(self):
        app = (Path(__file__).parent / "app.js").read_text(encoding="utf-8")
        page = (Path(__file__).parent / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="analysisDiagnostics"', page)
        self.assertIn("function renderAnalysisDiagnostics(items = [])", app)
        self.assertIn("本次分析诊断：送检图片 ${imageCount} 张", app)
        self.assertIn('命中缓存 ${cacheHit}', app)

    def test_dimension_edits_do_not_invalidate_selling_point_plan(self):
        app = (Path(__file__).parent / "app.js").read_text(encoding="utf-8")
        self.assertIn('.filter(([key]) => key !== "productDimensions")', app)
        self.assertIn("delete product.dimensions", app)
        self.assertIn("visualPlanContextsMatch(JSON.parse(saved.signature), currentContext)", app)

    def plan(self, index=0, **changes):
        return dict(dict(groupIndex=index, status="ready", label="Useful Product Detail", goal="目标",
                         subject="主体", action="具体动作", composition="构图", basis="依据",
                         difference="区别", reason="", visual_prompt=f"Demonstration {index}", evidenceUrls=[]), **changes)

    def run_planner(self, plans, evidence=None, routes=None, groups=None):
        def response(value):
            return io.BytesIO(json.dumps({"output": [{"type": "message", "content": [
                {"type": "output_text", "text": json.dumps(value)}]}]}).encode())
        with patch.dict(server.os.environ, {"ARK_API_KEY": "ark-test"}), patch.object(
            server.urllib.request, "urlopen", return_value=response({"plans": plans})
        ) as urlopen:
            payload = {"groups": groups or [[f"claim {i}"] for i in range(len(plans))], "evidence": evidence or []}
            if routes is not None:
                payload["routes"] = routes
            result = server.create_visual_plans(payload)
            self.assertEqual(urlopen.call_count, 1)
            return result

    def test_self_audit_can_block_unsupported_implication(self):
        result, status = self.run_planner([self.plan(status="blocked", reason="没有各款性能排序的依据")])
        self.assertEqual(status, 200)
        self.assertEqual(result["plans"][0]["status"], "blocked")
        self.assertIn("性能排序", result["plans"][0]["reason"])

    def test_only_supplied_evidence_urls_survive(self):
        result, status = self.run_planner([self.plan(evidenceUrls=["https://source.example/image", "https://invented.example/image"])], evidence=[{"imageUrl": "https://source.example/image"}])
        self.assertEqual(status, 200)
        self.assertEqual(result["plans"][0]["evidenceUrls"], ["https://source.example/image"])

    def test_scene_and_product_only_routes_are_preserved(self):
        result, status = self.run_planner(
            [self.plan(), self.plan(1)],
            routes=["scene_use", "product_proof"],
        )
        self.assertEqual(status, 200)
        self.assertEqual([plan["route"] for plan in result["plans"]], ["scene_use", "product_proof"])

    def test_slots_can_plan_the_same_multi_claim_group_independently(self):
        claims = ["claim 1", "claim 2", "claim 3", "claim 4"]
        result, status = self.run_planner(
            [self.plan(), self.plan(1)],
            routes=["scene_use", "product_proof"],
            groups=[claims, claims],
        )
        self.assertEqual(status, 200)
        self.assertEqual([plan["visual_prompt"] for plan in result["plans"]], ["Demonstration 0", "Demonstration 1"])

    def test_self_audited_repair_is_used(self):
        repaired = self.plan(action="确认动作占主要画面", visual_prompt="Concrete supported action fills the frame")
        result, status = self.run_planner([repaired])
        self.assertEqual(status, 200)
        self.assertEqual(result["plans"][0]["action"], repaired["action"])

    def test_invalid_status_rejected(self):
        self.assertEqual(self.run_planner([self.plan(status="unknown")])[1], 502)

    def test_duplicate_demonstrations_rejected(self):
        self.assertEqual(self.run_planner([self.plan(), self.plan(1, visual_prompt="Demonstration 0")])[1], 502)

    def test_wrong_group_rejected(self):
        self.assertEqual(self.run_planner([self.plan(1)])[1], 502)

    def test_missing_action_rejected(self):
        self.assertEqual(self.run_planner([self.plan(action="")])[1], 502)

    def test_long_title_rejected(self):
        self.assertEqual(self.run_planner([self.plan(label="This title has too many words")])[1], 502)

    def test_invalid_groups_rejected_without_api(self):
        self.assertEqual(server.create_visual_plans({"groups": []})[1], 400)

    def test_competitor_planner_keeps_reference_images_separate_from_sku_facts(self):
        response = io.BytesIO(json.dumps({"output": [{"type": "message", "content": [
            {"type": "output_text", "text": json.dumps({"plans": [self.plan()]})}]}]}).encode())
        with patch.dict(server.os.environ, {"ARK_API_KEY": "ark-test"}), patch.object(
            server.urllib.request, "urlopen", return_value=response
        ) as urlopen:
            result, status = server.create_visual_plans({
                "groups": [["claim 0"]], "sourceRoute": "competitor", "evidence": [],
            })
        self.assertEqual(status, 200)
        self.assertEqual(result["plans"][0]["status"], "ready")
        body = json.loads(urlopen.call_args.args[0].data)
        instruction = body["input"][0]["content"][0]["text"]
        self.assertIn("Amazon COMPETITOR references", instruction)
        self.assertIn('"sourceRoute": "competitor"', instruction)


if __name__ == "__main__":
    unittest.main()
