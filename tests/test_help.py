"""`lw.py --help` explains every command. Someone who reads only the help, a person or an agent, must not have to guess."""
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "skills/labwright/scripts/lw.py"


class HelpTest(unittest.TestCase):
    def test_every_command_is_explained(self):
        env = dict(os.environ, PYTHONIOENCODING="cp1252", COLUMNS="100")  # the console of a Windows machine
        r = subprocess.run([sys.executable, str(TOOL), "--help"], capture_output=True, timeout=60, env=env)
        text = r.stdout.decode("cp1252")
        self.assertEqual(r.returncode, 0, r.stderr.decode("cp1252", "replace"))
        names = re.search(r"\{([\w,-]+)\}", text).group(1).split(",")
        self.assertGreaterEqual(len(names), 9)
        line = r"(?m)^ +(?:lw\.py )?%s\b(?:.*  +\S|[^\n]*\n {8,}\S)"
        self.assertEqual([n for n in names if not re.search(line % re.escape(n), text)], [])


if __name__ == "__main__":
    unittest.main()
