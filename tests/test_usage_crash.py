"""换版中断的进程级验证。

补榜子进程在处理过程中被 SIGKILL 杀掉（连 finally 都来不及执行），
重启后续跑：旧版完整可读，新榜要么最终整版出现，要么继续保持旧榜，
且任何时刻都不会出现半新半旧或重复累加。
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WORKER = REPO / "benchmarks" / "_crash_worker.py"


class CrashRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix="usage-crash-")
        self.addCleanup(self.folder.cleanup)
        self.db = Path(self.folder.name) / "catalog.sqlite3"

    def run_worker(self, *args, kill=False):
        cmd = [sys.executable, "-I", str(WORKER), "--db", str(self.db), *args]
        proc = subprocess.Popen(cmd, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True)
        if kill:
            first_line = proc.stdout.readline()
            self.assertTrue(first_line, "worker committed no batch before exiting")
            # 读到首批已提交后立刻强杀；若进程恰好在此刻自然结束，也视为合法结局。
            try:
                os.kill(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            stdout_rest, stderr = proc.communicate(timeout=8)
            stdout = first_line + stdout_rest
        else:
            stdout, stderr = proc.communicate(timeout=30)
        if kill and proc.returncode == 0:
            expected_codes = (0, -signal.SIGKILL)
        else:
            expected_codes = (0,) if not kill else (-signal.SIGKILL,)
        self.assertIn(proc.returncode, expected_codes, stderr)
        lines = [line for line in stdout.splitlines() if line.strip()]
        return json.loads(lines[-1]) if lines else None

    def test_kill_during_build_keeps_old_board_and_resume_converges(self):
        seed = self.run_worker("seed")
        first = seed["generation"]
        self.run_worker("revise", "--docs", "300")
        revised = self.run_worker("publish")
        second = revised["generation"]
        self.assertGreater(second, first)

        # 补榜中途强杀，重复几轮覆盖不同提交点；若某轮恰好自然补完则停止强杀。
        killed_while_partial = False
        for _ in range(6):
            outcome = self.run_worker("build", str(second), "--batch", "3", kill=True)
            if outcome["status"] == "complete":
                break
            killed_while_partial = True
            visible = self.run_worker("board", str(second))
            self.assertEqual(visible["generation"], first, "中断期间只能看到完整旧榜")
            self.assertEqual(visible["status"], "complete")
        self.assertTrue(killed_while_partial, "应至少有一轮在半成品状态被强杀")

        # 重启续跑到完成，新榜整版出现且与整版重算一致。
        result = self.run_worker("build", str(second), "--batch", "3")
        self.assertEqual(result["status"], "complete")
        visible = self.run_worker("board", str(second))
        self.assertEqual((visible["generation"], visible["status"]), (second, "complete"))
        recounted = self.run_worker("recount", str(second))
        self.assertEqual(
            {item["motif"]: item["images"] for item in visible["items"]},
            {item["motif"]: item["images"] for item in recounted["items"]},
        )
        self.assertEqual(
            {item["motif"]: item["occurrences"] for item in visible["items"]},
            {item["motif"]: item["occurrences"] for item in recounted["items"]},
        )


if __name__ == "__main__":
    unittest.main()
