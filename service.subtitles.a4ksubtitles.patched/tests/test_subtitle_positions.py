"""Position tags from broadcast captions are centred before Kodi shows a subtitle."""
from __future__ import absolute_import

import os
import shutil
import tempfile
import unittest

from service_fakes import make_ctx

from a4kSubtitles import subtitle_positions
from a4kSubtitles.subtitle_durations import lengthen_text
from a4kSubtitles.subtitle_positions import centre_text, set_subtitles

PBS = (
    '1\n00:00:01,000 --> 00:00:02,000\n{\\an1}Yes, but this is different.\n\n'
    '2\n00:00:03,000 --> 00:00:04,000\n{\\an7}A sign on the wall\n\n'
    '3\n00:00:05,000 --> 00:00:06,000\n{\\an3}(DOOR OPENS)\n\n'
    '4\n00:00:07,000 --> 00:00:08,000\n{\\an4}Halfway up\n\n'
    '5\n00:00:09,000 --> 00:00:10,000\n<i>Plain line</i>\n'
)


class CentreTextTest(unittest.TestCase):
    def test_lines_keep_their_height_but_are_centred(self):
        text = centre_text(PBS)
        self.assertIn('\nYes, but this is different.\n', text)
        self.assertIn('\n{\\an8}A sign on the wall\n', text)
        self.assertIn('\n(DOOR OPENS)\n', text)
        self.assertIn('\n{\\an5}Halfway up\n', text)
        self.assertIn('\n<i>Plain line</i>\n', text)
        self.assertNotIn('\\an1', text)
        self.assertNotIn('\\an7', text)

    def test_other_tags_in_the_same_block_are_kept(self):
        self.assertEqual('{\\i1}Whisper', centre_text('{\\an1\\i1}Whisper'))
        self.assertEqual('{\\an8\\b1}Loud', centre_text('{\\an9\\b1}Loud'))
        self.assertEqual('{\\i1}Kept', centre_text('{\\i1}Kept'))

    def test_text_without_position_tags_is_unchanged(self):
        self.assertEqual('1\n00:00:01,000 --> 00:00:02,000\n{curly} text\n', centre_text(
            '1\n00:00:01,000 --> 00:00:02,000\n{curly} text\n'))


class SetSubtitlesTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix='a4k-positions-')
        self.ctx = make_ctx()

    def tearDown(self):
        shutil.rmtree(self.folder, ignore_errors=True)

    def write(self, name, data):
        path = os.path.join(self.folder, name)
        with open(path, 'wb') as handle:
            handle.write(data)
        return path

    def test_an_srt_is_centred_then_attached(self):
        path = self.write('Show.nld.srt', PBS.encode('utf-8'))
        set_subtitles(self.ctx.core, path)
        self.assertEqual([path], self.ctx.core.kodi.attached)
        with open(path, encoding='utf-8') as handle:
            self.assertEqual(lengthen_text(centre_text(PBS))[0], handle.read())
        self.assertIn('Centred 4 subtitle position tags', self.ctx.core.logger.text())
        self.assertIn('Kept 5 too-short subtitle lines up longer', self.ctx.core.logger.text())

    def test_bytes_that_are_not_utf8_survive(self):
        data = u'1\n00:00:01,000 --> 00:00:02,000\n{\\an1}Caf\xe9 – ok\n'.encode('cp1252')
        path = self.write('Show.cp1252.srt', data)
        set_subtitles(self.ctx.core, path)
        with open(path, 'rb') as handle:
            # The line is also kept up 1.2 s instead of 1 s.
            self.assertEqual(data.replace(b'{\\an1}', b'').replace(b'02,000', b'02,200'), handle.read())

    def test_ass_files_and_missing_files_are_left_alone(self):
        data = b'Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\an7}Sign\n'
        path = self.write('Show.ass', data)
        set_subtitles(self.ctx.core, path)
        with open(path, 'rb') as handle:
            self.assertEqual(data, handle.read())
        self.assertEqual(0, subtitle_positions.centre_positions(os.path.join(self.folder, 'gone.srt')))
        self.assertEqual([path], self.ctx.core.kodi.attached)


if __name__ == '__main__':
    unittest.main()
