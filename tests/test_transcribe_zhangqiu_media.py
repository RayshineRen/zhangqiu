import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import transcribe_zhangqiu_media as tzm  # noqa: E402


class TestTranscribeZhangqiuMedia(unittest.TestCase):
    def test_hotwords_and_initial_prompt_include_core_zhangqiu_terms(self):
        hotwords = tzm.build_zhangqiu_hotwords(["锦阳关", "明水古城"])
        self.assertLessEqual(len(hotwords), 160)
        for term in ("章丘", "百脉泉", "漱玉泉", "眼明泉", "伏鳌泉", "城子崖", "洛庄汉墓", "危山汉墓", "绣源河", "摩崖造像"):
            self.assertIn(term, hotwords)
        prompt = tzm.build_zhangqiu_initial_prompt(title="探访章丘百脉泉与东平陵", tags=["#章丘", "齐长城"])
        self.assertLessEqual(len(prompt), 80)
        self.assertIn("章丘", prompt)
        self.assertIn("探访章丘百脉泉与东平陵", prompt)

    def test_captured_year_and_city_place_guards(self):
        self.assertIsNone(tzm._extract_captured_year("展示2000年前的储钱罐和9000多年前遗迹"))
        self.assertEqual(tzm._extract_captured_year("2014年5月21日明水汇泉路"), 2014)
        self.assertNotIn("绣惠", tzm._discover_matched_places("回顾章丘城市发展与章丘城区商业大厦"))
        self.assertIn("绣惠", tzm._discover_matched_places("探访绣惠老县城与旧章丘城池"))
        self.assertIn("明水", tzm._discover_matched_places("龙泉国际广场与大润发商圈"))

    def test_classify_audio_isolates_image_note_bgm(self):
        img_meta = {"is_image_note": True, "duration_seconds": 37.3}
        meme_segs = [{"id": 1, "start": 0.0, "end": 11.4, "text": "我天天都喜欢骑着小摩托车到处乱窜"}]
        res = tzm.classify_audio_narration(img_meta, meme_segs)
        self.assertFalse(res["has_valid_narration"])
        self.assertEqual(res["audio_role"], "bgm_or_meme_non_narration")

        video_meta = {"is_image_note": False, "duration_seconds": 70.2}
        spoken_segs = [
            {"id": 1, "start": 0.0, "end": 19.2, "text": "这里就是大葱和铁锅的家乡，山东章丘，危山兵马俑很震撼。"}
        ]
        res2 = tzm.classify_audio_narration(video_meta, spoken_segs)
        self.assertTrue(res2["has_valid_narration"])
        self.assertEqual(res2["audio_role"], "narration")

    def test_postprocess_segments_fixes_attested_homophones_with_audit_trail(self):
        sample_segs = [
            {"id": 1, "start": 0.0, "end": 4.0, "text": "左边山东136区线,这一站,张秋。树浴泉和百卖泉。"},
            {"id": 2, "start": 4.0, "end": 8.0, "text": "野鸣泉、静鸣泉、浮熬泉,这里有城瓷崖和但可黑道碑。"},
            {"id": 3, "start": 8.0, "end": 12.0, "text": "洛庄汉木溜金铜当炉,维山汉木鸡骨陶涌,全城书房尝一尝入火烧。"},
            {"id": 4, "start": 12.0, "end": 18.0, "text": "山东病麻油、青铜编中、巨型涌动与磨牙造像,修园河旁厚哥物资城堡卢尾档。"},
        ]
        cleaned, summary = tzm.postprocess_segments(sample_segs, context_text="章丘旅行")
        merged = "\n".join(s["text"] for s in cleaned)
        for expected in (
            "走遍山东136区县",
            "章丘",
            "漱玉泉",
            "百脉泉",
            "眼明泉",
            "净明泉",
            "伏鳌泉",
            "城子崖",
            "蛋壳黑陶杯",
            "洛庄汉墓",
            "鎏金铜当卢",
            "危山汉墓",
            "击鼓陶俑",
            "泉城书房",
            "肉火烧",
            "兵马俑",
            "青铜编钟",
            "巨型溶洞",
            "摩崖造像",
            "绣源河",
            "霍格沃茨城堡",
            "芦苇荡",
        ):
            self.assertIn(expected, merged)
        for seg in cleaned:
            self.assertIn("raw_text", seg)
            self.assertIn("corrections", seg)
        self.assertTrue(any(c["from"] == "张秋" and c["to"] == "章丘" for c in summary))

    def test_postprocess_guards_real_yanggu_zhangqiu_town(self):
        segs = [{"id": 1, "start": 0.0, "end": 3.0, "text": "明代大运河流经阳谷县张秋镇。"}]
        cleaned, summary = tzm.postprocess_segments(segs)
        self.assertEqual(cleaned[0]["text"], "明代大运河流经阳谷县张秋镇。")
        self.assertEqual(summary, [])
        self.assertNotIn("raw_text", cleaned[0])

    def test_update_digest_markdown_transcript_spoken_and_bgm(self):
        md_spoken = (
            "# 标题\n\n## 核心摘要（Summary）\n- 摘要\n\n"
            "## 完整带时间戳逐字稿（Full Transcript）\n\n[00:00] 旧张秋病麻油。\n\n"
            "## 提取链接（URLs）\n- https://example.com\n"
        )
        updated, changed = tzm.update_digest_markdown_transcript(
            md_spoken,
            transcript_txt="[00:00] 新章丘兵马俑。\n",
            has_valid_narration=True,
            audio_role="narration",
            asr_corrections=[{"from": "张秋", "to": "章丘", "count": 1}],
        )
        self.assertTrue(changed)
        self.assertIn("[00:00] 新章丘兵马俑。", updated)
        self.assertNotIn("旧张秋病麻油", updated)
        self.assertIn("## 提取链接（URLs）", updated)

        # Preserve existing visual-slide descriptions for silent slideshows
        md_visual = (
            "# 图文\n\n## 完整带时间戳逐字稿（Full Transcript）\n\n"
            "**【图文关键帧与实景招牌精编】** 画面1：2016年章丘。\n\n"
            "## 提取链接（URLs）\n- https://example.com\n"
        )
        updated_v, changed_v = tzm.update_digest_markdown_transcript(
            md_visual,
            transcript_txt="",
            has_valid_narration=False,
            audio_role="bgm_or_meme_non_narration",
            asr_corrections=[],
        )
        self.assertFalse(changed_v)
        self.assertIn("图文关键帧与实景招牌精编", updated_v)

        # Replace raw BGM meme text on image notes without visual markers
        md_bgm = (
            "# 图文2\n\n## 完整带时间戳逐字稿（Full Transcript）\n\n"
            "[00:00] 我天天都喜欢骑着小摩托车到处乱窜\n\n"
            "## 提取链接（URLs）\n- https://example.com\n"
        )
        updated_b, changed_b = tzm.update_digest_markdown_transcript(
            md_bgm,
            transcript_txt="",
            has_valid_narration=False,
            audio_role="bgm_or_meme_non_narration",
            asr_corrections=[],
        )
        self.assertTrue(changed_b)
        self.assertIn("bgm_raw_segments", updated_b)
        self.assertNotIn("小摩托车", updated_b)

    def test_build_media_manifest_record_three_checks_and_entry_matching(self):
        with tempfile.TemporaryDirectory() as tmp:
            item_dir = Path(tmp)
            payload = {
                "metadata": {
                    "platform": "douyin",
                    "video_id": "7673550485040080485",
                    "source_url": "https://www.douyin.com/video/7673550485040080485?utm_source=copy",
                    "title": "2011年Flickr外国友人拍摄章丘百脉泉老照片",
                    "author": "Derrick",
                    "duration_seconds": 42.0,
                    "is_image_note": True,
                },
                "audio_role": "bgm_or_meme_non_narration",
                "has_valid_narration": False,
                "segments": [],
                "asr_corrections": [],
            }
            fake_entries = [
                {
                    "entry_id": "s001-baimaiquan-xiujiang-shuixi",
                    "title": "百脉泉群岩溶补给",
                    "canonical_places": ["明水", "百脉泉"],
                    "place_names": ["百脉泉"],
                }
            ]
            rec = tzm.build_media_manifest_record(
                item_id="20261129-093008-06-douyin-flickr",
                item_dir=item_dir,
                transcript_payload=payload,
                digest_text="2011年9月 Flickr Michael Jean 百脉泉公园",
                local_entries=fake_entries,
            )
            self.assertEqual(rec["captured_year"], 2011)
            self.assertIn("百脉泉", rec["canonical_places"])
            self.assertIn("s001-baimaiquan-xiujiang-shuixi", rec["candidate_entry_ids"])
            self.assertEqual(rec["three_checks"]["source_check"], "repost_trace_original_needed")
            self.assertEqual(rec["three_checks"]["license"], "copyrighted_reference_only")
            self.assertEqual(rec["three_checks"]["public_status"], "not_cleared")

    def test_retranscribe_item_dir_skip_whisper_isolates_image_note_and_backs_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            item_dir = Path(tmp)
            original = {
                "ok": True,
                "metadata": {
                    "platform": "douyin",
                    "video_id": "7265284518725078307",
                    "title": "2014年章丘明水汇泉路",
                    "is_image_note": True,
                    "duration_seconds": 206.4,
                },
                "segments": [{"id": 1, "start": 27.4, "end": 114.0, "text": "就在这一天,在这条街"}],
            }
            (item_dir / "transcript.json").write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
            res = tzm.retranscribe_item_dir(item_dir, skip_whisper=True)
            self.assertTrue((item_dir / "transcript.legacy_unfixed.json").is_file())
            self.assertFalse(res["payload"]["has_valid_narration"])
            self.assertEqual(res["payload"]["segments"], [])
            self.assertEqual(len(res["payload"]["bgm_raw_segments"]), 1)
            self.assertEqual((item_dir / "7265284518725078307.srt").read_text(encoding="utf-8"), "")


if __name__ == "__main__":
    unittest.main()
