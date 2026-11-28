"""ScnTerm 本地目录菜单的 Bash 行编辑回归测试。"""
import base64
import os
from pathlib import Path
import select
import shutil
import tempfile
import time
import unittest


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "需要交互式 Bash")
class LocalDirectoryTest(unittest.TestCase):
    def test_query_and_switch_preserve_pending_command_and_cursor(self):
        import pty

        hook = Path(__file__).resolve().parents[2] / "mux/src/local_directory/posix.sh"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            target = root / "目录 a'b $(false)"
            target.mkdir()
            request = root / "request"
            pid, terminal = pty.fork()
            if pid == 0:
                os.chdir(root)
                os.execvpe("bash", ["bash", "--noprofile", "--norc", "-i"], {
                    "HOME": str(root), "PATH": os.environ["PATH"], "TERM": "xterm",
                    "INPUTRC": "/dev/null", "HISTFILE": "/dev/null", "PS1": "ready> ",
                    "SCNTERM_DIRECTORY_REQUEST": str(request), "PROMPT_COMMAND": f'source "{hook}"',
                })

            def wait_for(expected):
                output = bytearray()
                deadline = time.monotonic() + 5
                while expected not in output:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not select.select([terminal], [], [], remaining)[0]:
                        self.fail(f"未收到 {expected!r}，实际输出 {bytes(output)!r}")
                    output.extend(os.read(terminal, 4096))

            try:
                wait_for(b"ready> ")
                os.write(terminal, b"pwd > result; printf '%s' A >> result; printf '\\036DONE\\036'\x01")
                # 将光标放到 A 前面，后续输入 B 必须插在原位置。
                os.write(terminal, b"\x06" * len("pwd > result; printf '%s' "))
                for token, selected, expected in [("get", "", root), ("cd", target, target)]:
                    request.write_text(f"{token}\n{selected}\n", encoding="utf-8")
                    os.write(terminal, b"\x18\x07")
                    reply = base64.b64encode(f"{token}:ok:{expected}".encode())
                    wait_for(b"SCNTERM_LOCAL_DIRECTORY_REPLY=" + reply + b"\x07")
                    self.assertFalse((root / "result").exists())
                    self.assertFalse((target / "result").exists())
                os.write(terminal, b"B\r")
                wait_for(b"\x1eDONE\x1e")
                self.assertEqual((target / "result").read_text(), f"{target}\nBA")
            finally:
                os.close(terminal)
                os.waitpid(pid, 0)
