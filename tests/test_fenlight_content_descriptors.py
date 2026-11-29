"""Fen Light Patched Kijkwijzer content descriptors for the skin, without Kodi."""
import ast
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'plugin.video.fenlight.patched/resources/lib/modules/metadata.py'


class ContentDescriptorTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		tree = ast.parse(SOURCE.read_text(encoding='utf-8'))
		names = ('content_descriptor_keys', 'content_descriptors')
		nodes = [node for node in tree.body
				 if (isinstance(node, ast.FunctionDef) and node.name in names)
				 or (isinstance(node, ast.Assign) and any(getattr(target, 'id', '') in names for target in node.targets))]
		namespace = {}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SOURCE), 'exec'), namespace)
		cls.descriptors = staticmethod(namespace['content_descriptors'])

	def test_tmdb_descriptors_become_skin_keys(self):
		# Gooische Vrouwen (NL 12) as TMDB lists it on 2026-11-29.
		meta = {'mpaa_descriptors': ['Coarse Language', 'Fear', 'Sex', 'Violence']}
		self.assertEqual('language,fear,sex,violence', self.descriptors(meta))
		meta = {'mpaa_descriptors': ['Drugs and/or alcohol abuse', 'Discrimination', 'violence', 'Violence']}
		self.assertEqual('drugs,discrimination,violence', self.descriptors(meta))

	def test_missing_or_unknown_descriptors_give_nothing(self):
		self.assertEqual('', self.descriptors({}))
		self.assertEqual('', self.descriptors({'mpaa_descriptors': None}))
		self.assertEqual('', self.descriptors({'mpaa_descriptors': ['Gewalt', 'Language']}))


if __name__ == '__main__':
	unittest.main()
