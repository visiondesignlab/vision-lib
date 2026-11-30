"""Offline replay for Pages run 45533505056. Run from the repository root."""

import io
import json
import re
import sys
import unittest
from collections import Counter
from contextlib import redirect_stdout
from unittest.mock import patch

from scripts import notify_feishu as feishu


# Redacted job conclusions from the run. Only the partial rejection is historical.
RUN = "45533505056"
NOTIFY_JOB = "138935915121"
ENV = {
    "GITHUB_RUN_ID": RUN,
    "GITHUB_REPOSITORY": "visiondesignlab/vision-lib",
    "BUILD_RESULT": "success",
    "DEPLOY_RESULT": "success",
}
TARGETS = {"oc_" + str(n) * 32: f"群 {n}" for n in (1, 2)}
CARD = feishu.message({"head_commit": {"message": "离线样例"}}, ENV)


class RecoveryReplay(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.responses = {}
        for mock in (
            patch.object(feishu, "app_token", return_value="offline"),
            patch.object(feishu, "urlopen", side_effect=self.respond),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def respond(self, request, timeout):
        self.assertEqual(request.full_url,
                         "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id")
        payload = json.loads(request.data)
        label = TARGETS[payload["receive_id"]]
        self.calls.append((label, payload["uuid"]))
        reply = self.responses[label].pop(0)
        if reply == "timeout":
            raise TimeoutError
        return io.BytesIO(json.dumps(reply).encode())

    def scenario(self, second, expected_state, expected_pending, expected_verify):
        receipt = {"code": 0, "data": {"message_id": "om_offline"}}
        self.responses = {"群 1": [receipt], "群 2": list(second)}
        env = dict(ENV, FEISHU_CHAT_IDS=",".join(TARGETS))
        log = io.StringIO()
        error = ""
        with redirect_stdout(log):
            try:
                feishu.notify(CARD, env)
            except RuntimeError as exc:
                error = str(exc)

        # Only an acknowledgement or an unambiguous first-attempt rejection
        # settles a target. Missing or ambiguous evidence stays under review.
        pending, verify, states = [], [], {}
        for target, label in TARGETS.items():
            if re.search(rf"^{label} 应用通知已发送，message_id=om_\w+$", log.getvalue(), re.M):
                states[label] = "已确认成功"
            elif f"{label}：飞书应用拒绝请求，错误码：230002" in error.split("；"):
                states[label] = "明确拒绝 230002"
                pending.append(target)
            else:
                states[label] = "送达未知"
                verify.append(target)

        self.assertEqual(states, {"群 1": "已确认成功", "群 2": expected_state})
        self.assertEqual(bool(error), expected_state != "已确认成功")
        pending_labels = [TARGETS[t] for t in pending]
        verify_labels = [TARGETS[t] for t in verify]
        self.assertEqual(pending_labels, expected_pending)
        self.assertEqual(verify_labels, expected_verify)
        self.assertTrue(all(not remaining for remaining in self.responses.values()))
        initial = list(self.calls)

        # Simulate an operator clearing the cause and approving only pending targets.
        self.responses = {TARGETS[t]: [receipt] for t in pending}
        for target in pending:
            self.assertEqual(feishu.send_app("offline", target, CARD, env), "om_offline")
        recovery = self.calls[len(initial):]
        self.assertEqual([label for label, key in recovery], expected_pending)
        keys = dict(initial)
        for label, key in self.calls:
            self.assertEqual(key, keys[label])
        self.assertNotEqual(keys["群 1"], keys["群 2"])
        counts = Counter(label for label, key in recovery)
        print(f"群 1 {states['群 1']}，群 2 {states['群 2']}。"
              f"待处理 {pending_labels}，待核实 {verify_labels}。"
              f"模拟补发次数 群 1={counts['群 1']}，群 2={counts['群 2']}。")

    def test_all_confirmed(self):
        self.scenario([{"code": 0, "data": {"message_id": "om_other"}}], "已确认成功", [], [])

    def test_recorded_partial_rejection(self):
        print(f"原运行 {RUN}，通知作业 {NOTIFY_JOB} 第 4 步。"
              f"构建={ENV['BUILD_RESULT']}，部署={ENV['DEPLOY_RESULT']}，原通知退出码=1。")
        self.scenario([{"code": 230002}], "明确拒绝 230002", ["群 2"], [])

    def test_unknown_then_rejected(self):
        # The second response cannot settle whether the timed-out first call arrived.
        self.scenario(["timeout", {"code": 230002}], "送达未知", [], ["群 2"])

    def test_rerun_uuid(self):
        target = next(iter(TARGETS))
        self.responses = {"群 1": [{"code": 0, "data": {"message_id": "om_offline"}}] * 3}
        rerun = dict(ENV, GITHUB_RUN_ATTEMPT="2")
        for env, card in [(ENV, CARD), (rerun, CARD), (rerun, feishu.message({}, ENV))]:
            feishu.send_app("offline", target, card, env)
        first, same, changed = (key for label, key in self.calls)
        self.assertEqual(first, same)
        self.assertNotEqual(first, changed)
        print("同运行、目标和内容重跑复用 UUID，卡片内容变化后 UUID 改变。")


if __name__ == "__main__":
    def offline_only(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "subprocess.Popen", "os.system"}:
            raise AssertionError(f"Unexpected external operation: {event}")

    sys.addaudithook(offline_only)
    result = unittest.main(exit=False).result
    if not result.wasSuccessful():
        sys.exit(1)
    print("实际发送=0，部署调用=0。")
