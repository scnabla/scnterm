"""ScnTerm 远端 Bash 的目录按键回归测试。"""
import base64
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import tempfile
import time
import unittest


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "需要交互式 Bash")
class SshDirectoryTest(unittest.TestCase):
    def test_directory_keys_preserve_edited_line(self):
        import pty

        version = subprocess.check_output(
            ["bash", "-c", 'printf "%s %s" "${BASH_VERSINFO[0]}" "${BASH_VERSINFO[1]}"'],
            text=True,
        )
        if tuple(map(int, version.split())) < (4, 4):
            self.skipTest("需要 Bash 4.4 或更高版本")

        hook = Path(__file__).resolve().parents[2] / "mux/src/ssh_directory/hook.sh"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            target = root / "目录 a'b $(false)"
            target.mkdir()
            pid, terminal = pty.fork()
            if pid == 0:
                os.chdir(root)
                os.execvpe("bash", ["bash", "--noprofile", "--norc", "-i"], {
                    "HOME": str(root), "PATH": os.environ["PATH"], "TERM": "xterm",
                    "PS1": "ready> ", "INPUTRC": "/dev/null", "HISTFILE": "/dev/null",
                    "PROMPT_COMMAND": f'source "{hook}"; __scnterm_ssh_install',
                })

            output = bytearray()

            def receive(pattern):
                deadline = time.monotonic() + 5
                while True:
                    match = re.search(pattern, bytes(output))
                    if match:
                        del output[:match.end()]
                        return match
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not select.select([terminal], [], [], remaining)[0]:
                        self.fail(f"等待远端答复超时 {pattern!r}")
                    output.extend(os.read(terminal, 4096))

            def reply(name):
                pattern = b"SCNTERM_SSH_DIRECTORY_" + name + b"=([A-Za-z0-9+/=]*)\x07"
                return base64.b64decode(receive(pattern).group(1)).decode()

            try:
                self.assertEqual(reply(b"READY"), "1")
                # 光标从行末移到 A 前面，后续输入应插在原位置。
                draft = b"pwd > result; printf '%s' A >> result"
                os.write(terminal, draft + b"\x02" * len("A >> result"))
                os.write(terminal, b"\x18\x07")
                self.assertEqual(reply(b"PWD").split(":", 1)[1], str(root))
                for path, status, cwd in [(root / "missing", "error", root), (target, "ok", target)]:
                    os.write(terminal, b"\x18\x1d")
                    ticket = reply(b"WAIT")
                    self.assertRegex(ticket, r"^[A-Za-z0-9]{12}$")
                    directory = Path("/tmp") / f"scnterm-dir.{ticket}"
                    self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
                    pending = directory / "pending"
                    pending.write_text(f"{path}\n")
                    pending.rename(directory / "path")
                    self.assertEqual(reply(b"DONE"), f"{ticket}:{status}:{cwd}")
                    self.assertFalse(directory.exists())
                    self.assertFalse((root / "result").exists())
                    self.assertFalse((target / "result").exists())
                os.write(terminal, b"B\r")
                self.assertEqual(reply(b"READY"), "")
                receive(b"ready> ")
                self.assertEqual((target / "result").read_text(), f"{target}\nBA")
            finally:
                os.close(terminal)
                os.waitpid(pid, 0)
