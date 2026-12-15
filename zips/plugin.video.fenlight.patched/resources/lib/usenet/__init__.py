# -*- coding: utf-8 -*-
# Direct Usenet (NNTP) streaming for Fen Light Patched.
#
# core, stream, rar, mkv, udf, disc, nested and lazy are taken from luc_kodi
# 2.0.49 (plugin.video.luc_kodi) by apoyotech, https://github.com/apoyotech,
# released under the GNU General Public License v3 (LICENSE.txt in this folder).
# Fen changes to them: import paths, Window property names, the stream server's
# port range (47361-47370), and TorBox's '482 too many connections' reply read
# as a connection cap instead of a bad login. fen.py is the Fen glue.

# Direct NNTP streaming and the Newznab indexer (NZBGeek) are built and tested but not released:
# their settings are hidden and they stay off, whatever was saved, until this is True.
# NZBGeek flagged the owner's account on 2026-12-15 while they were tested; see tests/test_newznab_safety.py.
RELEASED = False
