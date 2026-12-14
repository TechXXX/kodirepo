"""Too-short SRT lines are kept up longer; start times never move."""
from __future__ import absolute_import

import os
import shutil
import tempfile
import unittest

from a4kSubtitles.subtitle_durations import lengthen_short_lines, lengthen_text

FLASHING = (
    '1\n00:01:00,067 --> 00:01:00,767\nLet\'s go.\n\n'
    '2\n00:01:02,400 --> 00:01:03,667\n(O.S.) This is\nonly the beginning!\n\n'
    '3\n00:01:04,800 --> 00:01:05,500\nYou\'ll never be free of me!\n\n'
    '4\n00:01:05,600 --> 00:01:06,000\nNo.\n\n'
    '5\n00:01:30,000 --> 00:01:33,000\nThis line is long enough already.\n'
)


def times(text):
    return [line for line in text.splitlines() if '-->' in line]


class LengthenTest(unittest.TestCase):
    def test_short_lines_end_later_but_start_the_same(self):
        lengthened, changed = lengthen_text(FLASHING)
        self.assertEqual(3, changed)
        self.assertEqual([
            '00:01:00,067 --> 00:01:01,267',  # 1.2 s minimum
            '00:01:02,400 --> 00:01:04,333',  # 29 letters at 15 a second
            '00:01:04,800 --> 00:01:05,500',  # line 4 starts too soon to gain anything
            '00:01:05,600 --> 00:01:06,800',
            '00:01:30,000 --> 00:01:33,000',  # long enough, untouched
        ], times(lengthened))
        for before, after in zip(times(FLASHING), times(lengthened)):
            self.assertEqual(before.split(' --> ')[0], after.split(' --> ')[0])

    def test_second_pass_changes_nothing_and_text_is_kept(self):
        once, _ = lengthen_text(FLASHING)
        twice, changed = lengthen_text(once)
        self.assertEqual(0, changed)
        self.assertEqual(once, twice)
        self.assertEqual([l for l in FLASHING.splitlines() if '-->' not in l], [l for l in once.splitlines() if '-->' not in l])

    def test_a_normally_timed_file_is_left_exactly_as_it_is(self):
        # Mostly 2-3 s lines, with a few short answers that a flashing file would lengthen.
        normal = ''.join('%d\n00:%02d:%02d,000 --> 00:%02d:%02d,%s\n%s\n\n' % (
            i + 1, i // 6, (i * 10) % 60, i // 6, (i * 10) % 60 + (0 if i % 4 == 0 else 2), '600' if i % 4 == 0 else '500',
            'No.' if i % 4 == 0 else 'A normal line that is easy to read.') for i in range(24))
        self.assertEqual((normal, 0), lengthen_text(normal))

    def test_dot_separator_crlf_and_tags(self):
        text = ('1\r\n00:00:01.000 --> 00:00:01.300\r\n<i>{\\an8}Hi</i>\r\n\r\n'
                '2\r\n00:00:10.000 --> 00:00:10.500\r\nOk.\r\n\r\n3\r\n00:00:20.000 --> 00:00:22.000\r\nOk then.\r\n')
        lengthened, changed = lengthen_text(text)
        self.assertEqual(2, changed)
        self.assertIn('00:00:01.000 --> 00:00:02.200\r\n<i>{\\an8}Hi</i>', lengthened)

    def test_file_is_rewritten_and_other_files_are_left(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        path = os.path.join(folder, 'a.srt')
        with open(path, 'wb') as handle:
            handle.write(FLASHING.replace("Let's", 'L\xe9t\'s').encode('cp1252'))
        self.assertEqual(3, lengthen_short_lines(path))
        with open(path, 'rb') as handle:
            self.assertIn(b'L\xe9t', handle.read())
        ass = os.path.join(folder, 'a.ass')
        with open(ass, 'w') as handle:
            handle.write(FLASHING)
        self.assertEqual(0, lengthen_short_lines(ass))
        self.assertEqual(0, lengthen_short_lines(os.path.join(folder, 'gone.srt')))


if __name__ == '__main__':
    unittest.main()
