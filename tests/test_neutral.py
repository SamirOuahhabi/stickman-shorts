import re
import subprocess
import unittest
from pathlib import Path

from helpers import REPO

# The public engine documents capabilities only: no genre, writing or episode-specific content (and no mention of private repos).
BANNED = ["thought experiment", "thought-experiment", "stickman-hooks", "In this town", "made_for", "EP01", "EP02", "Teleporter Catch",
          "viral", "hook line", "strawman", "liberal", "libertarian",
          "zoe", "theo", "mia", "jay", "wonderful dilemmas", "studio"]  # also the owner's cast names, channel and private repo
PATTERNS = [re.compile(r"\b" + re.escape(p.lower()) + r"\b") for p in BANNED]


class NeutralTests(unittest.TestCase):
    def test_no_banned_phrases_in_repo_text_files(self):
        files = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=REPO, capture_output=True, check=True).stdout.decode().split("\0")
        found = []
        for name in filter(None, files):
            if name == "tests/test_neutral.py" or not (REPO / name).is_file():
                continue
            raw = (REPO / name).read_bytes()
            if b"\0" in raw:  # binary
                continue
            text = raw.decode("utf-8", errors="replace").lower()
            found += [f"{name}: {p!r}" for p, rx in zip(BANNED, PATTERNS) if rx.search(text)]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
