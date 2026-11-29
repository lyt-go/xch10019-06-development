"""样本送检与分析受理的端到端领域测试（标准库 unittest，无第三方依赖）。

运行：cd backend && WORKBENCH_DB=runtime/test.sqlite3 .venv/bin/python -m unittest -v
"""
from __future__ import annotations

import os
import tempfile
import unittest


class SampleSubmissionFlowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        os.environ["WORKBENCH_DB"] = os.path.join(cls._tmp.name, "test.sqlite3")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()
        os.environ.pop("WORKBENCH_DB", None)

    def setUp(self) -> None:
        # 每个用例使用独立数据库，保证种子数据互不影响。
        os.environ["WORKBENCH_DB"] = os.path.join(self._tmp.name, f"{self.id().split('.')[-1]}.sqlite3")
        from app.store import Store  # 延迟导入，确保读取本用例的环境变量
        self.store = Store()
        from app.services.data_analysis import DataAnalysisService
        from app.services.genetic_sample import GeneticSampleService
        from app.services.sample_submission import SampleSubmissionService
        from app.services.temperature import evaluate_temperature
        self.submissions = SampleSubmissionService()
        self.analyses = DataAnalysisService()
        self.samples = GeneticSampleService()
        self.evaluate = evaluate_temperature

    # ---- 纯领域：合并、去重、临界一致 ------------------------------------
    def test_overlapping_intervals_merge_and_dedup(self) -> None:
        segments = [
            {"开始时间": "08:00", "结束时间": "08:08", "运输区间": "A"},
            {"开始时间": "08:06", "结束时间": "08:12", "运输区间": "B"},
            # 与第一条完全相同，重复提交只算一次。
            {"开始时间": "08:00", "结束时间": "08:08", "运输区间": "A-重复"},
        ]
        report = self.evaluate("血液样本", 13, segments)
        self.assertEqual(report["累计偏离时长（分钟）"], 12)
        self.assertEqual(len(report["合并后区间"]), 1)
        self.assertEqual(report["合并后区间"][0]["时长（分钟）"], 12)
        self.assertEqual(len(report["重复提交区间"]), 1)
        self.assertEqual(report["结论"], "未超限")
        # 合并区间保留两条来源记录，可追溯 12 分钟的来源。
        self.assertEqual(len(report["合并后区间"][0]["来源记录"]), 2)

    def test_threshold_boundary_is_consistent(self) -> None:
        # 13 分钟恰好等于阈值 -> 超限；差一分钟 -> 未超限。
        self.assertEqual(
            self.evaluate("血液样本", 13, [{"开始时间": "08:00", "结束时间": "08:13"}])["结论"],
            "超限",
        )
        self.assertEqual(
            self.evaluate("血液样本", 13, [{"开始时间": "08:00", "结束时间": "08:12"}])["结论"],
            "未超限",
        )

    def test_touching_intervals_merge(self) -> None:
        report = self.evaluate(
            "血液样本", 30,
            [{"开始时间": "08:00", "结束时间": "08:05"},
             {"开始时间": "08:05", "结束时间": "08:10"}],
        )
        self.assertEqual(len(report["合并后区间"]), 1)
        self.assertEqual(report["累计偏离时长（分钟）"], 10)

    def test_duplicate_interval_counted_once(self) -> None:
        # 同一条运输区间被重复提交三次，累计时长只按一次计算，不翻倍。
        segments = [
            {"开始时间": "09:00", "结束时间": "09:08", "运输区间": "同一区间"},
            {"开始时间": "09:00", "结束时间": "09:08", "运输区间": "同一区间-重复1"},
            {"开始时间": "09:00", "结束时间": "09:08", "运输区间": "同一区间-重复2"},
        ]
        report = self.evaluate("血液样本", 10, segments)
        self.assertEqual(report["累计偏离时长（分钟）"], 8)
        self.assertEqual(len(report["原始区间"]), 1)
        self.assertEqual(len(report["重复提交区间"]), 2)

    # ---- 完整业务场景：题面给定的 12 -> 15 分钟流程 ----------------------
    def test_full_scenario_submit_supplement_precheck_and_formal(self) -> None:
        entry, missing = self.submissions.create_entry({
            "送检单号": "SUB-T-01",
            "样本编号": "GENE-T-01",
            "样本类型": "血液样本",
            "采集人": "采集人甲",
            "送检日期": "2026-11-29",
            "阈值时长（分钟）": 13,
            "温度记录": [
                {"开始时间": "08:00", "结束时间": "08:08", "运输区间": "运输段一", "记录来源": "采集人随单"},
                {"开始时间": "08:06", "结束时间": "08:12", "运输区间": "运输段二", "记录来源": "采集人随单"},
            ],
        })
        self.assertEqual(missing, [])
        submission_id = entry["id"]
        # 送检时：合并为 08:00-08:12，累计 12 分钟，低于 13 分钟阈值。
        self.assertEqual(entry["累计偏离时长（分钟）"], 12)
        self.assertEqual(entry["温度结论"], "未超限")
        self.assertTrue(entry["可正式受理"] is False or entry["status"] == "待收件")

        # 收件。
        entry, message = self.submissions.run_action(submission_id, "分析员收件")
        self.assertTrue(message.endswith("已收件"))
        self.assertEqual(entry["status"], "已收件")

        # 未确认期间采集人补报 08:12-08:15，与既有区间首尾相接，合并为 15 分钟。
        entry, message = self.submissions.supplement_temperature(
            submission_id,
            [{"开始时间": "08:12", "结束时间": "08:15", "运输区间": "补报段", "记录来源": "采集人补报"}],
        )
        self.assertTrue(message.startswith("超限温度已补报"))
        self.assertEqual(entry["累计偏离时长（分钟）"], 15)
        self.assertEqual(entry["温度结论"], "超限")
        self.assertEqual(len(entry["合并后温度区间"]), 1)
        # 15 分钟的来源记录包含原始两段与补报段，可核对来源。
        sources = entry["合并后温度区间"][0]["来源记录"]
        self.assertEqual(len(sources), 3)
        self.assertTrue(any("补报段" in item for item in sources))

        # 收件后仍可发起预检查（预检查与正式结论分开保存）。
        entry, message = self.submissions.run_action(submission_id, "发起预检查")
        self.assertTrue(entry is not None, msg=message)
        self.assertTrue(entry["可开预检查"])
        precheck_id = entry["预检查记录"]["分析记录ID"]

        # 超限状态下不能直接正式受理。
        blocked, block_message = self.submissions.run_action(submission_id, "正式受理")
        self.assertIsNone(blocked)
        self.assertIn("超限复核", block_message)

        # 发起并通过超限/适用性复核。
        self.submissions.run_action(submission_id, "发起超限复核")
        passed, _ = self.submissions.run_action(submission_id, "适用性复核通过")
        self.assertEqual(passed["status"], "待正式受理")
        self.assertTrue(passed["可正式受理"])
        self.assertEqual(passed["正式受理来源单"], "SUB-T-01")

        # 从同一张送检单正式受理，建立正式分析记录。
        accepted, message = self.submissions.run_action(submission_id, "正式受理")
        self.assertEqual(accepted["status"], "已正式受理")
        formal_id = accepted["正式分析记录"]["分析记录ID"]
        self.assertNotEqual(precheck_id, formal_id)

        # 预检查记录不得签发正式结论。
        precheck = self.analyses.get_entry(precheck_id)
        self.assertEqual(precheck["受理类别"], "预检查")
        denied, deny_message = self.analyses.run_action(precheck_id, "签发正式结论")
        self.assertIsNone(denied)
        self.assertIn("预检查读数不得充作正式分析结论", deny_message)
        # 预检查只能存查。
        stored, _ = self.analyses.run_action(precheck_id, "预检查读数存查")
        self.assertEqual(stored["status"], "预检查已存")

        # 正式分析记录可识别温度依据与续办资格，并可签发正式结论。
        formal = self.analyses.get_entry(formal_id)
        self.assertEqual(formal["受理类别"], "正式分析")
        self.assertEqual(formal["温度依据"]["累计偏离时长（分钟）"], 15)
        self.assertIn("SUB-T-01", formal["续办资格说明"])
        issued, _ = self.analyses.run_action(formal_id, "签发正式结论")
        self.assertEqual(issued["status"], "正式结论已签发")

        # 跨模块写入已真实持久化：重新读取仍能查到预检查与正式分析两条记录。
        from app.store import store
        persisted = {row["id"]: row for row in store.rows("data_analysis")}
        self.assertIn(precheck_id, persisted)
        self.assertIn(formal_id, persisted)
        self.assertEqual(persisted[precheck_id]["受理类别"], "预检查")
        self.assertEqual(persisted[formal_id]["受理类别"], "正式分析")
        # 送检单上的两类记录与分析模块互相指向同一来源单。
        final_submission = self.submissions.get_entry(submission_id)
        linked_kinds = {item["受理类别"] for item in final_submission["关联分析记录"]}
        self.assertEqual(linked_kinds, {"预检查", "正式分析"})

    def test_failed_suitability_review_blocks_formal_issuance(self) -> None:
        entry, _ = self.submissions.create_entry({
            "送检单号": "SUB-T-02",
            "样本编号": "GENE-T-02",
            "样本类型": "组织样本",
            "阈值时长（分钟）": 5,
            "温度记录": [{"开始时间": "10:00", "结束时间": "10:10", "运输区间": "转运"}],
        })
        submission_id = entry["id"]
        self.submissions.run_action(submission_id, "分析员收件")
        self.submissions.run_action(submission_id, "发起超限复核")
        rejected, _ = self.submissions.run_action(submission_id, "适用性复核不通过")
        self.assertEqual(rejected["status"], "适用性复核不通过")
        self.assertFalse(rejected["可正式受理"])

        # 送检单层面不能正式受理。
        blocked, message = self.submissions.run_action(submission_id, "正式受理")
        self.assertIsNone(blocked)
        self.assertIn("不合格样本", message)

        # 即使绕过送检单直接造一条正式分析记录，签发时仍回查送检单并拦截。
        analysis_id = self._create_linked_formal_analysis(submission_id, "SUB-T-02")
        denied, deny_message = self.analyses.run_action(analysis_id, "签发正式结论")
        self.assertIsNone(denied)
        self.assertIn("适用性复核", deny_message)

    def test_non_overlimit_submission_can_formally_accept_directly(self) -> None:
        entry, _ = self.submissions.create_entry({
            "送检单号": "SUB-T-03",
            "样本编号": "GENE-T-03",
            "样本类型": "DNA提取物",
            "阈值时长（分钟）": 30,
            "温度记录": [{"开始时间": "07:00", "结束时间": "07:10", "运输区间": "短途"}],
        })
        submission_id = entry["id"]
        self.submissions.run_action(submission_id, "分析员收件")
        detail = self.submissions.get_entry(submission_id)
        self.assertTrue(detail["可正式受理"])
        accepted, _ = self.submissions.run_action(submission_id, "正式受理")
        self.assertEqual(accepted["status"], "已正式受理")

    def test_supplement_only_allowed_before_confirmation(self) -> None:
        entry, _ = self.submissions.create_entry({
            "送检单号": "SUB-T-04",
            "样本编号": "GENE-T-04",
            "样本类型": "血液样本",
            "阈值时长（分钟）": 30,
            "温度记录": [],
        })
        submission_id = entry["id"]
        # 待收件阶段不允许补报。
        blocked, message = self.submissions.supplement_temperature(
            submission_id, [{"开始时间": "08:00", "结束时间": "08:05"}]
        )
        self.assertIsNone(blocked)
        self.assertIn("已收件", message)
        # 正式受理后也不允许补报。
        self.submissions.run_action(submission_id, "分析员收件")
        self.submissions.run_action(submission_id, "正式受理")
        blocked, _ = self.submissions.supplement_temperature(
            submission_id, [{"开始时间": "09:00", "结束时间": "09:05"}]
        )
        self.assertIsNone(blocked)

    def test_no_verifiable_record_is_marked(self) -> None:
        entry, _ = self.submissions.create_entry({
            "送检单号": "SUB-T-05",
            "样本编号": "GENE-T-05",
            "样本类型": "唾液拭子",
            "阈值时长（分钟）": 20,
            "温度记录": [],
        })
        self.assertFalse(entry["可核验温度记录"])
        self.assertEqual(entry["温度结论"], "无可核验温度记录")

        # 旧档案：遗传样本只有保存条件文字时仍可查阅，并标明无可核验温度记录。
        legacy = self.samples.get_entry(1)
        self.assertIn("无可核验温度记录", legacy["温度记录核验"])

    def test_unknown_sample_type_requires_explicit_range(self) -> None:
        entry, missing = self.submissions.create_entry({
            "送检单号": "SUB-T-06",
            "样本编号": "GENE-T-06",
            "样本类型": "未知新型样本",
            "阈值时长（分钟）": 10,
        })
        self.assertIsNone(entry)
        self.assertTrue(any("温度范围" in item for item in missing))

    def _create_linked_formal_analysis(self, submission_id: int, submission_no: str) -> int:
        from app.store import store
        with store.edit("data_analysis"):
            rows = store.rows("data_analysis")
            analysis_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            rows.append({
                "id": analysis_id,
                "status": "待分析",
                "pending": True,
                "abnormal": False,
                "受理类别": "正式分析",
                "分析主题": "绕过受理的正式分析",
                "数据来源": f"样本送检单 {submission_no}",
                "分析方法": "遗传样本温度保管核验",
                "分析结论": "",
                "来源送检单ID": submission_id,
                "来源送检单号": submission_no,
            })
            return analysis_id


if __name__ == "__main__":
    unittest.main()
