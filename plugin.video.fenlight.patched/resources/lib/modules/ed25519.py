# -*- coding: utf-8 -*-
"""Ed25519 signatures (RFC 8032), pure Python: Kodi has no crypto library on every box.

Used by family remote control: commands are signed on the owner's Mac and Fen only runs
those whose signature verifies against the public key built into Fen. Extended
coordinates, one inversion per encode, so a verify takes milliseconds on a desktop and
well under a second on an Android TV box.
"""
import hashlib

_p = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_d = -121665 * pow(121666, _p - 2, _p) % _p
_I = pow(2, (_p - 1) // 4, _p)


def _sha512(data):
	return hashlib.sha512(data).digest()


def _add(P, Q):
	A = (P[1] - P[0]) * (Q[1] - Q[0]) % _p
	B = (P[1] + P[0]) * (Q[1] + Q[0]) % _p
	C = 2 * P[3] * Q[3] * _d % _p
	D = 2 * P[2] * Q[2] % _p
	E, F, G, H = B - A, D - C, D + C, B + A
	return (E * F % _p, G * H % _p, F * G % _p, E * H % _p)


def _mul(s, P):
	Q = (0, 1, 1, 0)
	while s > 0:
		if s & 1: Q = _add(Q, P)
		P = _add(P, P)
		s >>= 1
	return Q


def _equal(P, Q):
	return (P[0] * Q[2] - Q[0] * P[2]) % _p == 0 and (P[1] * Q[2] - Q[1] * P[2]) % _p == 0


def _recover_x(y, sign):
	if y >= _p: return None
	x2 = (y * y - 1) * pow(_d * y * y + 1, _p - 2, _p)
	if x2 % _p == 0:
		return None if sign else 0
	x = pow(x2, (_p + 3) // 8, _p)
	if (x * x - x2) % _p != 0: x = x * _I % _p
	if (x * x - x2) % _p != 0: return None
	if (x & 1) != sign: x = _p - x
	return x


_gy = 4 * pow(5, _p - 2, _p) % _p
_gx = _recover_x(_gy, 0)
_G = (_gx, _gy, 1, _gx * _gy % _p)


def _compress(P):
	zinv = pow(P[2], _p - 2, _p)
	x, y = P[0] * zinv % _p, P[1] * zinv % _p
	return int.to_bytes(y | ((x & 1) << 255), 32, 'little')


def _decompress(data):
	if len(data) != 32: return None
	y = int.from_bytes(data, 'little')
	sign = y >> 255
	y &= (1 << 255) - 1
	x = _recover_x(y, sign)
	if x is None: return None
	return (x, y, 1, x * y % _p)


def _expand(secret):
	h = _sha512(secret)
	a = int.from_bytes(h[:32], 'little')
	a &= (1 << 254) - 8
	a |= 1 << 254
	return a, h[32:]


def public_key(secret):
	"""32-byte public key for a 32-byte secret."""
	return _compress(_mul(_expand(secret)[0], _G))


def sign(secret, message):
	a, prefix = _expand(secret)
	A = _compress(_mul(a, _G))
	r = int.from_bytes(_sha512(prefix + message), 'little') % _L
	R = _compress(_mul(r, _G))
	h = int.from_bytes(_sha512(R + A + message), 'little') % _L
	return R + int.to_bytes((r + h * a) % _L, 32, 'little')


def verify(public, message, signature):
	"""True only for a valid signature of message under public. Never raises."""
	try:
		if len(public) != 32 or len(signature) != 64: return False
		A = _decompress(public)
		R = _decompress(signature[:32])
		if A is None or R is None: return False
		s = int.from_bytes(signature[32:], 'little')
		if s >= _L: return False
		h = int.from_bytes(_sha512(signature[:32] + public + message), 'little') % _L
		return _equal(_mul(s, _G), _add(R, _mul(h, A)))
	except Exception:
		return False
