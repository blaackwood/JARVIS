"""Visual central 'galaxia': buraco negro escuro + galaxia de estrelas.

Reage ao estado real do Jarvis (self.state), ao nivel de voz (self.amp) e ao
espectro (self.spec). O buraco negro e calculado com numpy so uma vez por
inclinacao (poucos quadros em cache); a cada tick so ha escala, rotacao de
estrelas e brilho, entao e leve para o painter de software do Qt.
"""
import math

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QColor, QImage, QPainter, QPen, QPolygonF,
                         QRadialGradient)

_NO = Qt.PenStyle.NoPen
_N_FRAMES = 7
_IW, _IH = 760, 470           # imagem do buraco negro (unidades: 1 = raio da sombra)
_XR, _YR = 4.6, 2.85


def _smooth(a, b, x):
    k = np.clip((x - a) / (b - a), 0.0, 1.0)
    return k * k * (3 - 2 * k)


def _blur(img, sigma):
    """Gaussiana por FFT (sem scipy). img: (H, W) ou (H, W, 3)."""
    H, W = img.shape[:2]
    fy = np.fft.fftfreq(H)[:, None]
    fx = np.fft.fftfreq(W)[None, :]
    g = np.exp(-2 * (math.pi * sigma) ** 2 * (fx * fx + fy * fy))
    if img.ndim == 2:
        return np.real(np.fft.ifft2(np.fft.fft2(img) * g))
    return np.stack([np.real(np.fft.ifft2(np.fft.fft2(img[..., i]) * g))
                     for i in range(img.shape[2])], -1)


_NOISE = None


def _polar_noise():
    """Ruido suave em (raio, angulo), esticado ao longo do angulo (filamentos do disco)."""
    global _NOISE
    if _NOISE is None:
        rng = np.random.default_rng(11)
        NR, NA = 192, 768
        acc = np.zeros((NR, NA))
        fy = np.fft.fftfreq(NR)[:, None]
        fx = np.fft.fftfreq(NA)[None, :]
        for (sr, sa, w) in ((9, 130, 0.40), (4, 52, 0.35), (1.8, 20, 0.25)):
            g = np.exp(-2 * math.pi ** 2 * ((fy * sr) ** 2 + (fx * sa) ** 2))
            n = np.real(np.fft.ifft2(np.fft.fft2(rng.standard_normal((NR, NA))) * g))
            n /= (n.std() + 1e-9)
            acc += w * n
        _NOISE = (acc - acc.min()) / (acc.max() - acc.min())
    return _NOISE


def _sample_noise(rn, ang):
    N = _polar_noise()
    NR, NA = N.shape
    r = np.clip(rn, 0, 1) * (NR - 1)
    a = ((ang / (2 * math.pi)) % 1.0) * NA
    r0 = np.floor(r).astype(int)
    r1 = np.minimum(r0 + 1, NR - 1)
    fr = r - r0
    a0 = np.floor(a).astype(int) % NA
    a1 = (a0 + 1) % NA
    fa = a - np.floor(a)
    return ((N[r0, a0] * (1 - fa) + N[r0, a1] * fa) * (1 - fr)
            + (N[r1, a0] * (1 - fa) + N[r1, a1] * fa) * fr)


def _palette(t):
    """t em [0,1]: 0 = frio/externo (vermelho-marrom), 1 = quente/interno (branco-amarelado)."""
    t = np.clip(t, 0, 1)
    r = 0.55 + 0.45 * np.sqrt(t)
    g = 0.10 + 0.62 * t ** 1.15 + 0.28 * t ** 4
    b = 0.02 + 0.30 * t ** 2.2 + 0.55 * t ** 6
    return np.stack([r, g, b], -1)


def _render_bh_array(th):
    """Buraco negro realista: disco de acrecao inclinado (o lado proximo passa na
    frente da sombra), luz dobrada em arcos, anel de fotons, brilho Doppler,
    gradiente de temperatura e textura turbulenta. Devolve (rgb, alpha)."""
    xs = np.linspace(-_XR, _XR, _IW)
    ys = np.linspace(_YR, -_YR, _IH)
    x, y = np.meshgrid(xs, ys)
    b = np.hypot(x, y) + 1e-6
    phi = np.arctan2(y, x)
    sT = max(0.07, math.sin(th))
    RIN, ROUT = 1.55, 4.35
    c = np.zeros((_IH, _IW, 3))

    def disk_I(r, ang, xu):
        rn = np.clip((r - RIN) / (ROUT - RIN), 0, 1)
        T = (RIN / np.maximum(r, 1e-3)) ** 0.8
        tex = _sample_noise(rn, ang + 1.7 * np.log(np.maximum(r, 1e-3)))
        turb = 0.55 + 0.9 * tex ** 1.3
        g = np.clip(1.0 / (1.0 + 0.52 * xu), 0.35, 2.2)   # lado que se aproxima: mais brilho
        base = (T ** 2.2) * 1.55 * turb * g ** 2.0
        edge = _smooth(RIN * 0.90, RIN * 1.28, r) * _smooth(ROUT, ROUT * 0.62, r)
        col = _palette(np.clip(T ** 1.1 * 0.95 + 0.18 * (g - 1.0), 0, 1))
        return base * edge, col

    # imagem direta do disco (plano inclinado)
    Z = y / sT
    rd = np.hypot(x, Z) + 1e-6
    angd = np.arctan2(Z, x)
    Id, cold = disk_I(rd, angd, x / rd)
    inside_d = (rd > RIN * 0.90) & (rd < ROUT)
    vis = inside_d & ((Z < 0) | (b > 1.0))   # lado proximo passa na frente do buraco
    Id = np.where(vis, Id, 0.0)

    # luz dobrada: o disco de tras aparece em arcos acima e abaixo da sombra
    bb = b - 1.0
    req = RIN * (1.0 + bb * 2.6)
    xu = np.clip(x / np.maximum(b, 1e-6), -1, 1)
    Ia, cola = disk_I(req, phi, xu * 0.8)
    wprof = np.exp(-(bb / (0.16 + 0.30 * (1 - sT))) ** 2) * _smooth(0.0, 0.03, bb)
    wang = (np.abs(y) / b) ** 1.25
    open_ = 0.35 + 0.65 * (1 - sT ** 1.4)
    Ia = np.where(b > 1.0, Ia * wprof * wang * open_ * 1.5, 0.0)

    # anel de fotons fino e halo
    e = b - 1.0
    ring = np.exp(-((b - 1.012) / 0.016) ** 2) * 2.6 + np.exp(-((b - 1.045) / 0.05) ** 2) * 0.55
    ring *= (0.55 + 0.55 * np.clip(1 / (1 + 0.45 * xu), 0.4, 2.0)) * (0.45 + 0.55 * (np.abs(y) / b) ** 0.5)
    halo = np.exp(-np.clip(e, 0, None) / 0.28) * 0.20 + np.exp(-np.clip(e, 0, None) / 1.1) * 0.035
    halo *= (b > 0.99)
    one = np.ones_like(b)
    c += ring[..., None] * np.stack([one, 0.80 * one, 0.55 * one], -1) * 0.9
    c += halo[..., None] * np.stack([one, 0.55 * one, 0.22 * one], -1)
    c += Ia[..., None] * cola
    c += Id[..., None] * cold

    inside = b < 1.0
    c = np.where((inside & ~vis)[..., None], 0.0, c)      # horizonte de eventos: preto

    bloom = 0.40 * _blur(c, 5.0) + 0.28 * _blur(c, 20.0) + 0.14 * _blur(c, 64.0)
    c = c + bloom
    c = 1 - np.exp(-c * np.array([1.10, 1.10, 1.18]))
    c = np.where((inside & ~vis)[..., None], c * 0.18, c)
    a = np.clip(c.max(-1), 0, 1)
    a = np.where(inside, 1.0, a)
    return np.clip(c, 0, 1), a


def _render_bh(th):
    """Buraco negro para inclinacao th (rad). Devolve QImage premultiplicada."""
    rgb, a = _render_bh_array(th)
    buf = np.empty((_IH, _IW, 4), np.uint8)
    buf[..., 0] = (rgb[..., 2] * 255).astype(np.uint8)   # B (premultiplicado ja)
    buf[..., 1] = (rgb[..., 1] * 255).astype(np.uint8)
    buf[..., 2] = (rgb[..., 0] * 255).astype(np.uint8)
    buf[..., 3] = (a * 255).astype(np.uint8)
    img = QImage(buf.data, _IW, _IH, _IW * 4, QImage.Format.Format_ARGB32_Premultiplied)
    return img.copy()


_AB = None


def _polar_noise_pair():
    """Dois campos de ruido padronizados; misturar cos/sin entre eles faz a turbulencia
    evoluir no lugar (sem girar), com loop exato."""
    global _AB
    if _AB is None:
        out = []
        NR, NA = 192, 768
        fy = np.fft.fftfreq(NR)[:, None]
        fx = np.fft.fftfreq(NA)[None, :]
        for seed in (21, 22):
            rng = np.random.default_rng(seed)
            acc = np.zeros((NR, NA))
            for (sr, sa, w) in ((9, 130, 0.40), (4, 52, 0.35), (1.8, 20, 0.25)):
                g = np.exp(-2 * math.pi ** 2 * ((fy * sr) ** 2 + (fx * sa) ** 2))
                n = np.real(np.fft.ifft2(np.fft.fft2(rng.standard_normal((NR, NA))) * g))
                n /= (n.std() + 1e-9)
                acc += w * n
            out.append((acc - acc.mean()) / acc.std())
        _AB = tuple(out)
    return _AB


_NANIM = 6           # quadros do ciclo de cintilacao, por inclinacao
_BH_CYCLE = 9.0      # segundos por ciclo
_BH_TILTS = (0.05, 0.12, 0.20, 0.30, 0.42, 0.56, 0.72, 0.85)   # inclinacoes do buraco negro
_BH_TH = 0.30


class _BHAnim:
    """Buraco negro totalmente parado (inclinacao, tamanho e disco fixos). A vida vem da
    turbulencia do plasma, que oscila no lugar, sem girar. Loop exato em _NANIM quadros."""

    def __init__(self, th):
        xs = np.linspace(-_XR, _XR, _IW)
        ys = np.linspace(_YR, -_YR, _IH)
        x, y = np.meshgrid(xs, ys)
        b = np.hypot(x, y) + 1e-6
        phi = np.arctan2(y, x)
        sT = max(0.07, math.sin(th))
        RIN, ROUT = 1.55, 4.35
        N = _polar_noise()
        self.N = N
        self.NR, self.NA = N.shape
        self.A, self.B = _polar_noise_pair()
        rows = np.arange(self.NR) / (self.NR - 1)
        self.m = np.where(rows < 0.12, 3, np.where(rows < 0.30, 2, 1))   # voltas por ciclo

        def idx(rn, ang):
            r = np.clip(rn, 0, 1) * (self.NR - 1)
            a = ((ang / (2 * math.pi)) % 1.0) * self.NA
            r0 = np.floor(r).astype(np.int32)
            a0 = np.floor(a).astype(np.int32) % self.NA
            return (r0, np.minimum(r0 + 1, self.NR - 1), (r - r0).astype(np.float32),
                    a0, (a0 + 1) % self.NA, (a - np.floor(a)).astype(np.float32))

        def base(r, xu):
            T = (RIN / np.maximum(r, 1e-3)) ** 0.8
            g = np.clip(1.0 / (1.0 + 0.52 * xu), 0.35, 2.2)
            edge = _smooth(RIN * 0.90, RIN * 1.28, r) * _smooth(ROUT, ROUT * 0.62, r)
            return (T ** 2.2) * 1.55 * g ** 2.0 * edge, _palette(np.clip(T ** 1.1 * 0.95 + 0.18 * (g - 1.0), 0, 1))

        Z = y / sT
        rd = np.hypot(x, Z) + 1e-6
        angd = np.arctan2(Z, x)
        I0, self.cold = base(rd, x / rd)
        vis = (rd > RIN * 0.90) & (rd < ROUT) & ((Z < 0) | (b > 1.0))
        self.Id0 = np.where(vis, I0, 0.0)
        self.idx_d = idx((rd - RIN) / (ROUT - RIN), angd + 1.7 * np.log(np.maximum(rd, 1e-3)))

        bb = b - 1.0
        req = RIN * (1.0 + bb * 2.6)
        xu = np.clip(x / np.maximum(b, 1e-6), -1, 1)
        Ia0, self.cola = base(req, xu * 0.8)
        wprof = np.exp(-(bb / (0.16 + 0.30 * (1 - sT))) ** 2) * _smooth(0.0, 0.03, bb)
        wang = (np.abs(y) / b) ** 1.25
        open_ = 0.35 + 0.65 * (1 - sT ** 1.4)
        self.Ia0 = np.where(b > 1.0, Ia0 * wprof * wang * open_ * 1.5, 0.0)
        self.idx_a = idx((req - RIN) / (ROUT - RIN), phi + 1.7 * np.log(np.maximum(req, 1e-3)))

        e = b - 1.0
        ring = np.exp(-((b - 1.012) / 0.016) ** 2) * 2.6 + np.exp(-((b - 1.045) / 0.05) ** 2) * 0.55
        ring *= (0.55 + 0.55 * np.clip(1 / (1 + 0.45 * xu), 0.4, 2.0)) * (0.45 + 0.55 * (np.abs(y) / b) ** 0.5)
        halo = np.exp(-np.clip(e, 0, None) / 0.28) * 0.20 + np.exp(-np.clip(e, 0, None) / 1.1) * 0.035
        halo *= (b > 0.99)
        one = np.ones_like(b)
        self.inside = b < 1.0
        self.hole = self.inside & ~vis
        self.cs = (ring[..., None] * np.stack([one, 0.80 * one, 0.55 * one], -1) * 0.9
                   + halo[..., None] * np.stack([one, 0.55 * one, 0.22 * one], -1))
        tm = float(np.mean(N))
        turb = 0.12 + 1.9 * tm ** 1.8
        c0 = self.cs + (self.Id0 * turb)[..., None] * self.cold + (self.Ia0 * turb)[..., None] * self.cola
        c0 = np.where(self.hole[..., None], 0.0, c0)
        self.bloom = 0.40 * _blur(c0, 5.0) + 0.28 * _blur(c0, 20.0) + 0.14 * _blur(c0, 64.0)

    @staticmethod
    def _samp(Nk, ix):
        r0, r1, fr, a0, a1, fa = ix
        return ((Nk[r0, a0] * (1 - fa) + Nk[r0, a1] * fa) * (1 - fr)
                + (Nk[r1, a0] * (1 - fa) + Nk[r1, a1] * fa) * fr)

    def frame_array(self, k):
        NA, NR = self.NA, self.NR
        th_ = 2 * math.pi * k / _NANIM
        Nk = np.clip((self.A * math.cos(th_) + self.B * math.sin(th_)) * 0.28 + 0.45, 0, 1)
        Nk = (Nk + np.roll(Nk, 1, 0)) / 2.0
        td = 0.12 + 1.9 * self._samp(Nk, self.idx_d) ** 1.8
        ta = 0.12 + 1.9 * self._samp(Nk, self.idx_a) ** 1.8
        c = self.cs + (self.Id0 * td)[..., None] * self.cold + (self.Ia0 * ta)[..., None] * self.cola
        c = np.where(self.hole[..., None], 0.0, c) + self.bloom
        c = 1 - np.exp(-c * np.array([1.10, 1.10, 1.18]))
        c = np.where(self.hole[..., None], c * 0.18, c)
        a = np.clip(c.max(-1), 0, 1)
        a = np.where(self.inside, 1.0, a)
        return np.clip(c, 0, 1), a

    def frame(self, k):
        rgb, a = self.frame_array(k)
        buf = np.empty((_IH, _IW, 4), np.uint8)
        buf[..., 0] = (rgb[..., 2] * 255).astype(np.uint8)
        buf[..., 1] = (rgb[..., 1] * 255).astype(np.uint8)
        buf[..., 2] = (rgb[..., 0] * 255).astype(np.uint8)
        buf[..., 3] = (a * 255).astype(np.uint8)
        return QImage(buf.data, _IW, _IH, _IW * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()


_BHS = 0.75   # escala de resolucao do buraco negro ao vivo


class _BHGeo:
    """Geometria pre-calculada do buraco negro para uma inclinacao. A textura do disco gira
    com o MUNDO: o giro da camera (yaw) e o tempo deslocam a textura, como um objeto 3D."""

    def __init__(self, th, S=_BHS):
        W = int(_IW * S)
        H = int(_IH * S)
        self.W, self.H = W, H
        xs = np.linspace(-_XR, _XR, W, dtype=np.float32)
        ys = np.linspace(_YR, -_YR, H, dtype=np.float32)
        x, y = np.meshgrid(xs, ys)
        b = np.hypot(x, y) + 1e-6
        phi = np.arctan2(y, x)
        sT = max(0.07, math.sin(th))
        RIN, ROUT = 1.55, 4.35
        N = _polar_noise()
        self.NR, self.NA = N.shape
        self.A, self.B = [a.astype(np.float32) for a in _polar_noise_pair()]
        r_rows = RIN + np.arange(self.NR) / (self.NR - 1) * (ROUT - RIN)
        self.om = (0.55 * (RIN / r_rows) ** 1.5).astype(np.float32)   # rotacao diferencial (rad/s)

        def idx(rn, ang):
            r = np.clip(rn, 0, 1) * (self.NR - 1)
            a = ((ang / (2 * math.pi)) % 1.0) * self.NA
            r0 = np.floor(r).astype(np.int32)
            a0 = np.floor(a).astype(np.int32) % self.NA
            return (r0, np.minimum(r0 + 1, self.NR - 1), (r - r0).astype(np.float32),
                    a0, (a0 + 1) % self.NA, (a - np.floor(a)).astype(np.float32))

        def base(r, xu):
            T = (RIN / np.maximum(r, 1e-3)) ** 0.8
            g = np.clip(1.0 / (1.0 + 0.52 * xu), 0.35, 2.2)
            edge = _smooth(RIN * 0.90, RIN * 1.28, r) * _smooth(ROUT, ROUT * 0.62, r)
            return (((T ** 2.2) * 1.55 * g ** 2.0 * edge).astype(np.float32),
                    _palette(np.clip(T ** 1.1 * 0.95 + 0.18 * (g - 1.0), 0, 1)).astype(np.float32))

        Z = y / sT
        rd = np.hypot(x, Z) + 1e-6
        angd = np.arctan2(Z, x)
        I0, self.cold = base(rd, x / rd)
        vis = (rd > RIN * 0.90) & (rd < ROUT) & ((Z < 0) | (b > 1.0))
        self.Id0 = np.where(vis, I0, 0.0).astype(np.float32)
        self.idx_d = idx((rd - RIN) / (ROUT - RIN), angd + 1.7 * np.log(np.maximum(rd, 1e-3)))

        bb = b - 1.0
        req = RIN * (1.0 + bb * 2.6)
        xu = np.clip(x / np.maximum(b, 1e-6), -1, 1)
        Ia0, self.cola = base(req, xu * 0.8)
        wprof = np.exp(-(bb / (0.16 + 0.30 * (1 - sT))) ** 2) * _smooth(0.0, 0.03, bb)
        wang = (np.abs(y) / b) ** 1.25
        open_ = 0.35 + 0.65 * (1 - sT ** 1.4)
        self.Ia0 = np.where(b > 1.0, Ia0 * wprof * wang * open_ * 1.5, 0.0).astype(np.float32)
        self.idx_a = idx((req - RIN) / (ROUT - RIN), phi + 1.7 * np.log(np.maximum(req, 1e-3)))

        e = b - 1.0
        ring = np.exp(-((b - 1.012) / 0.016) ** 2) * 2.6 + np.exp(-((b - 1.045) / 0.05) ** 2) * 0.55
        ring *= (0.55 + 0.55 * np.clip(1 / (1 + 0.45 * xu), 0.4, 2.0)) * (0.45 + 0.55 * (np.abs(y) / b) ** 0.5)
        halo = np.exp(-np.clip(e, 0, None) / 0.28) * 0.20 + np.exp(-np.clip(e, 0, None) / 1.1) * 0.035
        halo *= (b > 0.99)
        one = np.ones_like(b)
        self.inside = b < 1.0
        self.hole = self.inside & ~vis
        self.cs = (ring[..., None] * np.stack([one, 0.80 * one, 0.55 * one], -1) * 0.9
                   + halo[..., None] * np.stack([one, 0.55 * one, 0.22 * one], -1)).astype(np.float32)
        turb = 0.12 + 1.9 * float(np.mean(N)) ** 1.8
        c0 = self.cs + (self.Id0 * turb)[..., None] * self.cold + (self.Ia0 * turb)[..., None] * self.cola
        c0 = np.where(self.hole[..., None], 0.0, c0).astype(np.float32)
        self.bloom = (0.40 * _blur(c0, 5.0 * S) + 0.28 * _blur(c0, 20.0 * S)
                      + 0.14 * _blur(c0, 64.0 * S)).astype(np.float32)

    @staticmethod
    def _samp(Nk, ix):
        r0, r1, fr, a0, a1, fa = ix
        return ((Nk[r0, a0] * (1 - fa) + Nk[r0, a1] * fa) * (1 - fr)
                + (Nk[r1, a0] * (1 - fa) + Nk[r1, a1] * fa) * fr)

    def render(self, yaw, t):
        NR, NA = self.NR, self.NA
        th_ = 0.32 * t
        base = self.A * math.cos(th_) + self.B * math.sin(th_)       # cintilar lento
        sh = ((self.om * t - yaw) / (2 * math.pi)) * NA              # giro do mundo = tempo - camera
        s0 = np.floor(sh).astype(np.int64)
        f = (sh - s0).astype(np.float32)
        ar = np.arange(NA)[None, :]
        rows = np.arange(NR)[:, None]
        c0 = (ar - s0[:, None]) % NA
        c1 = (c0 - 1) % NA
        Nk = base[rows, c0] * (1 - f)[:, None] + base[rows, c1] * f[:, None]
        Nk = np.clip(Nk * 0.28 + 0.45, 0, 1)
        Nk = (Nk + np.roll(Nk, 1, 0)) / 2.0
        td = 0.12 + 1.9 * self._samp(Nk, self.idx_d) ** 1.8
        ta = 0.12 + 1.9 * self._samp(Nk, self.idx_a) ** 1.8
        c = self.cs + (self.Id0 * td)[..., None] * self.cold + (self.Ia0 * ta)[..., None] * self.cola
        c = np.where(self.hole[..., None], 0.0, c) + self.bloom
        c = 1 - np.exp(-c * np.array([1.10, 1.10, 1.18], np.float32))
        c = np.where(self.hole[..., None], c * 0.18, c)
        a = np.clip(c.max(-1), 0, 1)
        a = np.where(self.inside, 1.0, a)
        return np.clip(c, 0, 1), a


def _bh_to_qimage(rgb, a):
    H, W = a.shape
    buf = np.empty((H, W, 4), np.uint8)
    buf[..., 0] = (rgb[..., 2] * 255).astype(np.uint8)
    buf[..., 1] = (rgb[..., 1] * 255).astype(np.uint8)
    buf[..., 2] = (rgb[..., 0] * 255).astype(np.uint8)
    buf[..., 3] = (a * 255).astype(np.uint8)
    return QImage(buf.data, W, H, W * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()


def _bh_live_worker(o):
    """Thread: renderiza o buraco negro para a camera atual (inclinacao, giro) ~10 quadros/s."""
    geos, order = {}, []

    def geo(i):
        if i not in geos:
            geos[i] = _BHGeo(_BH_TILTS[i])
            order.append(i)
            while len(order) > 4:
                geos.pop(order.pop(0), None)
        return geos[i]
    last = None
    warned = False
    while not getattr(o, "_gx_bh_stop", False):
        st = getattr(o, "_gx_bh_state", None)
        if st is None or st is last:
            time.sleep(0.03)
            continue
        last = st
        t0 = time.time()
        try:
            th, yaw, tt = st
            T = _BH_TILTS
            th = max(T[0], min(T[-1], th))
            ti = 0
            while ti < len(T) - 2 and th > T[ti + 1]:
                ti += 1
            wt = (th - T[ti]) / (T[ti + 1] - T[ti])
            c1, a1 = geo(ti).render(yaw, tt)
            if wt > 0.02:
                c2, a2 = geo(ti + 1).render(yaw, tt)
                c1, a1 = c1 * (1 - wt) + c2 * wt, a1 * (1 - wt) + a2 * wt
            o._gx_bh_img = _bh_to_qimage(c1, a1)
        except Exception as e:
            if not warned:
                warned = True
                print("[galaxia] buraco negro ao vivo:", e)
            time.sleep(1.0)
        time.sleep(max(0.02, 0.09 - (time.time() - t0)))


import json
import os
import random
import re
import threading
import time
import unicodedata
from datetime import datetime

from PyQt6.QtCore import QLineF
from PyQt6.QtGui import QFont, QFontMetrics
from PyQt6.QtWidgets import QLineEdit

_RC = 420.0          # raio da galaxia (unidades do mundo, como no HTML)
_RH = 46.0           # raio do buraco negro
_D = 1400.0          # perspectiva
_NAMES = {"identity": "Identidade", "preferences": "Preferências", "projects": "Projetos",
          "wishes": "Desejos", "notes": "Notas", "sessions": "Sessões", "career": "Carreira",
          "education": "Educação", "dossie": "Dossiê", "conversas": "Conversas", "estudos": "Estudos", "interests": "Interesses", "relationships": "Relações"}
_TINTS = [(96, 112, 210), (160, 96, 200), (70, 150, 175), (200, 125, 90), (110, 170, 120),
          (190, 160, 90), (130, 130, 200), (170, 90, 120), (90, 170, 170), (150, 150, 150), (120, 100, 190)]
_MEM_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "memory", "long_term.json")


_STOPN = set("sobre voce jarvis qual quais fale falar diga quero queria pode poderia mais muito como para minha meus minhas "
             "tenho esta esse essa isso aqui onde quando porque tambem entao ainda seja foram sera".split())
_PREFS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "galaxy_prefs.json")


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s).lower())
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def _toks(s):
    out = set()
    for w in re.findall(r"[a-z0-9]{4,}", _norm(s)):
        if w in _STOPN:
            continue
        if w.endswith("s") and len(w) > 4:
            w = w[:-1]
        out.add(w)
    return out


def _ts(v):
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except Exception:
        try:
            return time.mktime(time.strptime(str(v)[:10], "%Y-%m-%d"))
        except Exception:
            return None


def _make_sounds():
    """Gera (uma vez) os sons do universo em /tmp: whoosh, tom final e zumbido grave."""
    import tempfile
    import wave
    dd = os.path.join(tempfile.gettempdir(), "jarvis_galaxia_snd")
    os.makedirs(dd, exist_ok=True)
    sr = 22050

    def save(name, y):
        y = np.clip(y, -1, 1)
        pcm = (y * 32767 * 0.9).astype("<i2")
        w = wave.open(os.path.join(dd, name), "wb")
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
        w.close()

    rng = np.random.default_rng(1)
    n = int(sr * 1.8)
    tt = np.arange(n) / sr
    noise = rng.normal(0, 1, n)
    out = np.zeros(n)
    a = 0.0
    for i in range(n):
        al = 0.985 - 0.2 * min(1.0, tt[i] / 1.2)
        a = a * al + noise[i] * (1 - al)
        out[i] = a
    env = np.sin(np.pi * tt / 1.8) ** 2
    wh = out / max(1e-6, np.max(np.abs(out))) * env * 0.7
    wh += 0.25 * np.sin(2 * np.pi * (60 * tt + 20 * tt ** 2 / 1.8)) * env
    save("wake.wav", wh)
    n = int(sr * 0.9)
    tt = np.arange(n) / sr
    y = np.sin(2 * np.pi * 523.25 * tt) * np.exp(-tt * 5)
    t2 = np.clip(tt - 0.12, 0, None)
    y += np.sin(2 * np.pi * 783.99 * t2) * np.exp(-t2 * 5) * (tt >= 0.12)
    save("done.wav", y * 0.45)
    n = int(sr * 8)
    tt = np.arange(n) / sr
    y = 0.5 * np.sin(2 * np.pi * 55 * tt) + 0.3 * np.sin(2 * np.pi * 82.5 * tt) + 0.2 * np.sin(2 * np.pi * 110 * tt)
    y *= 0.75 + 0.25 * np.sin(2 * np.pi * 0.25 * tt)
    save("hum.wav", y * 0.6)
    return dd


class _SearchEdit(QLineEdit):
    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            try:
                self.owner._gx_search_close()
            except Exception:
                pass
            return
        super().keyPressEvent(e)


_WX = {"t": 0.0, "txt": "", "busy": False}
_WXC = {0: "céu limpo", 1: "quase limpo", 2: "parcialmente nublado", 3: "nublado", 45: "neblina", 48: "neblina",
        51: "garoa fraca", 53: "garoa", 55: "garoa forte", 56: "garoa gelada", 57: "garoa gelada",
        61: "chuva fraca", 63: "chuva", 65: "chuva forte", 66: "chuva gelada", 67: "chuva gelada",
        71: "neve fraca", 73: "neve", 75: "neve forte", 77: "neve granulada", 80: "pancadas fracas",
        81: "pancadas de chuva", 82: "pancadas fortes", 85: "neve em pancadas", 86: "neve em pancadas",
        95: "tempestade", 96: "tempestade com granizo", 99: "tempestade com granizo"}


def _wx_kick():
    """Busca o clima em segundo plano usando coordenadas configuradas pelo usuario."""
    now = time.time()
    if _WX["busy"] or now - _WX["t"] < 1200:
        return
    _WX["busy"] = True

    def run():
        try:
            import ssl
            import urllib.request
            pf = {}
            try:
                pf = json.load(open(_PREFS, encoding="utf-8"))
            except Exception:
                pass
            if pf.get("lat") is None or pf.get("lon") is None:
                _WX["t"] = time.time() - 1140  # tenta novamente em cerca de 1 minuto
                return
            lat, lon = float(pf["lat"]), float(pf["lon"])
            try:
                import certifi
                ctx = ssl.create_default_context(cafile=certifi.where())
            except Exception:
                ctx = ssl.create_default_context()
            u = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s"
                 "&current=temperature_2m,weather_code&timezone=auto" % (lat, lon))
            c = json.load(urllib.request.urlopen(u, timeout=8, context=ctx))["current"]
            _WX["txt"] = "%d°C · %s" % (round(float(c["temperature_2m"])), _WXC.get(int(c["weather_code"]), "")).rstrip(" ·")
            _WX["t"] = time.time()
        except Exception:
            _WX["t"] = time.time() - 1140     # tenta de novo em ~1 min
        finally:
            _WX["busy"] = False

    threading.Thread(target=run, daemon=True).start()


_SB = {"t": 0.0, "v": None}


def _study_brief():
    """Revisoes vencidas e dias para a prova (cache de 60 s; falha em silencio)."""
    now = time.time()
    if now - _SB["t"] < 60:
        return _SB["v"]
    _SB["t"] = now
    try:
        from core import concurso_bank
        _SB["v"] = concurso_bank.brief()
    except Exception:
        _SB["v"] = None
    return _SB["v"]


def _rev_word(n):
    return "1 REVISÃO" if n == 1 else "%d REVISÕES" % n


def _load_memories():
    """Memorias reais do Jarvis: {grupo: [(titulo, texto), ...]}."""
    out = {}
    try:
        d = json.load(open(_MEM_PATH, encoding="utf-8"))
    except Exception:
        d = {}
    for cat, sub in d.items():
        items = []
        if isinstance(sub, dict):
            for k, v in sub.items():
                txt = v.get("value") if isinstance(v, dict) else v
                items.append((str(k).replace("_", " ").capitalize(), str(txt if txt is not None else ""),
                              _ts(v.get("updated_at") if isinstance(v, dict) else None)))
        elif isinstance(sub, list):
            for e in sub:
                if isinstance(e, dict):
                    items.append((str(e.get("date") or e.get("id") or "sessão"),
                                  str(e.get("summary") or e.get("text") or ""), _ts(e.get("date") or e.get("id"))))
        if items:
            out[cat] = items
    # dossie do perfil: cada secao (## / ###) vira uma memoria
    try:
        dos = open(os.path.join(os.path.dirname(_MEM_PATH), "user_profile_dossier.md"), encoding="utf-8").read()
        cur, buf, secs = None, [], []
        for ln in dos.splitlines():
            if ln.startswith("##"):
                if cur:
                    secs.append((cur, "\n".join(buf).strip()))
                cur, buf = ln.lstrip("# ").strip(), []
            elif cur:
                buf.append(ln)
        if cur:
            secs.append((cur, "\n".join(buf).strip()))
        dmt = os.path.getmtime(os.path.join(os.path.dirname(_MEM_PATH), "user_profile_dossier.md"))
        secs = [(x[0], x[1], dmt) for x in secs if x[1]]
        if secs:
            out["dossie"] = secs
    except Exception:
        pass
    # historico de conversas (ultimas 300 falas)
    try:
        rows = []
        for ln in open(os.path.join(os.path.dirname(_MEM_PATH), "conversations", "history.jsonl"), encoding="utf-8"):
            try:
                e = json.loads(ln)
            except Exception:
                continue
            txt = str(e.get("text") or "").strip()
            if txt:
                who = "Você" if str(e.get("speaker", "")).lower() in ("user", "usuario", "usuário") else "Jarvis"
                rows.append((who + " · " + str(e.get("timestamp", ""))[:16].replace("T", " "), txt, _ts(e.get("timestamp"))))
        if rows:
            out["conversas"] = rows[-300:]
    except Exception:
        pass
    # estudo: topicos do motor de estudo (se houver)
    try:
        import sqlite3
        con = sqlite3.connect("file:" + os.path.join(os.path.dirname(_MEM_PATH), "study_engine.sqlite3") + "?mode=ro", uri=True)
        rows = []
        for sub_, name, att, cor, mas, due in con.execute(
                "select s.name, t.name, t.attempts, t.correct, t.mastery, r.due_at from topics t "
                "join subjects s on s.id=t.subject_id left join reviews r on r.topic_id=t.id limit 400"):
            m_ = float(mas or 0.0)
            txt_ = "Tentativas: %s · Acertos: %s · Domínio: %.0f%%" % (att, cor, m_)
            if due:
                txt_ += " · Próxima revisão: %s" % str(due)[:10]
            rows.append(("%s · %s" % (sub_, name), txt_, None, max(0.0, min(1.0, m_ / 100.0)) if att else None))
        con.close()
        if rows:
            out["estudos"] = rows
    except Exception:
        pass
    return out


class GalaxyMixin:
    def _gx_init(self):
        rng = np.random.default_rng(5)

        def gs(*shape):
            return (rng.random(shape) + rng.random(shape) + rng.random(shape) + rng.random(shape) - 2) * 1.73

        n = 3400
        v = np.stack([gs(n), gs(n), gs(n)], 1)
        v /= np.maximum(np.linalg.norm(v, axis=1), 1e-6)[:, None]
        r = _RC * (0.27 + 0.73 * rng.random(n) ** 0.75)
        self._gx_dust = v * r[:, None] * np.array([1, 1, 0.38])
        self._gx_da = 0.1 + 0.55 * rng.random(n) ** 2.1
        self._gx_dtw = rng.random(n) * 6.3
        self._gx_dr = np.hypot(self._gx_dust[:, 0], self._gx_dust[:, 1])
        self._gx_ph = 0.0

        # orbitas: 3 aneis fracos + 6 cometas
        self._gx_orbs = []
        for i in range(9):
            nn_ = gs(3)
            nn_ /= np.linalg.norm(nn_)
            u = np.array([nn_[1], -nn_[0], 0.0])
            u /= max(np.linalg.norm(u), 1e-6)
            w = np.cross(nn_, u)
            self._gx_orbs.append(dict(
                u=u, v=w, R=_RC * (1.12 + rng.random() * 0.95),
                w=(-1 if rng.random() < 0.5 else 1) * (0.04 + rng.random() * 0.1),
                th=rng.random() * 6.283, tail=0.5 + rng.random() * 0.9, ring=i < 3))

        self._gx_rng = rng
        r3 = np.random.default_rng(31)
        self._gx_fog = [(0.0, 0.0, _RC * 1.3, (60, 50, 110), 20), (-_RC * 0.7, _RC * 0.4, _RC * 0.8, (40, 70, 110), 14),
                        (_RC * 0.8, -_RC * 0.5, _RC * 0.9, (80, 50, 100), 14), (_RC * 0.2, _RC * 0.9, _RC * 0.7, (40, 60, 90), 12)]
        self._gx_par = []
        for fac, nn2, sz, al in ((0.12, 260, 1.0, 70), (0.3, 160, 1.2, 95), (0.6, 90, 1.6, 120)):
            self._gx_par.append((r3.random((nn2, 2)), sz, fac, al))
        self._gx_shoot = None
        self._gx_next_shoot = 6.0
        self._gx_flash = {}
        self._gx_born = {}
        self._gx_pl = []
        self._gx_end = 0.0
        self._gx_lv = 0.0
        self._gx_hits = []
        self._gx_fired = set()
        self._gx_q = 1.0
        self._gx_focus = []
        self._gx_focus_until = 0.0
        self._gx_fz = 1.0
        self._gx_fpx = 0.0
        self._gx_fpy = 0.0
        self._gx_hum_on = False
        self._gx_gs = gs
        self._gx_mem_mtime = 0.0
        self._gx_mem_chk = -99.0
        self._gx_build_memories()
        self._gx_frames = [None] * _N_FRAMES
        self._gx_bh_state = None
        self._gx_bh_img = None
        threading.Thread(target=_bh_live_worker, args=(self,), daemon=True).start()
        self._gx_pulse = 0.0
        self._gx_last_state = "idle"
        self._gx_ready = True

    def _gx_build_memories(self):
        rng = np.random.default_rng(77)

        def gs(*shape):
            return (rng.random(shape) + rng.random(shape) + rng.random(shape) + rng.random(shape) - 2) * 1.73

        data = _load_memories()
        groups = [(k, v) for k, v in data.items()]
        self._gx_groups = []
        self._gx_gsp = []
        pts, gi, titles, texts, ages = [], [], [], [], []
        mast = []
        ng = max(1, len(groups))
        for i, (k, items) in enumerate(groups):
            a = -math.pi / 2 + i / ng * 6.283 + 0.35
            ar = _RC * (0.5 + 0.1 * rng.random())
            c = np.array([math.cos(a) * ar, math.sin(a) * ar, 0.0])
            sp = _RC * (0.15 + 0.13 * min(1.0, len(items) / 160.0))
            sp = max(sp, _RC * 0.17)
            self._gx_groups.append((c, _NAMES.get(k, k.capitalize()), len(items)))
            self._gx_gsp.append(sp)
            for t_ in items:
                pts.append([c[0] + float(gs(1)[0]) * sp, c[1] + float(gs(1)[0]) * sp, float(gs(1)[0]) * _RC * 0.09])
                gi.append(i)
                titles.append(t_[0])
                texts.append(t_[1])
                ages.append(t_[2] if len(t_) > 2 else None)
                mast.append(t_[3] if len(t_) > 3 else None)
        self._gx_titles, self._gx_texts, self._gx_sel = titles, texts, None
        self._gx_keys = [(self._gx_groups[g][1], titles[i]) for i, g in enumerate(gi)]
        self._gx_norm = [_norm(titles[i] + " " + texts[i]) for i in range(len(titles))]
        self._gx_tok = [_toks(titles[i] + " " + texts[i]) for i in range(len(titles))]
        known = [x for x in ages if x]
        if known:
            lo, hi = min(known), max(known)
            self._gx_age = [(((x - lo) / (hi - lo + 1.0)) ** 0.6 if x else 0.35) for x in ages]
        else:
            self._gx_age = [0.5] * len(ages)
        for i_, m_ in enumerate(mast):          # estudo: brilho = dominio do topico
            if m_ is not None and i_ < len(self._gx_age):
                self._gx_age[i_] = 0.2 + 0.8 * float(m_)
        self._gx_mp = np.array(pts, dtype=float).reshape(-1, 3)
        self._gx_mi = np.array(gi, dtype=int)
        self._gx_mtw = rng.random(len(pts)) * 6.3
        self._gx_ms = 0.7 + rng.random(len(pts)) * 1.3
        # constelacoes: vizinhos proximos dentro do grupo
        links = set()
        for j in range(len(pts)):
            same = np.where(self._gx_mi == self._gx_mi[j])[0]
            same = same[same != j]
            if len(same) == 0:
                continue
            d = ((self._gx_mp[same] - self._gx_mp[j]) ** 2).sum(1)
            order = same[np.argsort(d)]
            for o in order[:2]:
                links.add((min(j, int(o)), max(j, int(o))))
            if rng.random() < 0.25:
                o = int(same[int(rng.random() * len(same))])
                links.add((min(j, o), max(j, o)))
        nx = 0
        tk = self._gx_tok
        for j in range(len(tk)):
            if len(tk[j]) < 2:
                continue
            best, bs = None, 0.0
            for o in range(len(tk)):
                if o == j or self._gx_mi[o] == self._gx_mi[j] or len(tk[o]) < 2:
                    continue
                sh = len(tk[j] & tk[o])
                if sh < 2:
                    continue
                sc_ = sh / math.sqrt(len(tk[j]) * len(tk[o]))
                if sc_ > bs:
                    best, bs = o, sc_
            if best is not None and bs >= 0.14:
                links.add((min(j, best), max(j, best)))
                nx += 1
        self._gx_xl = nx
        self._gx_links = np.array(sorted(links), dtype=int).reshape(-1, 2)
        adj = {}
        for a_, b_ in self._gx_links:
            adj.setdefault(int(a_), []).append(int(b_))
            adj.setdefault(int(b_), []).append(int(a_))
        self._gx_adj = adj

    def _gx_frame(self, i):
        f = self._gx_frames[i]
        if f is None:
            th = 0.05 + (i / (_N_FRAMES - 1)) * 0.65
            f = self._gx_frames[i] = _render_bh(th)
        return f

    def _gx_cam(self, t, amp):
        # Câmera fixa: sem rotação automática e sem inclinar ao ouvir/falar.
        # Só o mouse (arrastar/zoom) move a câmera.
        self._gx_yaw = getattr(self, "_gx_yaw", 0.5)
        pit = max(-1.3, min(1.3, 0.24 + getattr(self, '_gx_pb', 0.0)))
        return (math.cos(self._gx_yaw), math.sin(self._gx_yaw), math.cos(pit), math.sin(pit))

    def _gx_proj(self, P, cam, ox, oy, zm):
        cy_, sy_, cp, sp = cam
        x1 = P[:, 0] * cy_ + P[:, 2] * sy_
        z1 = -P[:, 0] * sy_ + P[:, 2] * cy_
        y1 = P[:, 1] * cp - z1 * sp
        z2 = P[:, 1] * sp + z1 * cp
        k = zm * _D / (_D + z2)
        return ox + x1 * k, oy + y1 * k, z2, k

    def _gx_points(self, p, sx, sy, al, widths=((0.0, 0.25, 1.1), (0.25, 0.5, 1.5), (0.5, 0.75, 1.9), (0.75, 1.01, 2.4))):
        for lo, hi, w in widths:
            m = (al >= lo) & (al < hi)
            if not m.any():
                continue
            pen = QPen(QColor(222, 230, 255, int(255 * min(1.0, (lo + hi) / 2 + 0.08))), w)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawPoints(QPolygonF([QPointF(float(a), float(b)) for a, b in zip(sx[m], sy[m])]))

    def _orb_galaxy(self, p, cx, cy, R):
        if not getattr(self, "_gx_ready", False):
            self._gx_init()
        t, amp, think = self.t, self.amp, self.think_v
        dev = p.device()
        W, H = dev.width(), dev.height()
        cx += getattr(self, '_gx_px', 0.0)
        cy += getattr(self, '_gx_py', 0.0)
        if abs(cy - getattr(self, '_gx_py', 0.0) - H * 0.41) < 3:
            cy += (84 + H - 100) / 2.0 - H * 0.41
        bx = cx   # o buraco negro acompanha a camera (arrastar e zoom)
        by = cy
        if t - self._gx_mem_chk > 30.0:
            self._gx_mem_chk = t
            try:
                mt = os.path.getmtime(_MEM_PATH)
                if mt != self._gx_mem_mtime:
                    first = self._gx_mem_mtime == 0.0
                    self._gx_mem_mtime = mt
                    old = set(self._gx_keys)
                    self._gx_build_memories()
                    self._gx_flash = {}
                    if not first:
                        for i, kk in enumerate(self._gx_keys):
                            if kk not in old:
                                self._gx_flash[i] = t
                                self._gx_born[i] = t
                                for o in getattr(self, "_gx_adj", {}).get(i, []):
                                    self._gx_flash[o] = t + 0.7 + random.random() * 0.6
            except Exception:
                pass
        self._gx_dt = max(0.001, min(0.05, t - getattr(self, "_gx_t0", t)))
        self._gx_t0 = t
        self._gx_avg = getattr(self, "_gx_avg", 0.016) * 0.92 + self._gx_dt * 0.08
        if t - getattr(self, "_gx_qt", 0.0) > 1.0:
            self._gx_qt = t
            if self._gx_avg > 0.034:
                self._gx_q = max(0.3, self._gx_q - 0.15)
            elif self._gx_avg < 0.022:
                self._gx_q = min(1.0, self._gx_q + 0.05)
        st = getattr(self, "state", "idle")
        if st != self._gx_last_state:
            if st in ("speaking", "listening"):
                self._gx_pulse = 1.0
            self._gx_last_state = st
        self._gx_pulse *= 0.96
        if not hasattr(self, "_gx_wake_t0"):
            self._gx_wake_t0 = t
            self._gx_snd("wake")
        if st == "idle":
            self._gx_idle_s = getattr(self, "_gx_idle_s", 0.0) + self._gx_dt
        else:
            if getattr(self, "_gx_idle_s", 0.0) > 8.0:
                self._gx_wake_t0 = t          # acordou depois de um tempo parado
                self._gx_snd("wake")
            self._gx_idle_s = 0.0
        wk = max(0.0, min(1.0, (t - self._gx_wake_t0) / 2.8))
        ease = 1.0 - (1.0 - wk) ** 3
        prev = getattr(self, "_gx_prev", "idle")
        if st != prev:
            if prev == "speaking":
                self._gx_end = 1.0
                self._gx_snd("done")
            if st == "thinking":
                self._gx_on_think(t)
            self._gx_prev = st
        self._gx_end = max(0.0, getattr(self, "_gx_end", 0.0) - self._gx_dt / 2.2)
        if st in ("thinking", "speaking") and t > getattr(self, "_gx_next_flash", 0.0):
            self._gx_refresh_flash(t, st)
            self._gx_next_flash = t + (0.9 if st == "thinking" else 1.7) + random.random() * 0.8
        self._gx_lv += ((1.0 if st == "listening" else 0.0) - self._gx_lv) * min(1.0, self._gx_dt * 2.5)
        self._gx_snd_tick()
        if t - getattr(self, "_gx_alert_chk", -99.0) > 10.0:
            self._gx_alert_chk = t
            self._gx_check_alerts(t)
        lg = getattr(self, "log", None)
        if lg:
            try:
                sig = (len(lg), str(lg[-1][1])[:40])
                if sig != getattr(self, "_gx_logsig", None):
                    if getattr(self, "_gx_logsig", None) is not None and str(lg[-1][1]).upper().startswith(("ERR", "ALERT")):
                        self._gx_alert_t0 = t
                        self._gx_alert_label = "ALERTA"
                    self._gx_logsig = sig
            except Exception:
                pass

        ref = max(1.0, min(W * 0.14, H * 0.19))
        zm = 0.46 * min(H, W * 0.85) / _RC * (R / ref) * getattr(self, '_gx_zm', 1.0) * (0.88 + 0.12 * ease)
        cam = self._gx_cam(t, amp)
        fa = bool(self._gx_focus) and t < self._gx_focus_until and len(self._gx_mp) > 0
        tx = ty = 0.0
        tz = 1.0
        if fa:
            idxs = [i for i in self._gx_focus if i < len(self._gx_mp)]
            if idxs:
                cen = self._gx_mp[idxs].mean(0)[None, :]
                vx, vy, _vz, _vk = self._gx_proj(cen, cam, 0.0, 0.0, zm * 1.55)
                pass  # câmera fixa: o foco só acende as memórias, não dá zoom
        kf = min(1.0, self._gx_dt * 2.2)
        self._gx_fz += (tz - self._gx_fz) * kf
        self._gx_fpx += (tx - self._gx_fpx) * kf
        self._gx_fpy += (ty - self._gx_fpy) * kf
        if not fa and abs(self._gx_fz - 1.0) < 0.01 and self._gx_focus:
            self._gx_focus = []
        zm *= self._gx_fz
        cx += self._gx_fpx
        cy += self._gx_fpy
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setPen(_NO)

        self._gx_backdrop(p, cam, cx, cy, zm, t, amp, W, H)

        self._gx_backdrop(p, cam, cx, cy, zm, t, amp, W, H)

        # poeira de estrelas
        nq = max(300, int(len(self._gx_dust) * self._gx_q))
        dust, da, dtw, dr = self._gx_dust[:nq], self._gx_da[:nq], self._gx_dtw[:nq], self._gx_dr[:nq]
        sx, sy, z, k = self._gx_proj(dust, cam, cx, cy, zm)
        base_al = da * 1.9 * (0.78 - z / 1700.0) * (0.8 + 0.2 * np.sin(t * 2 + dtw))
        self._gx_ph += self._gx_dt * (0.10 + 0.75 * amp + 0.45 * think)
        dirn = -1.0 if st == "listening" else 1.0
        boost = 0.0
        for kk in range(2):
            ph = (self._gx_ph * dirn + kk * 0.5) % 1.0
            boost = boost + np.exp(-((dr - ph * _RC * 1.15) / (_RC * 0.07)) ** 2) * (1 - ph)
        endb = 0.0
        if self._gx_end > 0.0:
            endb = np.exp(-((dr - (1 - self._gx_end) * _RC * 1.3) / (_RC * 0.06)) ** 2) * self._gx_end * 0.9
        al = np.clip(base_al * (1 + 0.5 * amp + (0.6 + 4.0 * amp + 2.0 * self._gx_pulse) * boost) + endb, 0, 1)
        if wk < 1.0:
            reveal = ease * _RC * 1.3
            vis = np.clip((reveal - dr) / (_RC * 0.15), 0, 1)
            front = np.exp(-((dr - reveal) / (_RC * 0.05)) ** 2) * (1 - wk) * 1.2
            al = np.clip(al * vis + front, 0, 1)
        _far = z >= 0
        self._gx_points(p, sx[_far], sy[_far], al[_far])
        _near = (sx[~_far], sy[~_far], al[~_far])

        # memorias reais: INVISIVEIS. So aparecem quando clicadas.
        nm = len(self._gx_mp)
        if nm:
            mx, my, mz, mk = self._gx_proj(self._gx_mp, cam, cx, cy, zm)
            self._gx_hit = (mx, my)
            self._gx_flash_draw(p, mx, my, t)
            self._gx_hits_draw(p, mx, my, t)
            sel = self._gx_sel
            if sel is not None and sel < nm:
                if len(self._gx_links):
                    L = self._gx_links
                    nb = L[(L[:, 0] == sel) | (L[:, 1] == sel)]
                    p.setPen(QPen(QColor(255, 214, 160, 190), 1.1))
                    for i, j in nb:
                        p.drawLine(QPointF(float(mx[i]), float(my[i])), QPointF(float(mx[j]), float(my[j])))
                        o = j if i == sel else i
                        p.setPen(_NO)
                        p.setBrush(QColor(255, 236, 205, 230))
                        p.drawEllipse(QPointF(float(mx[o]), float(my[o])), 2.2, 2.2)
                        p.setPen(QPen(QColor(255, 214, 160, 190), 1.1))
                p.setBrush(QColor(255, 255, 255, 255))
                p.setPen(_NO)
                p.drawEllipse(QPointF(float(mx[sel]), float(my[sel])), 3.2, 3.2)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(255, 255, 255, 190), 1.2))
                p.drawEllipse(QPointF(float(mx[sel]), float(my[sel])), 7 + 6 * (float(self._gx_age[sel]) if sel < len(self._gx_age) else 0.5), 7 + 6 * (float(self._gx_age[sel]) if sel < len(self._gx_age) else 0.5))
        else:
            self._gx_hit = None

        # buraco negro pequeno no centro, como no HTML
        # buraco negro: acompanha a camera (inclina com o angulo, escala com o zoom e desloca com o arrastar),
        # sem oscilar sozinho nem pulsar com a voz. Vida propria: plasma cintilando e materia em orbita.
        U = _RH * zm * 1.02
        dst = QRectF(bx - _XR * U, by - _YR * U, 2 * _XR * U, 2 * _YR * U)
        ga = int(min(1.0, amp * 1.4) * 70 + self._gx_pulse * 40)
        if ga > 2:
            gg = QRadialGradient(QPointF(bx, by), U * 3.8)
            gg.setColorAt(0.0, QColor(255, 205, 150, ga))
            gg.setColorAt(1.0, QColor(255, 205, 150, 0))
            p.setPen(_NO)
            p.setBrush(gg)
            p.drawEllipse(QPointF(bx, by), U * 3.8, U * 3.8 * 0.6)
        p.setBrush(Qt.BrushStyle.NoBrush)
        try:
            _pit = math.atan2(cam[3], cam[2])
            _thc = max(0.05, min(0.85, 0.04 + 1.05 * abs(_pit)))
            self._gx_bh_draw(p, dst, _thc, self._gx_yaw, t, ease)
            self._gx_bh_particles(p, bx, by, U, _thc, self._gx_yaw, t, ease)
        except Exception as _e:
            if not getattr(self, "_gx_bh_err", False):
                self._gx_bh_err = True
                print("[galaxia] buraco negro:", _e)
        p.setOpacity(1.0)
        self._gx_points(p, *_near)   # estrelas mais perto que o buraco negro passam na frente dele

        # orbitas e cometas
        p.setOpacity(ease)
        for c in self._gx_orbs:
            c["th"] += c["w"] * self._gx_dt * (1 + 4 * amp + 2 * think)
            th0 = c["th"]
            n = 90 if c["ring"] else 18
            span = 6.283 if c["ring"] else c["tail"]
            ang = th0 - span + span * np.arange(n + 1) / n
            ca, sa = np.cos(ang) * c["R"], np.sin(ang) * c["R"]
            P = c["u"][None, :] * ca[:, None] + c["v"][None, :] * sa[:, None]
            ox, oy, oz, ok = self._gx_proj(P, cam, cx, cy, zm)
            if c["ring"]:
                p.setPen(QPen(QColor(215, 224, 240, 28), 1.0))
                p.drawPolyline(QPolygonF([QPointF(float(a), float(b)) for a, b in zip(ox, oy)]))
            else:
                for j in range(n):
                    f = ((j + 1) / n) ** 1.6
                    p.setPen(QPen(QColor(215, 224, 240, int(255 * 0.8 * f)), 1.2))
                    p.drawLine(QPointF(float(ox[j]), float(oy[j])), QPointF(float(ox[j + 1]), float(oy[j + 1])))
                p.setPen(_NO)
                p.setBrush(QColor(255, 255, 255, 230))
                p.drawEllipse(QPointF(float(ox[-1]), float(oy[-1])), 2.6, 2.6)

        self._gx_planets(p, cam, cx, cy, zm, t, amp)
        p.setOpacity(1.0)
        # reacao a voz: ondas saindo da sombra e espectro em volta
        col = self.col
        for kk in range(3):
            ph = (t * (0.5 + amp) + kk / 3.0) % 1.0
            rad = U * (1.15 + 1.5 * ph)
            alw = (1 - ph) * (0.02 + 0.16 * amp + 0.12 * self._gx_pulse)
            p.setPen(QPen(QColor(int(col[0]), int(col[1]), int(col[2]), int(255 * min(1.0, alw))), 1.1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(bx, by), rad, rad * 0.45)
        spec = getattr(self, "spec", None)
        if spec is not None and amp > 0.04:
            m = len(spec)
            p.setPen(QPen(QColor(210, 190, 255, 70), 1.0))
            for j in range(m):
                an = j / m * 2 * math.pi
                r0 = U * 2.7
                r1 = r0 + U * 0.6 * float(spec[j])
                p.drawLine(QPointF(bx + math.cos(an) * r0, by + math.sin(an) * r0 * 0.45),
                           QPointF(bx + math.cos(an) * r1, by + math.sin(an) * r1 * 0.45))
        self._gx_overlay(p, cx, cy, W, H, t, U)
        p.restore()



    # ------------------------------------------------ buraco negro: objeto do mundo (3D)
    def _gx_bh_draw(self, p, dst, th, yaw, t, ease):
        """Entrega camera atual ao renderizador em segundo plano e desenha o ultimo quadro pronto."""
        self._gx_bh_state = (th, yaw, t)
        img = getattr(self, "_gx_bh_img", None)
        if img is None:
            return
        p.setOpacity(ease)
        p.drawImage(dst, img)
        p.setOpacity(1.0)

    def _gx_bh_particles(self, p, bx, by, U, th, yaw, t, ease):
        """Materia em orbita no disco: gira com o mundo (camera) e com o tempo (rotacao diferencial)."""
        if ease < 0.4:
            return
        if not hasattr(self, "_gx_bhp"):
            rng = np.random.default_rng(5)
            n = 170
            self._gx_bhp = (1.62 * (2.55 ** rng.random(n)), rng.random(n) * 2 * math.pi,
                            rng.random(n), 0.55 + 0.9 * rng.random(n))
        r, ph0, rr, sz = self._gx_bhp
        sT = max(0.07, math.sin(th))
        om = 0.80 * (1.62 / r) ** 1.5
        ph = ph0 + om * t - yaw
        tail = 0.22 * (1.62 / r) ** 0.8
        X, Z = r * np.cos(ph), r * np.sin(ph)
        X2, Z2 = r * np.cos(ph - tail), r * np.sin(ph - tail)
        x1, y1 = bx + X * U, by - Z * sT * U
        x2, y2 = bx + X2 * U, by - Z2 * sT * U
        hidden = (Z > 0) & (np.hypot(X, Z * sT) < 1.04)
        g = np.clip(1.0 / (1.0 + 0.52 * X / r), 0.35, 2.2)
        T = (1.62 / r) ** 0.8
        flick = 0.75 + 0.25 * np.sin(t * 3.0 + rr * 40.0)
        al = np.clip((0.18 + 0.5 * g ** 1.6 * T ** 0.6) * flick, 0, 0.95) * ease
        wk = max(1.0, U / 80.0)
        for i in range(len(r)):
            if hidden[i]:
                continue
            tt = float(T[i])
            pen = QPen(QColor(255, int(170 + 85 * tt), int(90 + 150 * tt * tt), int(255 * al[i])), (0.9 + 0.9 * float(sz[i])) * wk)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawLine(QPointF(float(x2[i]), float(y2[i])), QPointF(float(x1[i]), float(y1[i])))
        p.setPen(_NO)

    # ------------------------------------------------ consulta, busca e foco
    def _gx_query(self):
        q = getattr(self, "_gx_last_query", "")
        if q and time.time() - getattr(self, "_gx_last_query_t", 0.0) < 25:
            return q
        try:
            path = os.path.join(os.path.dirname(_MEM_PATH), "conversations", "history.jsonl")
            with open(path, "rb") as f:
                f.seek(0, 2)
                sz = f.tell()
                f.seek(max(0, sz - 16384))
                lines = f.read().decode("utf-8", "ignore").splitlines()
            for ln in reversed(lines):
                try:
                    e = json.loads(ln)
                except Exception:
                    continue
                if str(e.get("speaker", "")).lower() == "user":
                    return str(e.get("text") or "")
        except Exception:
            pass
        return ""

    def _gx_match(self, q):
        tq = _toks(q)
        if not tq:
            return []
        sc = []
        for i, tk in enumerate(self._gx_tok):
            n_ = len(tq & tk)
            if n_:
                sc.append((n_, i))
        sc.sort(reverse=True)
        return [i for _s, i in sc[:7]]

    def _gx_set_focus(self, t, idx, hold=12.0):
        self._gx_focus = list(idx)
        self._gx_focus_until = t + hold
        for i in idx:
            self._gx_flash[i] = t + random.random() * 0.3

    def _gx_on_think(self, t):
        idx = []
        try:
            q = self._gx_query()
            idx = self._gx_match(q) if q else []
        except Exception:
            idx = []
        if idx:
            self._gx_set_focus(t, idx, 14.0)
        else:
            self._gx_cluster(t, 6)

    def _gx_refresh_flash(self, t, st):
        if self._gx_focus and t < self._gx_focus_until:
            if st == "speaking":
                self._gx_focus_until = max(self._gx_focus_until, t + 2.5)
            for i in self._gx_focus:
                self._gx_flash[i] = t + random.random() * 0.3
        else:
            self._gx_cluster(t, 4 if st == "thinking" else 3)

    def _gx_hits_draw(self, p, mx, my, t):
        hits = self._gx_hits
        if not hits:
            return
        n = len(mx)
        pul = 0.75 + 0.25 * math.sin(t * 4)
        p.setPen(_NO)
        for i in hits[:60]:
            if i >= n:
                continue
            pt = QPointF(float(mx[i]), float(my[i]))
            p.setBrush(QColor(255, 226, 180, int(70 * pul)))
            p.drawEllipse(pt, 9, 9)
            p.setBrush(QColor(255, 244, 225, 240))
            p.drawEllipse(pt, 2.6, 2.6)

    def _gx_search_open(self):
        ed = getattr(self, "_gx_search", None)
        if ed is None:
            ed = _SearchEdit(self)
            ed.owner = self
            ed.setPlaceholderText("Buscar nas memórias…  (Enter aproxima · Esc fecha)")
            ed.setStyleSheet("QLineEdit{background:rgba(10,10,13,235);border:1px solid rgba(255,255,255,45);"
                             "border-radius:16px;color:#e9ebf2;padding:6px 16px;font-size:13px;}")
            ed.textChanged.connect(self._gx_search_changed)
            ed.returnPressed.connect(self._gx_search_go)
            self._gx_search = ed
        ed.setGeometry(int(self.width() / 2 - 190), 96, 380, 32)
        ed.show()
        ed.raise_()
        ed.setFocus()
        ed.selectAll()

    def _gx_search_close(self):
        ed = getattr(self, "_gx_search", None)
        if ed is not None:
            ed.hide()
        self._gx_hits = []
        self._gx_focus_until = 0.0
        self.setFocus()

    def _gx_search_changed(self, text):
        toks = re.findall(r"[a-z0-9]+", _norm(text))
        if not toks:
            self._gx_hits = []
            return
        self._gx_hits = [i for i, nm in enumerate(self._gx_norm) if all(w in nm for w in toks)][:60]

    def _gx_search_go(self):
        if self._gx_hits:
            self._gx_set_focus(self.t, self._gx_hits[:12], 15.0)

    # ------------------------------------------------------------ sons
    def _gx_mode(self):
        if not hasattr(self, "_gx_snd_mode"):
            try:
                self._gx_snd_mode = int(json.load(open(_PREFS)).get("snd", 1))
            except Exception:
                self._gx_snd_mode = 1
        return self._gx_snd_mode

    def _gx_snd_init(self):
        if getattr(self, "_gx_snd_ok", None) is not None:
            return self._gx_snd_ok
        self._gx_snd_ok = False
        try:
            from PyQt6.QtCore import QUrl
            from PyQt6.QtMultimedia import QSoundEffect
            dd = _make_sounds()
            self._gx_fx = {}
            for name, vol, loop in (("wake", 0.30, 1), ("done", 0.22, 1), ("hum", 0.06, -2)):
                e = QSoundEffect(self)
                e.setSource(QUrl.fromLocalFile(os.path.join(dd, name + ".wav")))
                e.setVolume(vol)
                e.setLoopCount(loop)
                self._gx_fx[name] = e
            self._gx_snd_ok = True
        except Exception as ex:
            print("galaxy sound error:", ex)
        return self._gx_snd_ok

    def _gx_snd(self, name):
        try:
            if self._gx_mode() < 1 or not self._gx_snd_init():
                return
            e = self._gx_fx.get(name)
            if e is not None:
                e.stop()
                e.play()
        except Exception:
            pass

    def _gx_snd_tick(self):
        try:
            want = self._gx_mode() >= 2
            if want and not self._gx_hum_on:
                if self._gx_snd_init():
                    self._gx_fx["hum"].play()
                    self._gx_hum_on = True
            elif not want and self._gx_hum_on:
                self._gx_fx["hum"].stop()
                self._gx_hum_on = False
        except Exception:
            pass

    def gx_toggle_sound(self):
        self._gx_snd_mode = (self._gx_mode() + 1) % 3
        try:
            json.dump({"snd": self._gx_snd_mode}, open(_PREFS, "w"))
        except Exception:
            pass
        return ("Som do universo: desligado", "Som do universo: efeitos", "Som do universo: efeitos + zumbido")[self._gx_snd_mode]

    # --------------------------------------------------- alertas reais, ceu, rotulos
    def _gx_alert(self, t, label):
        self._gx_alert_t0 = t
        self._gx_alert_label = label
        self._gx_snd("done")

    def _gx_check_alerts(self, t):
        try:
            sb = _study_brief()
            if sb and sb.get("due") and time.time() - getattr(self, "_gx_rev_t", 0.0) > 10800:
                self._gx_rev_t = time.time()
                n_ = int(sb["due"])
                self._gx_alert(t, _rev_word(n_) + (" VENCIDA" if n_ == 1 else " VENCIDAS"))
        except Exception:
            pass
        try:
            routs = list(getattr(self, "routines", []) or [])
        except Exception:
            return
        lt = time.localtime()
        for r in routs:
            try:
                if not r.get("on") or lt.tm_wday not in r.get("days", []):
                    continue
                delta = (int(r["h"]) * 60 + int(r["m"])) - (lt.tm_hour * 60 + lt.tm_min)
                name = str(r.get("name") or r.get("t") or r.get("title") or "Rotina")
                for lim, tag in ((0, "AGORA"), (5, "EM 5 MIN")):
                    key = (name, lt.tm_yday, r["h"], r["m"], lim)
                    if delta == lim and key not in self._gx_fired:
                        self._gx_fired.add(key)
                        self._gx_alert(t, name.upper() + " · " + tag)
            except Exception:
                continue

    def _gx_sky(self):
        lt = time.localtime()
        hf = lt.tm_hour + lt.tm_min / 60.0
        if 5 <= hf < 11:
            return (-5, 10, 35, 1.0)
        if 11 <= hf < 17:
            return (0, 0, 0, 0.9)
        if 17 <= hf < 21:
            return (30, 8, -20, 1.0)
        return (-15, -12, -5, 0.55)

    def _gx_label(self, kind, it, i):
        try:
            nm = None
            if isinstance(it, dict):
                for key in ("t", "title", "name", "n"):
                    if it.get(key):
                        nm = str(it.get(key))
                        break
            if kind == "routines":
                hm = " · %02d:%02d" % (int(it["h"]), int(it["m"])) if isinstance(it, dict) and "h" in it and "m" in it else ""
                return (nm or "Rotina %d" % (i + 1)) + hm
            return nm or "Tarefa %d" % (i + 1)
        except Exception:
            return kind

    # ------------------------------------------------------ vida do universo
    def _gx_cluster(self, t, k):
        n = len(self._gx_mp)
        if n == 0:
            return
        seed = random.randrange(n)
        got, frontier = [seed], [seed]
        adj = getattr(self, "_gx_adj", {})
        while frontier and len(got) < k:
            cur = frontier.pop(0)
            nb = list(adj.get(cur, []))
            random.shuffle(nb)
            for o in nb:
                if o not in got:
                    got.append(o)
                    frontier.append(o)
                    if len(got) >= k:
                        break
        for i in got:
            self._gx_flash[i] = t + random.random() * 0.4

    def _gx_flash_draw(self, p, mx, my, t):
        fl = self._gx_flash
        if not fl:
            return
        act, dead = {}, []
        for i, t0 in fl.items():
            if t < t0:
                continue
            a = 1.0 - (t - t0) / 3.5
            if a <= 0:
                dead.append(i)
            else:
                act[i] = a
        for i in dead:
            fl.pop(i, None)
        if not act:
            return
        n = len(mx)
        if len(self._gx_links):
            for i, j in self._gx_links:
                ai, aj = act.get(int(i), 0.0), act.get(int(j), 0.0)
                if ai or aj:
                    al = max(ai, aj) * (1.0 if (ai and aj) else 0.45)
                    p.setPen(QPen(QColor(255, 214, 160, int(170 * al)), 1.0))
                    p.drawLine(QPointF(float(mx[i]), float(my[i])), QPointF(float(mx[j]), float(my[j])))
        p.setPen(_NO)
        for i, a in act.items():
            if i >= n:
                continue
            ag = float(self._gx_age[i]) if i < len(self._gx_age) else 0.5
            pt = QPointF(float(mx[i]), float(my[i]))
            p.setBrush(QColor(255, 226, 180, int(60 * a * (0.5 + 0.5 * ag))))
            p.drawEllipse(pt, 5 + 6 * a * (0.7 + 0.6 * ag), 5 + 6 * a * (0.7 + 0.6 * ag))
            p.setBrush(QColor(255, 242, 220, int(255 * min(1.0, a * 1.4) * (0.55 + 0.45 * ag))))
            p.drawEllipse(pt, 2.4, 2.4)
            tb = self._gx_born.get(i)
            if tb is not None and t - tb < 2.5:
                pr = (t - tb) / 2.5
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(255, 236, 205, int(180 * (1 - pr))), 1.2))
                p.drawEllipse(pt, 4 + 60 * pr, 4 + 60 * pr)
                p.setPen(_NO)

    def _gx_backdrop(self, p, cam, cx, cy, zm, t, amp, W, H):
        p.setPen(_NO)
        # nevoa escura de fundo
        sk = self._gx_sky()
        for wx, wy, rr, col, al in self._gx_fog:
            col = (max(0, min(255, col[0] + sk[0])), max(0, min(255, col[1] + sk[1])), max(0, min(255, col[2] + sk[2])))
            al = int(al * sk[3])
            sx_, sy_, _z, k_ = self._gx_proj(np.array([[wx, wy, 0.0]]), cam, cx, cy, zm)
            rad = rr * zm * float(k_[0]) * (1 + 0.04 * amp)
            c0 = QPointF(float(sx_[0]), float(sy_[0]))
            g = QRadialGradient(c0, rad)
            g.setColorAt(0.0, QColor(col[0], col[1], col[2], al))
            g.setColorAt(1.0, QColor(col[0], col[1], col[2], 0))
            p.setBrush(g)
            p.drawEllipse(c0, rad, rad)
        # manchas muito suaves de cor por grupo; reagem ao mouse
        if self._gx_groups:
            gp = np.array([g[0] for g in self._gx_groups])
            gx_, gy_, gz_, gk_ = self._gx_proj(gp, cam, cx, cy, zm)
            mouse = getattr(self, "_gx_mouse", None)
            for i in range(len(self._gx_groups)):
                rad = self._gx_gsp[i] * 1.7 * zm * float(gk_[i])
                c0 = QPointF(float(gx_[i]), float(gy_[i]))
                boost = 1.0
                if mouse is not None:
                    dd = math.hypot(mouse[0] - c0.x(), mouse[1] - c0.y())
                    boost += 1.1 * max(0.0, 1.0 - dd / rad)
                col = _TINTS[i % len(_TINTS)]
                g = QRadialGradient(c0, rad)
                g.setColorAt(0.0, QColor(col[0], col[1], col[2], int(min(60, 15 * boost))))
                g.setColorAt(1.0, QColor(col[0], col[1], col[2], 0))
                p.setBrush(g)
                p.drawEllipse(c0, rad, rad)
        # camadas de poeira distante com paralaxe
        yaw = getattr(self, "_gx_yaw", 0.0)
        for pos, sz, fac, al in self._gx_par:
            pos = pos[:max(30, int(len(pos) * self._gx_q))]
            sx = (pos[:, 0] * W + yaw * fac * W * 0.2 + getattr(self, "_gx_px", 0.0) * fac) % W
            sy = (pos[:, 1] * H + getattr(self, "_gx_py", 0.0) * fac + getattr(self, "_gx_pb", 0.0) * fac * H * 0.2) % H
            pen = QPen(QColor(200, 208, 230, al), sz)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawPoints(QPolygonF([QPointF(float(a), float(b)) for a, b in zip(sx, sy)]))
        # estrela cadente rara
        ss = self._gx_shoot
        if ss is None:
            if t > self._gx_next_shoot:
                ang = math.radians(20 + random.random() * 25)
                self._gx_shoot = (t, random.random() * W * 0.8, random.random() * H * 0.4, math.cos(ang), math.sin(ang))
                self._gx_next_shoot = t + 8 + random.random() * 9
        else:
            t0, x0, y0, dx, dy = ss
            pr = (t - t0) / 0.8
            if pr >= 1.0:
                self._gx_shoot = None
            else:
                head = pr * W * 0.45
                tail = max(0.0, head - 90)
                for k in range(8):
                    f0 = tail + (head - tail) * k / 8
                    f1 = tail + (head - tail) * (k + 1) / 8
                    p.setPen(QPen(QColor(230, 235, 250, int(190 * (k + 1) / 8 * (1 - 0.5 * pr))), 1.4))
                    p.drawLine(QPointF(x0 + dx * f0, y0 + dy * f0), QPointF(x0 + dx * f1, y0 + dy * f1))

    def _gx_planets(self, p, cam, cx, cy, zm, t, amp):
        self._gx_pl = []
        try:
            tasks = list(getattr(self, "tasks", []) or [])[:14]
        except Exception:
            tasks = []
        try:
            routs = list(getattr(self, "routines", []) or [])[:10]
        except Exception:
            routs = []
        for kind, items, R0, w in (("tasks", tasks, 215.0, 0.09), ("routines", routs, 255.0, -0.06)):
            if not items:
                continue
            ang = np.arange(61) / 60.0 * 6.283
            P = np.stack([np.cos(ang) * R0, np.sin(ang) * R0, np.zeros(61)], 1)
            ox, oy, _z, _k = self._gx_proj(P, cam, cx, cy, zm)
            p.setPen(QPen(QColor(200, 208, 225, 22), 1.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolyline(QPolygonF([QPointF(float(a), float(b)) for a, b in zip(ox, oy)]))
            n = len(items)
            th = np.arange(n) / float(n) * 6.283 + t * w * (1 + 2 * amp)
            P = np.stack([np.cos(th) * R0, np.sin(th) * R0, np.zeros(n)], 1)
            px_, py_, pz_, pk_ = self._gx_proj(P, cam, cx, cy, zm)
            for i, it in enumerate(items):
                try:
                    lit = (int(it.get("st", 0)) >= 2) if kind == "tasks" else bool(it.get("on"))
                except Exception:
                    lit = False
                if kind == "tasks":
                    col = (255, 228, 176) if lit else (150, 155, 170)
                else:
                    col = (176, 200, 255) if lit else (150, 155, 170)
                pt = QPointF(float(px_[i]), float(py_[i]))
                p.setPen(_NO)
                if lit:
                    p.setBrush(QColor(col[0], col[1], col[2], 40))
                    p.drawEllipse(pt, 10, 10)
                p.setBrush(QColor(col[0], col[1], col[2], 235 if lit else 110))
                r = 3.4 if lit else 2.6
                p.drawEllipse(pt, r, r)
                self._gx_pl.append((float(px_[i]), float(py_[i]), kind, self._gx_label(kind, it, i)))

    def _gx_overlay(self, p, cx, cy, W, H, t, U):
        _wx_kick()
        dt0 = t - getattr(self, "_gx_wake_t0", t)
        if 0.6 < dt0 < 10.5:
            a = min(1.0, (dt0 - 0.6) / 0.8, (10.5 - dt0) / 1.5)
            if a > 0:
                lt = time.localtime()
                h = lt.tm_hour
                greet = "BOM DIA, SENHOR" if h < 12 else ("BOA TARDE, SENHOR" if h < 18 else "BOA NOITE, SENHOR")
                dias = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")
                meses = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
                         "setembro", "outubro", "novembro", "dezembro")
                sub = "%s, %d de %s  ·  %02d:%02d" % (dias[lt.tm_wday], lt.tm_mday, meses[lt.tm_mon - 1], lt.tm_hour, lt.tm_min)
                if _WX["txt"]:
                    sub += "  ·  " + _WX["txt"]
                f1 = QFont("Helvetica Neue", 15)
                f1.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 7.0)
                f2 = QFont("Helvetica Neue", 9)
                f2.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.0)
                y = cy - H * 0.30
                p.setFont(f1)
                p.setPen(QColor(235, 238, 248, int(170 * a)))
                p.drawText(QRectF(cx - 320, y, 640, 24), Qt.AlignmentFlag.AlignCenter, greet)
                p.setFont(f2)
                p.setPen(QColor(150, 156, 175, int(150 * a)))
                p.drawText(QRectF(cx - 320, y + 26, 640, 16), Qt.AlignmentFlag.AlignCenter, sub)
                sb = _study_brief()
                if sb:
                    bits = []
                    if sb.get("due"):
                        bits.append(_rev_word(int(sb["due"])) + " PARA HOJE")
                    if sb.get("exam") is not None and sb.get("days") is not None:
                        bits.append("%s · %s" % (str(sb["exam"]).upper()[:28], "HOJE" if sb["days"] == 0 else "%d DIAS" % sb["days"]))
                    if bits:
                        f3 = QFont("Helvetica Neue", 8)
                        f3.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.5)
                        p.setFont(f3)
                        p.setPen(QColor(215, 190, 140, int(150 * a)))
                        p.drawText(QRectF(cx - 320, y + 48, 640, 14), Qt.AlignmentFlag.AlignCenter, "  ·  ".join(bits))
        ta = getattr(self, "_gx_alert_t0", None)
        if ta is not None and t - ta < 4.0:
            ex, ey = W - 30, H * 0.5
            p.setBrush(Qt.BrushStyle.NoBrush)
            for k in range(3):
                ph = ((t - ta) / 2.0 + k / 3.0) % 1.0
                rad = 18 + 130 * ph
                al = (1 - ph) * 0.55 * min(1.0, (4.0 - (t - ta)) / 1.0)
                p.setPen(QPen(QColor(255, 190, 120, int(255 * max(0.0, al))), 1.4))
                p.drawEllipse(QPointF(ex, ey), rad, rad)
            p.setPen(_NO)
            p.setBrush(QColor(255, 210, 150, 230))
            p.drawEllipse(QPointF(ex, ey), 3.5, 3.5)
            lf = QFont("Helvetica Neue", 9)
            lf.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.0)
            p.setFont(lf)
            p.setPen(QColor(255, 214, 170, int(230 * min(1.0, (4.0 - (t - ta)) / 1.0))))
            p.drawText(QRectF(W - 420, ey - 40, 380, 16), Qt.AlignmentFlag.AlignRight, getattr(self, "_gx_alert_label", "ALERTA"))
        mouse = getattr(self, "_gx_mouse", None)
        if mouse is not None:
            for px_, py_, kind, lab in getattr(self, "_gx_pl", []):
                if (px_ - mouse[0]) ** 2 + (py_ - mouse[1]) ** 2 < 14.0 ** 2:
                    hf = QFont("Helvetica Neue", 9)
                    p.setFont(hf)
                    wlab = QFontMetrics(hf).horizontalAdvance(lab) + 22
                    r = QRectF(px_ + 12, py_ - 28, wlab, 20)
                    p.setPen(QPen(QColor(255, 255, 255, 40), 1))
                    p.setBrush(QColor(10, 10, 13, 235))
                    p.drawRoundedRect(r, 10, 10)
                    p.setPen(QColor(225, 228, 238, 235))
                    p.drawText(r, Qt.AlignmentFlag.AlignCenter, lab)
                    break
        ed = getattr(self, "_gx_search", None)
        if ed is not None and ed.isVisible():
            ed.setGeometry(int(W / 2 - 190), 96, 380, 32)

    # ------------------------------------------------------------ mouse
    def _gx_active(self):
        return getattr(self, "orb_style", "") == "galaxia" and getattr(self, "tab", "") == "home"

    def _gx_in_area(self, x, y):
        return 78 < y < self.height() - 110

    def _gx_press(self, e):
        pos = e.position()
        if self._gx_in_area(pos.x(), pos.y()):
            self._gx_drag = (pos.x(), pos.y())
            self._gx_moved = 0.0

    def _gx_move(self, e):
        self._gx_mouse = (e.position().x(), e.position().y())
        d = getattr(self, "_gx_drag", None)
        if d is None:
            return False
        x, y = e.position().x(), e.position().y()
        dx, dy = x - d[0], y - d[1]
        self._gx_moved += abs(dx) + abs(dy)
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self._gx_px = getattr(self, "_gx_px", 0.0) + dx
            self._gx_py = getattr(self, "_gx_py", 0.0) + dy
        else:
            self._gx_yaw = getattr(self, "_gx_yaw", 0.5) + dx * 0.005
            self._gx_pb = max(-1.3, min(1.3, getattr(self, "_gx_pb", 0.0) + dy * 0.004))
        self._gx_drag = (x, y)
        self.update()
        return True

    def _gx_release(self, e):
        d = getattr(self, "_gx_drag", None)
        self._gx_drag = None
        if d is None or self._gx_moved >= 5:
            return
        self._gx_click(e.position().x(), e.position().y())

    def _gx_click(self, x, y):
        for px_, py_, kind, _lab in getattr(self, "_gx_pl", []):
            if (px_ - x) ** 2 + (py_ - y) ** 2 < 13.0 ** 2:
                fn = getattr(self, "_goto", None)
                if fn:
                    fn(kind)
                return
        hit = getattr(self, "_gx_hit", None)
        best, bd = None, 18.0 ** 2
        if hit is not None:
            mx, my = hit
            dd = (mx - x) ** 2 + (my - y) ** 2
            if len(dd):
                i = int(np.argmin(dd))
                if dd[i] < bd:
                    best = i
        self._gx_sel = best
        if best is not None:
            grp = self._gx_groups[int(self._gx_mi[best])][1]
            txt = self._gx_titles[best] + "\n" + (self._gx_texts[best] or "")
            fn = getattr(self, "_text_panel", None)
            if fn:
                fn(grp, txt)
        elif getattr(self, "panel", None) is not None:
            try:
                self.close_panel()
            except Exception:
                pass
        self.update()

    def _gx_wheel(self, e):
        dy = e.angleDelta().y() or e.pixelDelta().y()
        if dy:
            self._gx_zm = max(0.35, min(4.0, getattr(self, "_gx_zm", 1.0) * math.exp(dy * 0.0012)))
            self.update()
        e.accept()

    def _gx_reset(self):
        self._gx_zm, self._gx_px, self._gx_py, self._gx_pb = 1.0, 0.0, 0.0, 0.0
        self._gx_sel = None
        self.update()


try:  # versao para o iPhone (servidor local somente leitura)
    import importlib.util as _iu
    _sp = _iu.spec_from_file_location("jarvis_phone_server", os.path.join(os.path.dirname(os.path.abspath(__file__)), "phone_server.py"))
    _pm = _iu.module_from_spec(_sp); _sp.loader.exec_module(_pm); _pm.start()
except Exception as _ex:
    print("phone_server:", _ex)
