# -*- coding: utf-8 -*-
"""
	luc_kodi Add-on — lazy.py (v2.0.48)

	Module-level names that import their module the first time they are used.

	Why: reuselanguageinvoker is off, so every menu click starts a new Python and
	imports again everything the menu module names at its top. movies.py,
	tvshows.py, seasons.py and episodes.py named tmdb, fanarttv, trakt and simkl
	there, and those load requests and urllib3 (~140 ms on a PC, three to four
	times that on the Shield) even when the page comes whole from the ready-made
	rows and makes no request at all. With these proxies the import happens only
	in the functions that really go to the network.

	LazyModule('resources.lib.modules.trakt')        -> trakt.anything(...)
	LazyAttr('resources.lib.indexers.tmdb', 'Movies') -> tmdb_indexer(...), tmdb_indexer.attr
"""

from importlib import import_module


class LazyModule(object):
	__slots__ = ('_lazy_name', '_lazy_mod')

	def __init__(self, name):
		self._lazy_name = name
		self._lazy_mod = None

	def _lazy_load(self):
		mod = self._lazy_mod
		if mod is None:
			mod = self._lazy_mod = import_module(self._lazy_name)
		return mod

	def __getattr__(self, attr):
		return getattr(self._lazy_load(), attr)


class LazyAttr(object):
	__slots__ = ('_lazy_name', '_lazy_attr', '_lazy_obj')

	def __init__(self, name, attr):
		self._lazy_name = name
		self._lazy_attr = attr
		self._lazy_obj = None

	def _lazy_load(self):
		obj = self._lazy_obj
		if obj is None:
			obj = self._lazy_obj = getattr(import_module(self._lazy_name), self._lazy_attr)
		return obj

	def __call__(self, *args, **kwargs):
		return self._lazy_load()(*args, **kwargs)

	def __getattr__(self, attr):
		return getattr(self._lazy_load(), attr)
