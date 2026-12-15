"""NZBGeek must never see Fen behave like broken automation, without Kodi, NZBGeek or TorBox.

2026-12-15: NZBGeek flagged the account after Fen grabbed about 57 NZBs for one Dexter episode in a few
minutes, kept grabbing after NZBGeek answered error 106, and handed TorBox the NZB links (API key included),
so TorBox's servers grabbed them too. tests/newznab_safety_checks.py checks, against a local fake indexer and
a fake TorBox: an account error pauses every request for a day, also across a restart; an NZB is downloaded
once; TorBox gets the NZB file, never the keyed link; one play tries at most three indexer releases; the API
key never reaches the log.
"""
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / 'plugin.video.fenlight.patched/resources/lib'


class NewznabSafetyTests(unittest.TestCase):
	def test_indexer_safety(self):
		run = subprocess.run([sys.executable, str(HERE / 'newznab_safety_checks.py'), str(LIB)], capture_output=True, text=True, timeout=120)
		self.assertIn('ALL OK', run.stdout, run.stdout + run.stderr)


if __name__ == '__main__':
	unittest.main()
