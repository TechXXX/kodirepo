# -*- coding: utf-8 -*-
"""
	luc_kodi - Usenet core (v2.0.24 test)

	Biblioteca SIN dependencias de Kodi (solo libreria estandar) para leer NZB
	directamente de un proveedor Usenet por NNTP. Hoy el proveedor es Easynews
	(tu cuenta de Easynews es tambien un servidor Usenet), pero nada aqui es
	especifico de Easynews: vale para cualquier servidor NNTP con SSL.

	Piezas:
	  NNTPConn      conexion NNTP sobre SSL: login, STAT, STAT en lote, BODY.
	  yenc_decode   decodifica un articulo yEnc y devuelve los datos + la
	                posicion (begin/end) que ocupan dentro del fichero.
	  parse_nzb     lee el XML del NZB: ficheros, segmentos y message-ids.
	  read_nzb      lo mismo desde el fichero, a trozos, con su cabecera (v2.0.44).
	  pick_media    elige el fichero de video dentro del NZB (los nombres
	                ofuscados se resuelven por tamano, no por nombre).
	  sniff         identifica el contenedor por sus primeros bytes
	                (MKV / MP4 / AVI / TS / RAR4 / RAR5 / 7z).
	  check_health  comprueba con STAT (sin descargar datos) si los articulos
	                del fichero de video siguen en el servidor.

	Datos medidos el 1-nov-2026 en una tablet Android con Easynews (Termux):
	  - STAT en lote de 23 articulos existentes: 0,09 s. Los que NO existen
	    (430) los contesta lentos, ~0,5 s cada uno: por eso check_health mira
	    primero 3 articulos y abandona al primer 430.
	  - 4 conexiones: 11,3 MB/s. 10 conexiones: 7,7 MB/s (en Python mas hilos
	    compiten por el GIL al decodificar). De ahi el defecto de 4, que en la
	    v2.0.32 pasa a 6 con 2 BODY en tuberia por conexion (12 en vuelo).
	  - De 5 releases recientes de NZBGeek, 3 estaban borrados en Easynews.
"""

import re
import time
import socket
import ssl
import threading
import zlib
import xml.etree.ElementTree as ET

EASYNEWS_HOSTS = {
	'eu': 'secure.news.easynews.com',
	'us': 'secure-us.news.easynews.com',
}

# Codigos NNTP que importan aqui
NNTP_OK_STAT = 223
NNTP_OK_BODY = 222
NNTP_NO_ARTICLE = 430

_TERM = b'\r\n.\r\n'


class NNTPError(Exception):
	pass


class NNTPAuthError(NNTPError):
	pass


class NNTPTooMany(NNTPError):
	"""v2.0.32: el servidor no deja abrir mas conexiones a esta cuenta (502/503
	'too many connections'). No es un fallo del login ni del articulo."""
	pass


_TOO_MANY_RE = re.compile(r'too many|connection limit|max(imum)? (number of )?connections|connections? (per|limit)|already .*connect', re.I)


# Servidores cuyo certificado solo pasa sin VERIFY_X509_STRICT (ver _tls_connect).
_RELAXED_HOSTS = set()


# v2.0.32 — TLS y DNS una sola vez (auditoria del 11-nov-2026, L4/P2). Antes cada
# conexion creaba DOS contextos SSL (cada uno carga el almacen de certificados
# del sistema) y resolvia el DNS de nuevo: al arrancar, en cada reintento y tras
# cada pausa. Un SSLContext es seguro entre hilos para wrap_socket, asi que se
# crea uno por modo (estricto / relajado) y se reutiliza. La resolucion se guarda
# 10 min y se prueba IPv4 primero (IPv6 roto en casa da esperas de 20 s antes de
# caer a IPv4).
_CTX = {}
_CTX_LOCK = threading.Lock()
_DNS = {}
_DNS_LOCK = threading.Lock()
DNS_TTL = 600


def _context(relaxed):
	with _CTX_LOCK:
		ctx = _CTX.get(relaxed)
		if ctx is None:
			ctx = ssl.create_default_context()
			strict = getattr(ssl, 'VERIFY_X509_STRICT', 0)
			if relaxed and strict:
				ctx.verify_flags &= ~strict
			_CTX[relaxed] = ctx
		return ctx


def _addresses(host, port):
	now = time.time()
	key = (host, port)
	with _DNS_LOCK:
		hit = _DNS.get(key)
		if hit and now - hit[0] < DNS_TTL:
			return hit[1]
	infos = socket.getaddrinfo(host, int(port), 0, socket.SOCK_STREAM)
	addrs = [i[4][:2] for i in infos if i[0] == socket.AF_INET] + [i[4][:2] for i in infos if i[0] != socket.AF_INET]
	seen, out = set(), []
	for a in addrs:
		if a not in seen:
			seen.add(a)
			out.append(a)
	if out:
		with _DNS_LOCK:
			_DNS[key] = (now, out)
	return out


def _open_socket(host, port, timeout):
	"""TCP a la primera direccion que conteste, IPv4 antes que IPv6."""
	last = None
	try:
		addrs = _addresses(host, port)
	except socket.gaierror:
		with _DNS_LOCK:
			_DNS.pop((host, port), None)
		raise
	for addr in addrs:
		try:
			sock = socket.create_connection(addr, timeout=timeout)
			try:
				sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
			except Exception:
				pass
			return sock
		except OSError as e:
			last = e
	with _DNS_LOCK:
		_DNS.pop((host, port), None)   # quiza cambio de IP: la proxima vez se resuelve otra vez
	raise last or OSError('no address for %s' % host)


def _tls_connect(host, port, timeout):
	"""Conexion TLS verificada. Python 3.13+ (Kodi 22) anade VERIFY_X509_STRICT
	a create_default_context(), que rechaza certificados validos pero mal
	formados (sin Authority Key Identifier, CA sin basicConstraints critico...).
	Si el servidor cae SOLO por eso, se repite con las reglas de Python 3.12:
	cadena y nombre del servidor se siguen comprobando."""
	strict = getattr(ssl, 'VERIFY_X509_STRICT', 0)

	def _attempt(relaxed):
		raw = _open_socket(host, port, timeout)
		try:
			return _context(relaxed).wrap_socket(raw, server_hostname=host)
		except Exception:
			try: raw.close()
			except Exception: pass
			raise

	can_relax = bool(strict and (_context(False).verify_flags & strict))
	if can_relax and host in _RELAXED_HOSTS:
		return _attempt(True)
	try:
		return _attempt(False)
	except ssl.SSLCertVerificationError:
		if not can_relax:
			raise
		# Si tambien falla asi, sale ESE error: es el motivo real (nombre del
		# servidor, CA desconocida...), no el de la regla estricta.
		sock = _attempt(True)
		_RELAXED_HOSTS.add(host)
		return sock


class NNTPConn(object):
	"""Una conexion NNTP con SSL. No es thread-safe: una por hilo."""

	def __init__(self, host, port, user, password, timeout=20, use_ssl=True, sock=None):
		self.host = host
		self.timeout = timeout
		self.closed = False
		if sock is None:
			if use_ssl:
				sock = _tls_connect(host, port, timeout)
			else:
				sock = _open_socket(host, port, timeout)
		try: sock.settimeout(timeout)
		except Exception: pass
		self.sock = sock
		self.buf = bytearray()
		self.rx = 0                          # bytes recibidos (informe de uso)
		code, line = self._resp()
		if code not in (200, 201):
			self.close()
			if code in (400, 482, 502, 503) and _TOO_MANY_RE.search(line or ''):
				raise NNTPTooMany('greeting %s %s' % (code, line))
			raise NNTPError('greeting %s %s' % (code, line))
		self.greeting = line
		if user:
			code, line = self.cmd('AUTHINFO USER %s' % user)
			if code == 381:
				code, line = self.cmd('AUTHINFO PASS %s' % password)
			if code != 281:
				self.close()
				# Easynews: '502 Too many connections' llega en el login, no en
				# el saludo; no es una clave mala (v2.0.32)
				# Fen: TorBox answers its 10-connection cap with '482 too many
				# connections for your user' at login: also not a bad password
				if code in (400, 482, 502, 503) and _TOO_MANY_RE.search(line or ''):
					raise NNTPTooMany('%s %s' % (code, line))
				raise NNTPAuthError('%s %s' % (code, line))

	# -- bajo nivel ----------------------------------------------------------
	def _send(self, payload):
		try:
			self.sock.sendall(payload)
		except Exception:
			self.closed = True
			raise

	def _fill(self):
		try:
			d = self.sock.recv(262144)
		except Exception:
			self.closed = True
			raise
		if not d:
			self.closed = True
			raise NNTPError('connection closed by server')
		self.buf += d
		self.rx += len(d)

	def _readline(self):
		while True:
			i = self.buf.find(b'\r\n')
			if i >= 0:
				line = bytes(self.buf[:i])
				del self.buf[:i + 2]
				return line
			self._fill()

	def _resp(self):
		line = self._readline().decode('latin-1', 'replace')
		try: code = int(line[:3])
		except ValueError:
			self.closed = True
			raise NNTPError('bad response: %r' % line[:60])
		return code, line[4:]

	def cmd(self, command):
		self._send(command.encode('latin-1') + b'\r\n')
		return self._resp()

	# -- comandos ------------------------------------------------------------
	@staticmethod
	def _mid(msgid):
		return '<%s>' % msgid.strip().strip('<>')

	def stat(self, msgid):
		return self.cmd('STAT %s' % self._mid(msgid))[0]

	def stat_many(self, msgids):
		"""STAT en tuberia: se mandan todos y luego se leen todas las
		respuestas. Un solo viaje de ida y vuelta."""
		if not msgids:
			return []
		payload = b''.join(('STAT %s\r\n' % self._mid(m)).encode('latin-1') for m in msgids)
		self._send(payload)
		return [self._resp()[0] for _ in msgids]

	def body(self, msgid):
		"""(codigo, articulo crudo sin el terminador) o (codigo, None).
		self.timing = (s hasta la respuesta del servidor, s en total) del ultimo."""
		t0 = time.time()
		code, line = self.cmd('BODY %s' % self._mid(msgid))
		self.timing = (time.time() - t0, 0.0)
		if code != NNTP_OK_BODY:
			return code, None
		data = self._read_body()
		self.timing = (self.timing[0], time.time() - t0)
		return code, data

	def body_many(self, msgids):
		"""v2.0.32 — BODY en tuberia (auditoria P1): se mandan todos los comandos
		y luego se leen las respuestas en orden. La espera del servidor del
		segundo articulo se solapa con la transferencia del primero, sin abrir
		mas conexiones ni mas hilos (que en Python compiten por el GIL).
		[(codigo, articulo o None)] en el mismo orden."""
		if not msgids:
			return []
		t0 = time.time()
		self._send(b''.join(('BODY %s\r\n' % self._mid(m)).encode('latin-1') for m in msgids))
		out = []
		# v2.0.32 (informe N1): el tiempo de CADA articulo, no solo del lote. Para
		# el primero, desde que se mandaron los comandos; para los siguientes,
		# desde que acabo el anterior (lo que de verdad tardo en llegar).
		self.timings = []
		prev = t0
		for _ in msgids:
			code, line = self._resp()
			t_ans = time.time()
			out.append((code, self._read_body() if code == NNTP_OK_BODY else None))
			t_end = time.time()
			self.timings.append((t_ans - prev, t_end - prev))
			prev = t_end
		self.timing = (0.0, time.time() - t0)
		return out

	def _read_body(self):
		start = 0
		while True:
			# cuerpo vacio: el terminador '.' llega como primera linea
			if self.buf[:3] == b'.\r\n':
				del self.buf[:3]
				return b''
			i = self.buf.find(_TERM, start)
			if i >= 0:
				# v2.0.43: one copy of the article, not two (slice + bytes)
				view = memoryview(self.buf)
				try: data = bytes(view[:i + 2])
				finally: view.release()
				del self.buf[:i + 5]
				return data
			if len(self.buf) >= 3:
				start = max(0, len(self.buf) - 4)
			self._fill()

	def ping(self):
		"""v2.0.32 — comando ligero (DATE, RFC 3977) para que el servidor no cierre
		la conexion durante una pausa. True si contesta 111."""
		return self.cmd('DATE')[0] == 111

	def close(self):
		if self.closed:
			return
		self.closed = True
		try:
			self.sock.settimeout(0.5)
			self.sock.sendall(b'QUIT\r\n')
		except Exception:
			pass
		try:
			self.sock.close()
		except Exception:
			pass


# ----------------------------------------------------------------- yEnc -----
_DEC = bytes(((i - 42) & 0xFF) for i in range(256))
_ESC = bytes(((i - 106) & 0xFF) for i in range(256))   # -64 -42
_ESC_BYTE = tuple(bytes([b]) for b in _ESC)
# v2.0.43: after _DEC the escape character '=' (0x3D) is 0x13, and only it: the
# byte after it still needs the other -64 of an escape.
_MARK = b'\x13'
_SUB64 = tuple(bytes([(i - 64) & 0xFF]) for i in range(256))
_RE_KV = re.compile(rb'(\w+)=(\S+)')


def _header_values(line):
	out = {}
	# name= va siempre al final y puede llevar espacios
	if b' name=' in line:
		head, name = line.split(b' name=', 1)
		out['name'] = name.decode('utf-8', 'replace').strip()
	else:
		head = line
	for k, v in _RE_KV.findall(head):
		out[k.decode('ascii', 'replace')] = v.decode('ascii', 'replace')
	return out


def yenc_decode(article):
	"""Decodifica un articulo yEnc (cuerpo de BODY, con CRLF).

	Devuelve dict: data, begin (0-based), end (exclusivo), size (tamano total
	del fichero), name, crc_ok. Lanza ValueError si no es yEnc.
	Todo el trabajo pesado son operaciones C de bytes (replace, split,
	translate): en una tablet Android rinde ~34 MB/s por hilo.
	"""
	if not article:
		raise ValueError('empty article')
	p = article.find(b'=ybegin')
	if p < 0:
		raise ValueError('not yEnc')
	eol = article.find(b'\r\n', p)
	if eol < 0:
		raise ValueError('not yEnc')
	ybegin = _header_values(article[p:eol])
	pos = eol + 2
	ypart = {}
	if article.startswith(b'=ypart', pos):
		eol2 = article.find(b'\r\n', pos)
		if eol2 < 0:
			raise ValueError('not yEnc')
		ypart = _header_values(article[pos:eol2])
		pos = eol2 + 2
	e = article.rfind(b'=yend')
	if e < 0:
		e = len(article)
		yend = {}
	else:
		yend = _header_values(article[e:].split(b'\r\n', 1)[0])
	body = article[pos:e]
	# dot-stuffing de NNTP solo sobre el cuerpo (evita copiar el articulo entero)
	if body.startswith(b'..'):
		body = body[1:]
	if b'\r\n..' in body:
		body = body.replace(b'\r\n..', b'\r\n.')
	# v2.0.43: line breaks dropped and every byte decoded in ONE translate pass,
	# then only the escapes are fixed. Before: a pass to drop CRLF and a
	# translate per escaped piece (~12,000 per 750 KB article). A stray CR (yEnc
	# always escapes CR, so it is damage and the CRC says so) is dropped now
	# instead of kept as a data byte.
	t = body.translate(_DEC, b'\r\n')
	parts = t.split(_MARK)
	if len(parts) == 1:
		data = t
	else:
		sub64 = _SUB64
		res = [parts[0]]
		append = res.append
		for q in parts[1:]:
			if q:
				append(sub64[q[0]])
				append(q[1:])
		data = b''.join(res)
	crc_ok = True
	want = yend.get('pcrc32') or (None if ypart else yend.get('crc32'))
	if want:
		try: crc_ok = (zlib.crc32(data) & 0xFFFFFFFF) == int(want, 16)
		except ValueError: pass
	try: size = int(ybegin.get('size') or 0)
	except ValueError: size = 0
	if ypart:
		begin = int(ypart.get('begin', '1')) - 1
		end = int(ypart.get('end', str(begin + len(data))))
	else:
		begin, end = 0, len(data)
	return {'data': data, 'begin': begin, 'end': end, 'size': size or end,
			'name': ybegin.get('name', ''), 'crc_ok': crc_ok}


# ------------------------------------------------------------------ NZB -----
_EXTRA_EXT = re.compile(r'\.(par2|nfo|sfv|srr|nzb|jpg|jpeg|png|txt|url|srt|sub|idx|ass|ssa|exe|db)$', re.I)
_VIDEO_EXT = re.compile(r'\.(mkv|mp4|m4v|avi|ts|m2ts|mov|wmv|webm|mpg|mpeg)$', re.I)
_RAR_EXT = re.compile(r'(\.part\d+\.rar|\.rar|\.r\d\d|\.\d{3})$', re.I)
_7Z_EXT = re.compile(r'\.7z(\.\d+)?$', re.I)
_SAMPLE_NAME = re.compile(r'(?i)(^|[ ._\-\[(])sample([ ._\-\])]|$)')
SAMPLE_FACTOR = 5


NZB_CHUNK = 1024 * 1024    # v2.0.44: el NZB se lee y se analiza a trozos de 1 MB
NZB_HEAD = 65536           # v2.0.44: cabecera (<head> con sus <meta>) que se guarda aparte


def _nzb_stream(src):
	"""v2.0.44: fichero en claro para leer a trozos. src: ruta, bytes o str.
	Un NZB guardado en gzip se descomprime sobre la marcha (gzip.GzipFile),
	no entero en memoria."""
	import gzip
	import io
	if isinstance(src, str) and not src.lstrip().startswith('<'):
		fh = open(src, 'rb')
	else:
		if isinstance(src, str):
			src = src.encode('utf-8', 'replace')
		fh = io.BytesIO(src)
	try:
		magic = fh.read(2)
		fh.seek(0)
	except Exception:
		fh.close()
		raise
	if magic == b'\x1f\x8b':                       # v2.0.25: NZB guardado comprimido
		return gzip.GzipFile(fileobj=fh, mode='rb'), fh
	return fh, None


class _HeadThen(object):
	"""v2.0.44: la cabecera ya leida y despues el resto del fichero, para iterparse."""
	def __init__(self, head, fh):
		self.head, self.fh = head, fh

	def read(self, n=-1):
		if self.head:
			out, self.head = self.head, b''
			return out
		return self.fh.read(NZB_CHUNK if n is None or n < 0 else n)


def read_nzb(src):
	"""v2.0.44 -> (ficheros, cabecera). Lee el NZB a trozos con un analizador
	incremental (iterparse sobre el flujo): nunca estan a la vez en memoria el
	fichero comprimido, el descomprimido y una copia. Banco del 28-nov-2026,
	NZB de 21 MB guardado en gzip (411 ficheros x3): pico de 95 MB antes
	(lectura entera + dos descompresiones), 20 MB ahora, mismo resultado y
	mismo tiempo. El de 84 MB de Gladiator COMPLETE.UHD.BLURAY pasaba de 300 MB.
	La cabecera (primeros NZB_HEAD bytes en claro) sirve para nzb_meta /
	nzb_password sin volver a abrir ni descomprimir el fichero."""
	fh, outer = _nzb_stream(src)
	try:
		head = fh.read(NZB_HEAD)
		# algunos indexers anteponen un DOCTYPE con DTD externa; ET lo ignora.
		# Un NZB nunca declara entidades: se rechaza (expansion de entidades).
		if b'<!ENTITY' in head[:4096].upper():
			raise ValueError('NZB with entity declarations')
		# v2.0.37 (NZB de Gladiator COMPLETE.UHD.BLURAY-COASTER, 19-nov-2026: 84 MB,
		# 1233 ficheros que son el mismo post de 411 tres veces, con los mismos
		# articulos): se lee fichero a fichero soltando lo ya leido, y un fichero
		# repetido con los mismos articulos cuenta una vez.
		files, seen = [], set()
		for _ev, f in ET.iterparse(_HeadThen(head, fh), events=('end',)):
			if not f.tag.endswith('file'):
				continue
			subject = f.get('subject') or ''
			m = re.search(r'"([^"]+)"', subject)
			name = m.group(1) if m else subject
			segs = []
			for s in f.iter():
				if s.tag.endswith('segment') and s.text:
					try: num = int(s.get('number') or 0)
					except ValueError: num = 0
					try: nb = int(s.get('bytes') or 0)
					except ValueError: nb = 0
					segs.append((num, nb, s.text.strip()))
			f.clear()
			if not segs:
				continue
			segs.sort(key=lambda x: x[0])
			sig = (segs[0][2], segs[-1][2], len(segs))
			if sig in seen:
				continue
			seen.add(sig)
			files.append({'name': name, 'subject': subject, 'segments': segs,
						  'bytes': sum(x[1] for x in segs)})
		return files, head
	finally:
		try: fh.close()
		except Exception: pass
		if outer is not None:
			try: outer.close()
			except Exception: pass


def parse_nzb(raw):
	"""Lista de ficheros: {'name','subject','segments':[(n,bytes,msgid)],'bytes'}.
	raw: bytes o str del NZB (en claro o gzip). Para un NZB en disco, mejor
	read_nzb(ruta), que no lo carga entero (v2.0.44)."""
	return read_nzb(raw if not isinstance(raw, str) else raw.encode('utf-8', 'replace'))[0]


def classify(name):
	n = (name or '').strip().lower()
	if _EXTRA_EXT.search(n): return 'par2' if n.endswith('.par2') else 'extra'
	if _VIDEO_EXT.search(n): return 'video'
	if _7Z_EXT.search(n): return '7z'
	if _RAR_EXT.search(n): return 'rar'
	return 'obfuscated'


_RE_NUMEXT = re.compile(r'^(.*)\.(\d{1,4})$')


def numeric_volumes(files):
	"""v2.0.37 (NZB de Avatar Extended de ExKinoRay, 17-nov-2026): volumenes
	renombrados a <hash>.1, .2 ... .214, sin ceros delante. Por nombre solo los
	de tres cifras parecian RAR (.100-.214) y los de una o dos, ofuscados, asi
	que el primero no se encontraba. Si hay un juego asi (3 o mas con el mismo
	nombre y numeros de distinta longitud), se devuelve en orden numerico; si
	no, []."""
	groups = {}
	for f in files:
		if classify(f.get('name')) in ('par2', 'extra'):
			continue
		m = _RE_NUMEXT.match(f.get('name') or '')
		if m:
			groups.setdefault(m.group(1).lower(), []).append((int(m.group(2)), len(m.group(2)), f))
	best = None
	for g in groups.values():
		if len(g) >= 3 and len({ln for _n, ln, _f in g}) > 1:
			if best is None or sum(f['bytes'] for _n, _l, f in g) > sum(f['bytes'] for _n, _l, f in best):
				best = g
	return [f for _n, _l, f in sorted(best, key=lambda x: x[0])] if best else []


def pick_media(files):
	"""(fichero de video candidato, tipo por nombre).

	tipo: 'video' (nombre de video), 'rar' (volumenes RAR por nombre),
	'7z', 'obfuscated' (nombre aleatorio: hay que mirar los bytes) o None.
	Se elige el MAYOR fichero que no sea par2/extra: en un release normal es
	el video; en uno ofuscado el video tambien es, con mucho, el mas grande.
	"""
	cands = [f for f in files if classify(f['name']) not in ('par2', 'extra')]
	if not cands:
		return None, None
	kinds = {classify(f['name']) for f in cands}
	nums = numeric_volumes(cands) if 'video' not in kinds else []
	if nums:
		return nums[0], 'rar'
	if 'video' in kinds:
		vids = [f for f in cands if classify(f['name']) == 'video']
		vid = max(vids, key=lambda f: f['bytes'])
		rest = [f for f in cands if classify(f['name']) != 'video']
		# v2.0.27. MEASURED (kodi.log 5-nov-2026, The Rockford Files 2x05,
		# "1080p.BluRay" announced at ~4 GB): the stream was an 80 MB MKV of
		# 66 seconds. A video by name next to an archive many times its size
		# (or named "sample") is the sample: the release is the archive.
		if rest and (_SAMPLE_NAME.search(vid['name'] or '')
					 or sum(f['bytes'] for f in rest) > SAMPLE_FACTOR * vid['bytes']):
			cands, kinds = rest, {classify(f['name']) for f in rest}
		else:
			return vid, 'video'
	if 'rar' in kinds:
		rars = [f for f in cands if classify(f['name']) == 'rar']
		return sorted(rars, key=lambda f: f['name'].lower())[0], 'rar'
	if '7z' in kinds:
		return max(cands, key=lambda f: f['bytes']), '7z'
	return max(cands, key=lambda f: f['bytes']), 'obfuscated'


# ------------------------------------------------------------ containers ----
def _vint(b, i):
	v, sh = 0, 0
	while True:
		c = b[i]; i += 1
		v |= (c & 0x7F) << sh; sh += 7
		if not c & 0x80:
			return v, i


def sniff(data):
	"""('mkv'|'mp4'|'avi'|'ts'|'m2ts'|'rar'|'7z'|'unknown', detalle)."""
	if not data:
		return 'unknown', 'empty'
	if data[:4] == b'\x1a\x45\xdf\xa3':
		return 'mkv', 'Matroska'
	if data[4:8] == b'ftyp':
		return 'mp4', 'MP4/ISO'
	if data[:4] == b'RIFF' and data[8:12] == b'AVI ':
		return 'avi', 'AVI'
	if len(data) > 376 and data[0] == 0x47 and data[188] == 0x47 and data[376] == 0x47:
		return 'ts', 'MPEG-TS'
	# v2.0.32: M2TS de Blu-ray (paquetes de 192 bytes: 4 de reloj + 188 de TS).
	# kodi.log del 12-nov-2026: American Psycho de DIYHDHome y Zootopia 2 de TMT
	# eran el .m2ts de la pelicula y salian como 'UNKNOWN ... not streamable'.
	if len(data) > 388 and data[4] == 0x47 and data[196] == 0x47 and data[388] == 0x47:
		return 'm2ts', 'Blu-ray M2TS'
	if data[:7] == b'Rar!\x1a\x07\x00':
		return 'rar', 'RAR4 ' + _rar4_method(data)
	if data[:8] == b'Rar!\x1a\x07\x01\x00':
		return 'rar', 'RAR5 ' + _rar5_method(data)
	if data[:6] == b'7z\xbc\xaf\x27\x1c':
		return '7z', '7-Zip'
	# v2.0.33 (kodi.log del 13-nov-2026, Avatar Fire and Ash UHD BluRay de MTeam):
	# una imagen de disco empieza con 32 KB a cero y en el sector 16 lleva la
	# firma ISO 9660 (CD001) o UDF (BEA01, la de los Blu-ray). Salia como
	# 'UNKNOWN (0000000000000000)'.
	if len(data) >= 0x8006 and data[0x8001:0x8006] in (b'CD001', b'BEA01'):
		return 'iso', 'disc image'
	return 'unknown', data[:8].hex()


def _rar4_method(data):
	i = 7
	try:
		while i + 7 < len(data):
			htype = data[i + 2]
			flags = int.from_bytes(data[i + 3:i + 5], 'little')
			hsize = int.from_bytes(data[i + 5:i + 7], 'little')
			if htype == 0x74:
				method = data[i + 25]
				enc = ' encrypted' if flags & 0x04 else ''
				return ('store' if method == 0x30 else 'compressed') + enc
			add = int.from_bytes(data[i + 7:i + 11], 'little') if (flags & 0x8000 and htype != 0x73) else 0
			if hsize < 7: break
			i += hsize + add
	except Exception:
		pass
	return '?'


def _rar5_method(data):
	i = 8
	try:
		while i < len(data) - 16:
			i += 4
			hsize, j = _vint(data, i); start = j
			htype, j = _vint(data, j); hflags, j = _vint(data, j)
			if hflags & 1: _, j = _vint(data, j)
			dsize = 0
			if hflags & 2: dsize, j = _vint(data, j)
			if htype == 4: return 'encrypted headers'
			if htype == 2:
				fflags, j = _vint(data, j); _, j = _vint(data, j); _, j = _vint(data, j)
				if fflags & 2: j += 4
				if fflags & 4: j += 4
				comp, j = _vint(data, j)
				return 'store' if ((comp >> 7) & 7) == 0 else 'compressed'
			i = start + hsize + dsize
	except Exception:
		pass
	return '?'


# ------------------------------------------------------------------ RAR -----
_RE_SUBJ_IDX = re.compile(r'[\[(](\d+)\s*(?:/|of)\s*(\d+)[\])]')
_RE_PARTN = re.compile(r'\.part(\d+)\.rar$', re.I)
_RE_OLDVOL = re.compile(r'\.([r-z])(\d\d)$', re.I)
_RE_NUMVOL = re.compile(r'\.(\d{3})$')


def _vol_key(name):
	n = name.lower()
	m = _RE_PARTN.search(n)
	if m: return (0, int(m.group(1)))
	if n.endswith('.rar'): return (1, -1)
	m = _RE_OLDVOL.search(n)
	if m: return (1, (ord(m.group(1)) - ord('r')) * 100 + int(m.group(2)))
	m = _RE_NUMVOL.search(n)
	if m: return (2, int(m.group(1)))
	return (9, 0)


def _vol_stem(name):
	n = name.lower()
	for rx in (_RE_PARTN, _RE_OLDVOL, _RE_NUMVOL):
		m = rx.search(n)
		if m:
			return n[:m.start()]
	return n[:-4] if n.endswith('.rar') else n


def _subject_index(f, pos):
	m = _RE_SUBJ_IDX.search(f.get('subject') or '')
	return int(m.group(1)) if m else pos


def rar_candidates(files):
	"""Ficheros ofuscados que pueden ser volumenes, en el orden del asunto
	('[03/45]') o del NZB. Si varios comparten nombre y ese grupo es el grueso
	del release, se descartan los de otro nombre (un fichero ajeno colado)."""
	obf = [f for f in files if classify(f['name']) == 'obfuscated']
	if not obf:
		return []
	groups = {}
	for f in obf:
		groups.setdefault(f['name'], []).append(f)
	best = max(groups.values(), key=lambda g: sum(x['bytes'] for x in g))
	if len(best) >= 2 and sum(x['bytes'] for x in best) >= 0.5 * sum(x['bytes'] for x in obf):
		obf = best
	order = sorted(enumerate(obf), key=lambda p: _subject_index(p[1], p[0]))
	return [f for _, f in order]


def rar_volumes(files):
	"""Volumenes de un RAR en orden, o [].

	Con nombre: .partNN.rar, .rar + .r00/.r01..., o .001/.002...
	Ofuscados: orden del indice del asunto ('[03/45]') o el del NZB; se
	quedan los ficheros del tamano de los volumenes grandes mas el ultimo,
	mas pequeno, que va justo detras. El motor comprueba despues cada
	cabecera, asi que un orden equivocado da error, nunca datos cruzados.
	"""
	cands = [f for f in files if classify(f['name']) not in ('par2', 'extra')]
	nums = numeric_volumes(cands)
	if nums:
		return nums
	named = [f for f in cands if classify(f['name']) == 'rar']
	if named:
		# Puede haber otros RAR en el NZB (subtitulos, sample): se agrupan por
		# nombre base y se queda el grupo que mas pesa.
		groups = {}
		for f in named:
			groups.setdefault(_vol_stem(f['name']), []).append(f)
		best = max(groups.values(), key=lambda g: sum(x['bytes'] for x in g))
		return sorted(best, key=lambda f: _vol_key(f['name']))
	order = rar_candidates(files)
	if not order:
		return []
	big = max(f['bytes'] for f in order)
	# Los volumenes grandes seguidos y, detras, los mas pequenos que vengan:
	# cuantos volumenes hacen falta lo dicen despues las cabeceras del RAR.
	vols, tail = [], False
	for f in order:
		if f['bytes'] >= 0.9 * big:
			if tail:
				break
			vols.append(f)
		elif vols:
			vols.append(f)
			tail = True
	return vols


# -------------------------------------------------------------- 7z store ----
# v2.0.28: un 7z 'store' (sin compresion), como los reproduce TMDb Movies
# (usenet/nzb.py): tras la cabecera de inicio de 32 bytes viene el contenido
# tal cual. Firma (6) + version (2) + CRC (4) + NextHeaderOffset (8) +
# NextHeaderSize (8) + CRC (4). Los datos empaquetados van de 32 a
# 32 + NextHeaderOffset y el archivo entero mide 32 + offset + size. Un 7z
# partido (.7z.001, .002...) es ese mismo archivo cortado a trozos iguales, sin
# cabeceras en los trozos siguientes. Si el contenido va comprimido, lo que hay
# en el byte 32 no es un video y el motor lo dice (no se sirven bytes rotos).
_RE_7ZVOL = re.compile(r'\.7z\.(\d+)$', re.I)


def _7z_stem(name):
	n = (name or '').lower()
	m = _RE_7ZVOL.search(n)
	if m: return n[:m.start()]
	return n[:-3] if n.endswith('.7z') else n


def _7z_key(name):
	m = _RE_7ZVOL.search((name or '').lower())
	return int(m.group(1)) if m else 0


def seven_volumes(files):
	"""Volumenes del 7z en orden (un .7z suelto es un juego de un volumen), o [].
	Si hay varios 7z en el NZB se queda el grupo que mas pesa."""
	named = [f for f in files if classify(f['name']) == '7z']
	if not named:
		return []
	groups = {}
	for f in named:
		groups.setdefault(_7z_stem(f['name']), []).append(f)
	best = max(groups.values(), key=lambda g: sum(x['bytes'] for x in g))
	return sorted(best, key=lambda f: _7z_key(f['name']))


def parse_7z(data):
	"""Cabecera de inicio de un 7z -> {'data_off': 32, 'packed': n, 'archive': total}.
	ValueError si no es un 7z o la cabecera no tiene sentido."""
	if len(data) < 32 or data[:6] != b'7z\xbc\xaf\x27\x1c':
		raise ValueError('not a 7z archive')
	import struct
	off, size = struct.unpack_from('<QQ', data, 12)
	if off <= 0:
		raise ValueError('7z without file data')
	if size <= 0:
		raise ValueError('7z header missing')
	return {'data_off': 32, 'packed': off, 'archive': 32 + off + size}


# ------------------------------------------------- 7z: lo que hay dentro ---
# v2.0.36: un pack de temporada publicado como UN solo 7z 'store' (todos los
# episodios dentro, nombres de fuera ofuscados o con solo la temporada) se
# rechazaba: el motor servia lo que hubiera en el byte 32, que era el primer
# fichero guardado (otro episodio, o un .nfo). Los nombres de verdad y donde
# empieza cada fichero van en la cabecera final del 7z (NextHeader). Se lee
# aqui, siguiendo la especificacion del formato (7zFormat.txt), para elegir
# el episodio pedido -- o el video mayor si el primero no lo es -- y servir
# solo ese trozo. Solo con el metodo Copy (sin compresion): lo demas no se
# puede servir por rangos y se dice claro.
_7Z_COPY = b'\x00'
_7Z_LZMA = b'\x03\x01\x01'
_7Z_LZMA2 = b'\x21'
_7Z_AES = b'\x06\xf1\x07\x01'


# ------------------------------------------- 7z cifrado (AES-256) -----------
# v2.0.37: posts con la clave en el NZB (<meta type="password">). La clave sale
# de SHA-256 repetido 2^n veces (hashlib, en C); el descifrado necesita AES en C:
# script.module.pycryptodome (dependencia opcional de addon.xml). Sin el, el
# release se dice 'needs script.module.pycryptodome' y se pasa al siguiente.
AES_MODULE = 'script.module.pycryptodome'
_KEYS = {}


class NeedsAES(ValueError):
	pass


AES_PATHS = []   # carpetas lib del modulo (las pone el servicio): recien instalado
				 # no esta en sys.path del interprete que ya corria


def aes_module():
	"""(modulo AES de pycryptodome, nombre) o (None, None)."""
	import sys as _sys, os as _os
	for d in AES_PATHS:
		if d and d not in _sys.path and _os.path.isdir(d):
			_sys.path.append(d)
	for name in ('Cryptodome.Cipher.AES', 'Crypto.Cipher.AES'):
		try:
			mod = __import__(name, fromlist=['AES'])
			if hasattr(mod, 'new') and hasattr(mod, 'MODE_CBC'):
				return mod, name.split('.')[0]
		except Exception:
			continue
	return None, None


def aes_params(props):
	"""(potencia de ciclos, sal, iv de 16 bytes) de las propiedades del coder AES."""
	if not props:
		raise ValueError('7z AES without properties')
	b0 = props[0]
	ncp = b0 & 0x3F
	if not b0 & 0xC0:
		return ncp, b'', b'\x00' * 16
	if len(props) < 2:
		raise ValueError('7z AES properties truncated')
	b1 = props[1]
	ssize = ((b0 >> 7) & 1) + (b1 >> 4)
	isize = ((b0 >> 6) & 1) + (b1 & 0x0F)
	salt = props[2:2 + ssize]
	iv = props[2 + ssize:2 + ssize + isize]
	return ncp, salt, (iv + b'\x00' * 16)[:16]


def aes_key(password, salt, ncp):
	"""Clave de 7-Zip: SHA-256 de (sal + clave UTF-16LE + contador) 2^ncp veces.
	Por tandas de 4096 vueltas: ~10 veces mas rapido que una a una."""
	ck = (password, salt, ncp)
	if ck in _KEYS:
		return _KEYS[ck]
	import hashlib
	pw = (password or '').encode('utf-16-le')
	if ncp == 0x3F:
		key = (salt + pw + b'\x00' * 32)[:32]
	else:
		if ncp > 24:
			raise ValueError('7z AES with too many key rounds')
		h = hashlib.sha256()
		pre = salt + pw
		total, i, step = 1 << ncp, 0, 4096
		while i < total:
			n = min(step, total - i)
			h.update(b''.join(pre + (i + j).to_bytes(8, 'little') for j in range(n)))
			i += n
		key = h.digest()
	_KEYS[ck] = key
	while len(_KEYS) > 16: _KEYS.pop(next(iter(_KEYS)))
	return key


def aes_cipher(props, password):
	"""Funcion iv -> descifrador CBC, y el iv de la carpeta."""
	if not password:
		raise ValueError('7z encrypted with a password and the NZB has none')
	mod, _ = aes_module()
	if mod is None:
		raise NeedsAES('7z encrypted with a password: needs %s' % AES_MODULE)
	ncp, salt, iv = aes_params(props)
	key = aes_key(password, salt, ncp)
	return (lambda v: mod.new(key, mod.MODE_CBC, v)), iv


def aes_decrypt(props, password, data):
	new, iv = aes_cipher(props, password)
	data = data[:len(data) - len(data) % 16]
	return new(iv).decrypt(data)


def aes_probe(mb=16):
	"""(modulo, MB/s descifrando) para el kodi.log; (None, 0) sin pycryptodome."""
	mod, name = aes_module()
	if mod is None:
		return None, 0.0
	import os as _os
	buf = _os.urandom(1048576) * mb
	t = time.time()
	mod.new(b'k' * 32, mod.MODE_CBC, b'\x00' * 16).decrypt(buf)
	return name, mb / max(1e-6, time.time() - t)


# ------------------------------------------- solo video (v2.0.37) -----------
# Lucian, 17-nov-2026: el motor es para peliculas, series, documentales y
# programas de TV (MKV, MP4, AVI, TS, M2TS). Musica, juegos, programas,
# aplicaciones y documentos no se reproducen: se avisa de que ese NZB no se
# puede reproducir en luc_kodi y de que trae.
_KIND_EXT = {
	'music': ('flac', 'mp3', 'm4a', 'aac', 'alac', 'wav', 'aif', 'aiff', 'ogg', 'oga', 'opus', 'wma',
			  'ape', 'wv', 'dsf', 'dff', 'mka', 'tak', 'tta'),
	'a program or app': ('exe', 'msi', 'dmg', 'pkg', 'apk', 'xapk', 'apks', 'ipa', 'appx', 'msix', 'deb',
						 'rpm', 'jar', 'appimage', 'run', 'bat', 'cmd', 'sh', 'dll'),
	'a game': ('nsp', 'xci', 'nsz', '3ds', 'cia', 'wbfs', 'rvz', 'gcm', 'chd', 'cso', 'pbp', 'vpk', 'wad',
			   'gba', 'nds', 'sfc', 'smc', 'n64', 'z64'),
	'a document or book': ('pdf', 'epub', 'mobi', 'azw', 'azw3', 'cbr', 'cbz', 'cb7', 'djvu', 'doc', 'docx',
						   'odt', 'rtf', 'xls', 'xlsx', 'ppt', 'pptx', 'fb2', 'lit'),
	'pictures': ('jpg', 'jpeg', 'png', 'gif', 'webp', 'heic', 'raw', 'cr2', 'nef', 'tif', 'tiff', 'bmp'),
	'video': ('mkv', 'mp4', 'm4v', 'avi', 'ts', 'm2ts', 'mov', 'wmv', 'webm', 'mpg', 'mpeg', 'vob'),
}
NOT_VIDEO = ('music', 'a program or app', 'a game', 'a document or book', 'pictures')
PLAYABLE = 'Fen Light Usenet only plays films and TV (MKV, MP4, AVI, TS, M2TS)'


def ext_of(name):
	n = (name or '').lower().rsplit('/', 1)[-1]
	return n.rsplit('.', 1)[-1] if '.' in n else ''


def content_kind(items):
	"""(clase, ejemplo) de lo que mas pesa en [(nombre, bytes)], o (None, '').
	Clases: 'video' o una de NOT_VIDEO."""
	weight, sample = {}, {}
	for name, size in items:
		e = ext_of(name)
		for kind, exts in _KIND_EXT.items():
			if e in exts:
				weight[kind] = weight.get(kind, 0) + int(size or 0) + 1
				sample.setdefault(kind, (name or '').rsplit('/', 1)[-1])
				break
	if not weight:
		return None, ''
	kind = max(weight, key=lambda k: weight[k])
	return kind, sample[kind]


def nzb_meta(raw, kind):
	"""v2.0.37: <meta type="kind"> de la cabecera del NZB, o None."""
	try:
		if isinstance(raw, str):
			raw = raw.encode('utf-8', 'replace')
		if raw[:2] == b'\x1f\x8b':
			# v2.0.44: solo la cabecera, no el NZB entero descomprimido otra vez
			import gzip
			import io
			with gzip.GzipFile(fileobj=io.BytesIO(raw), mode='rb') as g:
				raw = g.read(NZB_HEAD)
		raw = raw[:NZB_HEAD]
		head = raw[:raw.find(b'<file')] if b'<file' in raw else raw
		m = re.search(rb'<meta[^>]*type=["\']' + re.escape(kind.encode()) + rb'["\'][^>]*>([^<]*)</meta>', head, re.I)
		if not m:
			return None
		import html
		v = html.unescape(m.group(1).decode('utf-8', 'replace')).strip()
		return v or None
	except Exception:
		return None


def nzb_password(raw):
	"""v2.0.37: <meta type="password"> de la cabecera del NZB, o None."""
	return nzb_meta(raw, 'password')


class _Reader7z(object):
	def __init__(self, data):
		self.d, self.i = data, 0

	def byte(self):
		if self.i >= len(self.d):
			raise ValueError('7z header truncated')
		b = self.d[self.i]; self.i += 1
		return b

	def take(self, n):
		if n < 0 or self.i + n > len(self.d):
			raise ValueError('7z header truncated')
		out = self.d[self.i:self.i + n]; self.i += n
		return out

	def num(self):
		first = self.byte()
		mask, value = 0x80, 0
		for k in range(8):
			if not first & mask:
				return value | ((first & (mask - 1)) << (8 * k))
			value |= self.byte() << (8 * k)
			mask >>= 1
		return value

	def bits(self, count):
		out, cur, mask = [], 0, 0
		for _ in range(count):
			if not mask:
				cur, mask = self.byte(), 0x80
			out.append(bool(cur & mask)); mask >>= 1
		return out

	def defined(self, count):
		if self.byte():
			return [True] * count
		return self.bits(count)


def _7z_pack_info(r):
	pos = r.num(); count = r.num(); sizes = [0] * count
	while True:
		t = r.byte()
		if t == 0x00: return pos, sizes
		if t == 0x09: sizes = [r.num() for _ in range(count)]
		elif t == 0x0A:
			d = r.defined(count); r.take(4 * sum(d))
		else: raise ValueError('7z pack info: unknown field %d' % t)


def _7z_folder(r):
	coders, n_in, n_out = [], 0, 0
	for _ in range(r.num()):
		flag = r.byte()
		cid = r.take(flag & 0x0F)
		ci, co = (r.num(), r.num()) if flag & 0x10 else (1, 1)
		props = r.take(r.num()) if flag & 0x20 else b''
		coders.append({'id': cid, 'props': props}); n_in += ci; n_out += co
	bound = set()
	for _ in range(n_out - 1):
		r.num(); bound.add(r.num())             # pares de enlace (entrada, salida)
	packed = n_in - (n_out - 1)
	if packed > 1:
		for _ in range(packed): r.num()
	# v2.0.37: la salida final es la que no alimenta a otro coder (en LZMA + AES
	# de una cabecera cifrada es la del LZMA, no la ultima de la lista)
	final = [k for k in range(n_out) if k not in bound]
	return {'coders': coders, 'outs': n_out, 'packed': packed, 'final': final[0] if final else n_out - 1}


def _7z_unpack_info(r):
	if r.byte() != 0x0B: raise ValueError('7z: folder list expected')
	n = r.num()
	if r.byte(): raise ValueError('7z: external folders not supported')
	folders = [_7z_folder(r) for _ in range(n)]
	if r.byte() != 0x0C: raise ValueError('7z: unpack sizes expected')
	for f in folders:
		f['sizes'] = [r.num() for _ in range(f['outs'])]
		f['size'] = f['sizes'][f['final']] if f['outs'] > 1 else f['sizes'][0]
		f['crc'] = False
	while True:
		t = r.byte()
		if t == 0x00: return folders
		if t == 0x0A:
			d = r.defined(n); r.take(4 * sum(d))
			for f, ok in zip(folders, d): f['crc'] = ok
		else: raise ValueError('7z unpack info: unknown field %d' % t)


def _7z_substreams(r, folders):
	counts = [1] * len(folders); sizes = None
	while True:
		t = r.byte()
		if t == 0x00: break
		if t == 0x0D: counts = [r.num() for _ in folders]
		elif t == 0x09:
			sizes = []
			for f, c in zip(folders, counts):
				if not c: continue
				part = [r.num() for _ in range(c - 1)]
				sizes.append(part + [f['size'] - sum(part)])
		elif t == 0x0A:
			want = sum(c for f, c in zip(folders, counts) if not (c == 1 and f['crc']))
			d = r.defined(want); r.take(4 * sum(d))
		else: raise ValueError('7z substreams: unknown field %d' % t)
	if sizes is None:
		sizes = [[f['size']] for f, c in zip(folders, counts) if c]
	return counts, sizes


def _7z_streams_info(r):
	out = {'pack_pos': 0, 'pack_sizes': [], 'folders': [], 'counts': None, 'sizes': None}
	while True:
		t = r.byte()
		if t == 0x00: break
		if t == 0x06: out['pack_pos'], out['pack_sizes'] = _7z_pack_info(r)
		elif t == 0x07: out['folders'] = _7z_unpack_info(r)
		elif t == 0x08: out['counts'], out['sizes'] = _7z_substreams(r, out['folders'])
		else: raise ValueError('7z streams info: unknown field %d' % t)
	if out['counts'] is None:
		out['counts'] = [1] * len(out['folders'])
		out['sizes'] = [[f['size']] for f in out['folders']]
	return out


def _7z_files(r):
	n = r.num(); empty = [False] * n; names = [''] * n
	while True:
		t = r.byte()
		if t == 0x00: break
		size = r.num()
		body = r.take(size)
		if t == 0x0E:
			empty = _Reader7z(body).bits(n)
		elif t == 0x11:
			if body[:1] != b'\x00': raise ValueError('7z: external names not supported')
			names = body[1:].decode('utf-16-le', 'replace').split('\x00')[:n]
			names += [''] * (n - len(names))
	return [{'name': nm, 'empty': em} for nm, em in zip(names, empty)]


def _7z_decode_header(info, read, password=None):
	"""Cabecera codificada (0x17): va comprimida con LZMA o LZMA2 en otro sitio
	del archivo. read(posicion_desde_byte_32, longitud) -> bytes.
	v2.0.37 (kodi.log del 17-nov-2026): los 7z de 150 MB + 500 MB llevan la
	cabecera cifrada con AES-256 (LZMA + AES) y la clave en el propio NZB
	(<meta type="password">): se descifra primero y luego se descomprime."""
	try:
		import lzma
	except ImportError:
		raise ValueError('7z header is compressed and this Kodi has no lzma module')
	if len(info['folders']) != 1:
		raise ValueError('7z header packed in an unusual way')
	f = info['folders'][0]
	coders = f['coders']
	packed = None
	aes = [k for k, c in enumerate(coders) if c['id'] == _7Z_AES]
	if aes:
		if len(aes) > 1 or len(coders) > 2:
			raise ValueError('7z header packed in an unusual way')
		k = aes[0]
		packed = read(info['pack_pos'], sum(info['pack_sizes']))
		packed = aes_decrypt(coders[k]['props'], password, packed)[:f['sizes'][k]]
		coders = [c for j, c in enumerate(coders) if j != k]
		if not coders:
			return packed[:f['size']]
	if len(coders) != 1:
		raise ValueError('7z header packed in an unusual way')
	c = coders[0]
	if packed is None:
		packed = read(info['pack_pos'], sum(info['pack_sizes']))
	if c['id'] == _7Z_LZMA and len(c['props']) >= 5:
		d = c['props'][0]
		flt = {'id': lzma.FILTER_LZMA1, 'lc': d % 9, 'lp': (d // 9) % 5, 'pb': d // 45,
			   'dict_size': int.from_bytes(c['props'][1:5], 'little')}
	elif c['id'] == _7Z_LZMA2 and c['props']:
		p = c['props'][0]
		if p > 40: raise ValueError('7z: invalid LZMA2 properties (%d)' % p) # v2.0.41: 41-255 no existen en el formato
		flt = {'id': lzma.FILTER_LZMA2, 'dict_size': 0xFFFFFFFF if p == 40 else (2 | (p & 1)) << (p // 2 + 11)}
	elif c['id'] == _7Z_COPY:
		return packed[:f['size']]
	else:
		raise ValueError('7z header packed with an unknown method')
	dec = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=[flt])
	return dec.decompress(packed, max_length=f['size'])


def seven_entries(header, read, password=None):
	"""Ficheros de un 7z a partir de su cabecera final (NextHeader, ya leida).

	Devuelve [{'name', 'offset', 'size', 'stored'}], donde offset cuenta desde
	el byte 32 del archivo (donde empiezan los datos empaquetados) y 'stored'
	dice si se puede servir tal cual (metodo Copy). Los directorios y ficheros
	vacios no salen. read(posicion, longitud) solo hace falta si la cabecera
	va comprimida. ValueError si la cabecera no se entiende."""
	r = _Reader7z(header)
	t = r.byte()
	if t == 0x17:
		header = _7z_decode_header(_7z_streams_info(r), read, password)
		r = _Reader7z(header)
		t = r.byte()
	if t != 0x01:
		raise ValueError('7z header not found')
	info, files = None, []
	while True:
		t = r.byte()
		if t == 0x00: break
		if t == 0x02:                             # propiedades del archivo
			while r.num(): r.take(r.num())
		elif t == 0x03: raise ValueError('7z: additional streams not supported')
		elif t == 0x04: info = _7z_streams_info(r)
		elif t == 0x05: files = _7z_files(r)
		else: raise ValueError('7z header: unknown field %d' % t)
	if not info:
		return []
	# donde empieza cada stream empaquetado y a que carpeta va
	pos = info['pack_pos']; pack_starts = []
	for sz in info['pack_sizes']:
		pack_starts.append(pos); pos += sz
	streams, k = [], 0
	sub = iter(info['sizes'])
	for f, cnt in zip(info['folders'], info['counts']):
		start = pack_starts[k] if k < len(pack_starts) else None
		k += f['packed']
		if not cnt:
			continue
		# v2.0.37: AES + Copy (store cifrado) tambien se sirve por rangos: en CBC
		# el byte n del claro es el byte n del cifrado
		aes = [c for c in f['coders'] if c['id'] == _7Z_AES]
		plain = [c for c in f['coders'] if c['id'] != _7Z_AES]
		stored = (len(aes) <= 1 and len(plain) <= 1 and all(c['id'] == _7Z_COPY for c in plain)
				  and f['packed'] == 1 and start is not None)
		fpack = info['pack_sizes'][k - f['packed']] if 0 <= k - f['packed'] < len(info['pack_sizes']) else 0
		off = start or 0
		for sz in next(sub):
			streams.append({'offset': off, 'size': sz, 'stored': stored, 'encrypted': bool(aes),
							'aes': aes[0]['props'] if aes else None, 'fstart': start or 0, 'fpack': fpack})
			off += sz
	out, si = [], 0
	for fl in files:
		if fl['empty']:
			continue
		if si >= len(streams):
			break
		e = dict(streams[si]); e['name'] = fl['name']; si += 1
		out.append(e)
	if not files:
		out = [dict(s, name='') for s in streams]
	return out


_EP_S = re.compile(r's(\d{1,2})[ ._-]?e(\d{1,3})((?:[ ._-]?e\d{1,3})*)(?:[ ._-]?-[ ._-]?e?(\d{1,3}))?', re.I)
_EP_X = re.compile(r'(?<![\d])(\d{1,2})x(\d{2,3})(?![\d])', re.I)


def episode_pairs(text):
	"""v2.0.36: todos los (temporada, episodio) que declara un nombre:
	S01E05, S01E05E06, S01E05-E07, S01E05-07, 1x05."""
	pairs = set()
	t = (text or '').lower()
	for m in _EP_S.finditer(t):
		s, e = int(m.group(1)), int(m.group(2))
		pairs.add((s, e))
		for extra in re.findall(r'e(\d{1,3})', m.group(3) or ''):
			pairs.add((s, int(extra)))
		if m.group(4):
			last = int(m.group(4))
			if e < last <= e + 40:
				pairs.update((s, x) for x in range(e + 1, last + 1))
	for m in _EP_X.finditer(t):
		pairs.add((int(m.group(1)), int(m.group(2))))
	return pairs


MIN_INNER_VIDEO = 50 * 1024 * 1024


def pick_inner(entries, season=None, episode=None):
	"""(entrada, motivo) del fichero que hay que servir de un archivo con
	varios dentro. Con temporada y episodio: el que los nombra; si los nombres
	no dicen ningun episodio y solo hay un video, ese. Sin episodio: el video
	mayor. (None, motivo) si no se puede elegir sin riesgo de poner otro."""
	vids = [e for e in entries if e['size'] >= MIN_INNER_VIDEO
			and not _SAMPLE_NAME.search(e.get('name') or '')
			and (not e.get('name') or _VIDEO_EXT.search(e['name']) or not _EXTRA_EXT.search(e['name']))]
	if not vids:
		return None, 'no video file inside the archive'
	if season is not None and episode is not None:
		want = (int(season), int(episode))
		named = [e for e in vids if episode_pairs(e.get('name'))]
		hits = [e for e in named if want in episode_pairs(e.get('name'))]
		if hits:
			return max(hits, key=lambda e: e['size']), None
		if named:
			return None, 'the archive has no file for S%02dE%02d' % want
		if len(vids) > 1:
			return None, 'season pack with hidden file names inside the archive: S%02dE%02d cannot be picked' % want
		return vids[0], None
	return max(vids, key=lambda e: e['size']), None


def _u16(b, i): return b[i] | (b[i + 1] << 8)
def _u32(b, i): return b[i] | (b[i + 1] << 8) | (b[i + 2] << 16) | (b[i + 3] << 24)


def parse_rar(data):
	"""Cabecera del fichero dentro de UN volumen RAR (4 o 5).

	Devuelve dict: fmt (4|5), data_off (donde empiezan los datos en este
	volumen), data_size (cuantos datos lleva este volumen), unp_size (tamano
	total del fichero), store (sin compresion), encrypted, split_before,
	split_after, first_volume, name. Lanza ValueError si no se encuentra.
	"""
	if data[:7] == b'Rar!\x1a\x07\x00':
		pos, first_vol = 7, None
		while pos + 7 <= len(data):
			htype = data[pos + 2]
			flags = _u16(data, pos + 3)
			hsize = _u16(data, pos + 5)
			if hsize < 7:
				break
			if htype == 0x73:
				first_vol = bool(flags & 0x0100) or not (flags & 0x0001)
				if flags & 0x0080:
					# v2.0.37: cabeceras cifradas (-hp): lo demas lo lee usenet_rar
					return {'fmt': 4, 'encrypted': True, 'hdr_encrypted': True, 'store': True, 'data_off': 0,
							'data_size': 0, 'unp_size': 0, 'split_before': False, 'split_after': False,
							'first_volume': first_vol, 'name': ''}
				pos += hsize
				continue
			if htype in (0x74, 0x7a):
				pack = _u32(data, pos + 7)
				unp = _u32(data, pos + 11)
				method = data[pos + 25]
				nsize = _u16(data, pos + 26)
				npos = pos + 32
				if flags & 0x0100:
					pack |= _u32(data, pos + 32) << 32
					unp |= _u32(data, pos + 36) << 32
					npos = pos + 40
				if htype == 0x7a:
					pos += hsize + pack
					continue
				name = data[npos:npos + nsize].split(b'\x00')[0].decode('utf-8', 'replace')
				return {'fmt': 4, 'data_off': pos + hsize, 'data_size': pack, 'unp_size': unp,
						'store': method == 0x30, 'encrypted': bool(flags & 0x0004),
						'split_before': bool(flags & 0x0001), 'split_after': bool(flags & 0x0002),
						'first_volume': first_vol, 'name': name}
			add = _u32(data, pos + 7) if flags & 0x8000 else 0
			pos += hsize + add
		raise ValueError('RAR4 file header not found')
	if data[:8] == b'Rar!\x1a\x07\x01\x00':
		pos, first_vol, volnum = 8, None, None
		while pos + 7 < len(data):
			hsize, j = _vint(data, pos + 4)
			start = j
			htype, j = _vint(data, j)
			hflags, j = _vint(data, j)
			extra = dsize = 0
			if hflags & 0x1: extra, j = _vint(data, j)
			if hflags & 0x2: dsize, j = _vint(data, j)
			end = start + hsize
			if htype == 1:
				aflags, j = _vint(data, j)
				volnum = 0
				if aflags & 0x2: volnum, j = _vint(data, j)
				first_vol = volnum == 0
			elif htype == 4:
				return {'fmt': 5, 'encrypted': True, 'hdr_encrypted': True, 'store': True, 'data_off': 0, 'data_size': 0,
						'unp_size': 0, 'split_before': False, 'split_after': False,
						'first_volume': first_vol, 'name': '', 'volnum': volnum}
			elif htype == 2:
				fflags, j = _vint(data, j)
				unp, j = _vint(data, j)
				_, j = _vint(data, j)                 # atributos
				if fflags & 0x2: j += 4
				if fflags & 0x4: j += 4
				comp, j = _vint(data, j)
				_, j = _vint(data, j)                 # sistema
				nlen, j = _vint(data, j)
				name = data[j:j + nlen].decode('utf-8', 'replace')
				enc = False
				k = end - extra
				while extra and k < end:
					rsize, k2 = _vint(data, k)
					rtype, _ = _vint(data, k2)
					if rtype == 1: enc = True
					k = k2 + rsize
				if not fflags & 0x1:                  # no es un directorio
					return {'fmt': 5, 'data_off': end, 'data_size': dsize, 'unp_size': unp,
							'store': ((comp >> 7) & 7) == 0, 'encrypted': enc,
							'split_before': bool(hflags & 0x8), 'split_after': bool(hflags & 0x10),
							'first_volume': first_vol, 'name': name, 'volnum': volnum}
			elif htype == 5:
				break
			pos = end + dsize
		raise ValueError('RAR5 file header not found')
	raise ValueError('not a RAR volume')


def rar4_volnum(tail):
	"""v2.0.37: numero de volumen (0 = el primero) del bloque de fin de un
	volumen RAR4 (ENDARC con EARC_VOLNUMBER), mirando los ultimos bytes del
	volumen; None si no lo trae."""
	t = tail[-64:]
	for p in range(len(t) - 7, -1, -1):
		if t[p + 2] != 0x7b:
			continue
		flags = _u16(t, p + 3)
		size = _u16(t, p + 5)
		if size < 7 or p + size > len(t) or not flags & 0x0008:
			continue
		if zlib.crc32(t[p + 2:p + size]) & 0xFFFF != _u16(t, p):
			continue
		q = p + 7 + (4 if flags & 0x0002 else 0)
		if q + 2 <= p + size:
			return _u16(t, q)
	return None


# ------------------------------------------------------- archive check -----
# v2.0.33: lo que el motor no puede reproducir se sabe mirando la cabecera del
# archivo, que va en el primer articulo (~0,7 MB). Antes un RAR comprimido o
# cifrado pasaba la salud (sus articulos estan) y se veia al darle a reproducir:
# un grab y un intento perdidos. Ahora la salud lee ese articulo en los releases
# en archivo (RAR, 7z, ofuscados) y dice el motivo antes de abrir la lista.
ARCHIVE_KINDS = ('rar', 'obfuscated', '7z')
_PLAYABLE = ('mkv', 'mp4', 'avi', 'ts', 'm2ts')


SMALL_LEAD = 4 * 1024 * 1024     # fichero pequeno delante en un set RAR


def archive_verdict(data, password=None, disc=False):
	"""Motivo por el que el motor no podra reproducir un archivo cuyo primer
	articulo decodificado es `data`, o None si puede (o no se sabe).
	Solo se dice que no cuando la cabecera lo deja claro.
	v2.0.37: un RAR cifrado se reproduce si el NZB trae la clave y hay AES."""
	c, _ = sniff(data)
	if c == 'rar':
		try: h = parse_rar(data)
		except ValueError: return None
		if ext_of(h.get('name') or '') in ('img', 'mdf', 'nrg'):
			return 'disc image (%s) inside the archive' % ext_of(h.get('name')).upper()
		if h.get('encrypted'):
			if not password:
				return 'encrypted RAR without its password in the NZB'
			if aes_module()[0] is None:
				return None      # se pide instalar el modulo al reproducirlo
			if not h.get('store') and h.get('name'):
				return 'compressed RAR'
			return None
		if not h.get('store'):
			# v2.0.37: un .nfo o un .txt pequeno comprimido delante no dice nada
			# del video que viene detras (el motor lee el set entero)
			if h.get('unp_size', 0) < SMALL_LEAD and ext_of(h.get('name') or '') not in _KIND_EXT['video']:
				return None
			return 'compressed RAR'
		off = h.get('data_off') or 0
		if h.get('first_volume') is not False and not h.get('split_before') and 0 < off < len(data) - 16:
			inner, _ = sniff(data[off:off + 0x8006])
			if inner == '7z':
				return 'archive inside an archive'
			# v2.0.42: un juego RAR dentro del RAR ya se lee (usenet_nested)
		return None
	if c == 'iso':
		return None     # v2.0.37: una ISO de Blu-ray (UDF) se lee por dentro (usenet_udf)
	if c == '7z':
		try: h = parse_7z(data)
		except ValueError: return None
		if len(data) >= h['data_off'] + 4096:
			# v2.0.33 (auditoria del 13-nov-2026): 0x8006 bytes como en el RAR, que la firma de una ISO va a 32 KB
			inner, _ = sniff(data[h['data_off']:h['data_off'] + 0x8006])
			if inner in ('iso', 'rar'):
				return None     # v2.0.37: ISO de Blu-ray, se lee por dentro; v2.0.42: y un juego RAR (usenet_nested)
			# v2.0.37: un release con nombre de disco entero empieza por ficheros del
			# disco (AACS, CERTIFICATE...) que no dicen nada: lo decide el motor
			if inner not in _PLAYABLE and not disc and not _stored_extra(data[h['data_off']:h['data_off'] + 512]):
				return 'compressed 7z'
		return None
	return None


def _stored_extra(data):
	"""v2.0.36: lo primero guardado en un 7z 'store' es un .nfo, .txt o imagen,
	no datos comprimidos. El motor lee entonces la cabecera final del 7z y sirve
	el video de dentro, asi que la salud no debe darlo por comprimido."""
	if not data:
		return False
	if data[:8] == b'\x89PNG\r\n\x1a\n' or data[:3] == b'\xff\xd8\xff':
		return True
	# v2.0.37: los ficheros de un Blu-ray entero (index.bdmv, MovieObject.bdmv,
	# id.bdmv, las listas .mpls y los .clpi): el motor elige la pelicula dentro
	if data[:4] in (b'INDX', b'MOBJ', b'BDID', b'MPLS', b'HDMV'):
		return True
	text = sum(1 for b in data if b in (9, 10, 13) or 32 <= b < 127)
	return text >= 0.9 * len(data)


# ----------------------------------------------------- tipo de release ----
# v2.0.42: que se ve en la lista de cada NZB (MKV, 7Z>RAR, RAR>ISO, DISC...)
_TYPE_EXT = {'mkv': 'MKV', 'mp4': 'MP4', 'm4v': 'MP4', 'avi': 'AVI', 'ts': 'TS', 'm2ts': 'M2TS',
			 'iso': 'ISO', 'wmv': 'WMV', 'mov': 'MOV', 'webm': 'WEBM'}
_DISC_PARTS = ('.m2ts', '.mpls', '.clpi', '.bdmv')


def archive_peek(data):
	"""(contenedor, lo que va dentro) mirando el primer articulo de un
	archivo: ('RAR', 'ISO'), ('RAR', 'RAR'), ('RAR', 'DISC'), ('7Z', None)...
	Lo de dentro solo se sabe en RAR (el indice del 7z va al final)."""
	c, _ = sniff(data)
	if c == '7z':
		return '7Z', None
	if c != 'rar':
		return None, None
	try:
		h = parse_rar(data)
	except ValueError:
		return 'RAR', None
	name = (h.get('name') or '').lower().replace('\\', '/')
	if ext_of(name) == 'iso':
		return 'RAR', 'ISO'
	if 'bdmv/' in name or name.endswith(_DISC_PARTS):
		return 'RAR', 'DISC'
	off = h.get('data_off') or 0
	inner, _ = sniff(data[off:off + 0x8006]) if 0 < off < len(data) else (None, None)
	if inner in ('rar', '7z'):
		return 'RAR', inner.upper()
	if inner == 'iso':
		return 'RAR', 'ISO'
	return 'RAR', None


def release_type(files, kind, peek=None):
	"""Etiqueta corta del tipo de release, para la lista de fuentes."""
	has_par2 = any((f.get('name') or '').lower().endswith('.par2') for f in files or [])
	outer, inner = peek or (None, None)
	if kind == 'video':
		media, _k = pick_media(files)
		ext = ext_of((media or {}).get('name') or '')
		if ext == 'm2ts' and sum(1 for f in files if (f.get('name') or '').lower().endswith('.m2ts')) > 1:
			return 'DISC'
		return _TYPE_EXT.get(ext, (ext or 'VIDEO').upper()[:5])
	if kind == 'rar':
		base = 'RAR'
	elif kind == '7z':
		base = '7Z'
	elif kind == 'obfuscated':
		base = outer or 'OBF'
		if has_par2:
			base += ' PAR2'
	else:
		return None
	if inner and base.split(' ')[0] in ('RAR', '7Z'):
		head, _sp, tail = base.partition(' ')
		base = '%s>%s%s' % (head, inner, (' ' + tail) if tail else '')
	return base


def check_archive(conn, files, meter=None, password=None, disc=False, peek=None):
	"""Lee el primer articulo del archivo del NZB y devuelve el motivo por el
	que no se puede reproducir, o None. Releases sin archivo: None sin leer.
	meter (v2.0.33): lista a la que se suma lo leido, para el Usenet report."""
	media, kind = pick_media(files)
	if not media or kind not in ARCHIVE_KINDS:
		return None
	f = media
	if kind == 'rar':
		vols = rar_volumes(files)
		f = vols[0] if vols else media
	elif kind == '7z':
		vols = seven_volumes(files)
		f = vols[0] if vols else media
	code, art = conn.body(f['segments'][0][2])
	if not art:
		return None
	if meter is not None:
		meter.append(len(art))
	try:
		data = yenc_decode(art)['data']
	except ValueError:
		return None
	if peek is not None:
		try: peek.append(archive_peek(data))    # v2.0.42: tipo para la lista
		except Exception: pass
	try:
		return archive_verdict(data, password, disc)
	except ValueError:
		return None


# --------------------------------------------------------------- health -----
def sample_ids(segments, count):
	"""Message-ids repartidos por todo el fichero (incluye primero y ultimo)."""
	n = len(segments)
	if n <= count:
		return [s[2] for s in segments]
	step = (n - 1) / float(count - 1)
	idx = sorted({round(k * step) for k in range(count)})
	return [segments[k][2] for k in idx]


def check_health(conn, files, deep=40, backup=None):
	"""Comprueba la disponibilidad del video del NZB en el servidor.

	Fase 1: el primer articulo. Si falta, 'dead': el motor lo necesita para
	abrir el fichero, y el servidor tarda ~0,5 s en cada articulo que no
	tiene (un release borrado por DMCA lo esta entero).
	Fase 2: `deep` articulos repartidos por todo el fichero (40: con 15 se
	colo un remux de Coco al que le faltaba ~6%; con 40 se ve en el ~92% de
	los casos, y los STAT de articulos presentes cuestan milisegundos). Si
	falta alguno
	el release sale como 'partial' con su porcentaje (sin PAR2, cada
	articulo que falta es un salto de imagen al reproducir).

	Devuelve {'status': 'ok'|'partial'|'dead'|'empty', 'pct': int,
	          'kind': tipo por nombre, 'checked': n}
	y, si falta algo (v2.0.49), 'longest': la racha mas larga de articulos
	seguidos que faltan y 'hole': True si pasa de HOLE_RUN.
	"""
	media, kind = pick_media(files)
	if not media:
		return {'status': 'empty', 'pct': 0, 'kind': None, 'checked': 0}
	segs = media['segments']
	# RAR (por nombre, o ofuscado en varios ficheros del mismo tamano): se
	# muestrean TODOS los volumenes, no solo el primero.
	if kind in ('rar', 'obfuscated'):
		vols = rar_volumes(files)
		if len(vols) > 1:
			segs = [x for v in vols for x in v['segments']]
	elif kind == '7z': # v2.0.28: todos los volumenes del 7z, como en un RAR
		vols = seven_volumes(files)
		if len(vols) > 1:
			segs = [x for v in vols for x in v['segments']]
	elif kind == 'video' and (media.get('name') or '').lower().endswith('.m2ts'):
		# v2.0.42: un Blu-ray en ficheros sueltos se sirve entero (todos sus
		# trozos): se muestrean todos sus .m2ts, no solo el mayor
		clips = [f for f in files if (f.get('name') or '').lower().endswith('.m2ts')]
		if len(clips) > 1:
			segs = [x for f in [media] + [c for c in clips if c is not media] for x in f['segments']]
	# Fase 1: SOLO el primer articulo. Sin el, el motor no puede ni abrir el
	# fichero, asi que basta para declararlo muerto, y un 430 cuesta ~0,5 s.
	# v2.0.32 (informe L7): con proveedor de respaldo, lo que el principal no
	# tiene se pregunta alli. backup: funcion sin argumentos que da su
	# conexion (o None si no hay o no conecta).
	bk_state = [False, None]

	def _with_backup(ids, codes):
		if backup is None or all(c == NNTP_OK_STAT for c in codes):
			return codes
		if not bk_state[0]:
			bk_state[0] = True
			try:
				bk_state[1] = backup()
			except Exception:
				bk_state[1] = None
		bconn = bk_state[1]
		if bconn is None:
			return codes
		lost = [i for i, c in enumerate(codes) if c != NNTP_OK_STAT]
		try:
			again = bconn.stat_many([ids[i] for i in lost])
		except Exception:
			return codes
		codes = list(codes)
		for i, c in zip(lost, again):
			if c == NNTP_OK_STAT: codes[i] = c
		return codes

	codes = _with_backup([segs[0][2]], conn.stat_many([segs[0][2]]))
	if codes[0] != NNTP_OK_STAT:
		return {'status': 'dead', 'pct': 0, 'kind': kind, 'checked': 1}
	first = [segs[0][2], segs[len(segs) // 2][2], segs[-1][2]]
	codes = codes + _with_backup(first[1:], conn.stat_many(first[1:]))
	more = [m for m in sample_ids(segs, deep) if m not in first]
	codes2 = _with_backup(more, conn.stat_many(more)) if more else []
	allc = codes + codes2
	ok = allc.count(NNTP_OK_STAT)
	pct = round(100.0 * ok / len(allc))
	out = {'status': 'ok' if ok == len(allc) else 'partial', 'pct': pct,
		   'kind': kind, 'checked': len(allc)}
	if ok < len(allc):
		# v2.0.49: how long the hole is where a sampled article is missing. A
		# missing article or two is a short jump in the picture; a run of them
		# (several MB in a row) is a part of the film that cannot be shown. The
		# sample only says "one is missing here", so the articles right after
		# it are asked (STAT, nothing downloaded), at HOLE_POINTS places at most.
		try:
			lost = [m for m, c in zip(first + more, allc) if c != NNTP_OK_STAT][:HOLE_POINTS]
			out['longest'] = _hole_runs(conn, segs, lost, _with_backup)
			out['hole'] = out['longest'] > HOLE_RUN
		except Exception:
			pass
	return out


HOLE_RUN = 4       # more missing articles in a row than this is a hole that shows
HOLE_POINTS = 2    # sampled misses whose neighbours are asked
HOLE_PROBE = HOLE_RUN + 1


def _hole_runs(conn, segs, lost, with_backup):
	"""2.0.49: the longest run of missing articles found from these message-ids:
	each one counts as 1 and the next HOLE_PROBE articles are asked; a run stops
	at the first one the servers still have. 430s are slow (~0,5 s on Easynews),
	so at most HOLE_POINTS x HOLE_PROBE are asked."""
	pos = dict((s[2], i) for i, s in enumerate(segs))
	longest = 0
	for mid in lost:
		i = pos.get(mid)
		if i is None:
			continue
		nxt = [segs[j][2] for j in range(i + 1, min(len(segs), i + 1 + HOLE_PROBE))]
		run = 1
		if nxt:
			for c in with_backup(nxt, conn.stat_many(nxt)):
				if c == NNTP_OK_STAT:
					break
				run += 1
		longest = max(longest, run)
	return longest