"""Camada física do StarTreco (porte do protótipo v7).

Ideia: a IA diz onde e quanto a chuva ameaça; a física decide para onde a água consegue ir.
1. Barreira: para cada pixel, a menor altura (acima do rio de origem) que a água precisa atingir
   para chegar até ele, andando pixel a pixel pelo relevo (caminho de menor barreira). Diques,
   aterros e morros entram sozinhos: atrás de um dique de 5 m, o pixel só inunda com mais de 5 m.
2. Trecho: cada rede de rios/lagos conectada é um trecho; cada pixel herda o trecho de onde a água vem.
3. Volume: o nível de cada trecho é limitado pelo volume de chuva a montante (fração da chuva
   acumulada sobre a bacia, padrão 7% da chuva de 10 dias).
4. Lâmina mínima: só conta como inundado onde a água passa de 30 cm.
"""
import numpy as np
import numba
from scipy import ndimage as ndi

INF = np.float32(1e9)
HMAX = 20.0          # m, altura máxima considerada acima do rio
MIN_DEPTH = 0.30     # m, lâmina mínima
VOL_FRAC = 0.07      # fração da chuva a montante que pode virar volume de inundação


@numba.njit(cache=True)
def _barrier(rel, src, lab):
    H, W = rel.shape
    B = np.full((H, W), np.float32(1e9))
    R = np.zeros((H, W), np.int32)
    cap = H * W * 4 + 16
    hv = np.empty(cap, np.float32); hr = np.empty(cap, np.int32); hc = np.empty(cap, np.int32); n = 0
    for i in range(H):
        for j in range(W):
            if src[i, j]:
                B[i, j] = 0.0; R[i, j] = lab[i, j]
                k = n; n += 1; hv[k] = 0.0; hr[k] = i; hc[k] = j
                while k > 0:
                    p = (k - 1) // 2
                    if hv[p] <= hv[k]:
                        break
                    hv[p], hv[k] = hv[k], hv[p]; hr[p], hr[k] = hr[k], hr[p]; hc[p], hc[k] = hc[k], hc[p]; k = p
    di = np.array([-1, -1, -1, 0, 0, 1, 1, 1]); dj = np.array([-1, 0, 1, -1, 1, -1, 0, 1])
    while n > 0:
        v = hv[0]; i = hr[0]; j = hc[0]
        n -= 1; hv[0] = hv[n]; hr[0] = hr[n]; hc[0] = hc[n]
        k = 0
        while True:
            l = 2 * k + 1; r = l + 1; s = k
            if l < n and hv[l] < hv[s]:
                s = l
            if r < n and hv[r] < hv[s]:
                s = r
            if s == k:
                break
            hv[s], hv[k] = hv[k], hv[s]; hr[s], hr[k] = hr[k], hr[s]; hc[s], hc[k] = hc[k], hc[s]; k = s
        if v > B[i, j] or v > 1e8:
            continue
        for d in range(8):
            a = i + di[d]; c = j + dj[d]
            if a < 0 or a >= H or c < 0 or c >= W:
                continue
            x = rel[a, c]
            if x != x:  # NaN = fora do continente
                continue
            cand = max(v, x)
            if cand < B[a, c] and cand <= 50.0:
                B[a, c] = cand; R[a, c] = R[i, j]
                k = n; n += 1; hv[k] = cand; hr[k] = a; hc[k] = c
                while k > 0:
                    p = (k - 1) // 2
                    if hv[p] <= hv[k]:
                        break
                    hv[p], hv[k] = hv[k], hv[p]; hr[p], hr[k] = hr[k], hr[p]; hc[p], hc[k] = hc[k], hc[p]; k = p
    return B, R


def river_sources(log_acc, water=None, min_km2=500.0, min_lake_km2=5.0, px_km2=0.8):
    """Rios grandes (área a montante >= min_km2) e corpos d'água ligados a eles ou grandes."""
    riv = np.nan_to_num(log_acc, nan=-9) >= np.log10(min_km2)
    wat = np.zeros_like(riv) if water is None else np.nan_to_num(water) >= 0.5
    lab, n = ndi.label(riv | wat, structure=np.ones((3, 3)))
    if n == 0:
        return riv
    idx = np.arange(1, n + 1)
    big = ndi.sum(np.ones_like(lab), lab, idx) * px_km2 >= min_lake_km2
    hasriv = ndi.maximum(riv.astype(np.uint8), lab, idx) > 0
    keep = np.r_[False, big | hasriv]
    return keep[lab]


def segment_labels(src, seg_px=None):
    """Rótulo de trecho dos pixels de rio. Sem seg_px: um trecho por rede conectada (no Brasil, a rede
    inteira vira quase um trecho só). Com seg_px: a rede é cortada em blocos de seg_px × seg_px pixels."""
    lab, n = ndi.label(src, structure=np.ones((3, 3)))
    if not seg_px or n == 0:
        return lab
    H, W = src.shape
    nb = (W + seg_px - 1) // seg_px
    blk = (np.arange(H)[:, None] // seg_px) * nb + (np.arange(W)[None, :] // seg_px)
    key = np.where(lab > 0, lab.astype(np.int64) * (blk.max() + 1) + blk, 0)
    u, inv = np.unique(key.ravel(), return_inverse=True)
    out = inv.reshape(H, W).astype(np.int32)  # 0 continua 0 (key 0 é o menor)
    return out if u[0] == 0 else out + 1


def barrier_height(hand, src, seg_px=None):
    """B (m acima do rio de origem) e o rótulo do trecho de origem de cada pixel."""
    lab = segment_labels(src, seg_px)
    rel = np.where(np.isfinite(hand), hand, np.nan).astype(np.float32)
    B, R = _barrier(rel, src.astype(np.bool_), lab.astype(np.int32))
    B[~np.isfinite(hand)] = np.nan
    return B, R


def levees(dem, B, src, min_height=1.5, px_m=900.0):
    """Cristas de dique e áreas atrás delas (a barreira é bem maior que o chão local acima do vale)."""
    rel = dem - ndi.minimum_filter(np.nan_to_num(dem, nan=1e4), 5)
    crest = (rel > min_height) & (ndi.distance_transform_edt(~src) * px_m < 3000)
    behind = (np.nan_to_num(B, nan=0) - (dem - ndi.minimum_filter(np.nan_to_num(dem, nan=1e4), 31))) > min_height
    return crest, behind


class Reaches:
    """Volume armazenável por trecho em função do nível, e o nível que cabe num volume."""

    def __init__(self, B, R, area_km2, hmax=HMAX):
        ok = np.isfinite(B) & (B < hmax) & (R > 0)
        self.shape = B.shape
        idx = np.flatnonzero(ok)
        r = R.ravel()[idx]; b = B.ravel()[idx]; a = area_km2.ravel()[idx] * 1e6
        o = np.lexsort((b, r))
        self.idx, self.r, self.b, self.a = idx[o], r[o], b[o], a[o]
        self.ids, self.start = np.unique(self.r, return_index=True)
        self.end = np.r_[self.start[1:], len(self.r)]
        # volume até cada pixel (ordenado por barreira): V_k(h) = sum_{i<=k} a_i (h - b_i)
        self.ca = np.zeros(len(self.r)); self.cab = np.zeros(len(self.r))
        for s, e in zip(self.start, self.end):
            self.ca[s:e] = np.cumsum(self.a[s:e]); self.cab[s:e] = np.cumsum(self.a[s:e] * self.b[s:e])

    def level_for_volume(self, V):
        """V: dict {trecho: m³} -> dict {trecho: nível m}."""
        out = {}
        for rid, s, e in zip(self.ids, self.start, self.end):
            v = V.get(int(rid), 0.0)
            if v <= 0:
                out[int(rid)] = 0.0; continue
            b = self.b[s:e]; ca = self.ca[s:e]; cab = self.cab[s:e]
            vol_at = ca * b - cab  # volume quando o nível chega na barreira de cada pixel
            k = int(np.searchsorted(vol_at, v))  # pixels 0..k-1 ficam abaixo do nível
            if k >= len(b):
                k = len(b)
            h = (v + cab[k - 1]) / ca[k - 1] if k > 0 else 0.0
            out[int(rid)] = float(min(h, HMAX))
        return out

    def flood(self, levels):
        lv = np.zeros(len(self.r), np.float32)
        lut = {k: v for k, v in levels.items()}
        for rid, s, e in zip(self.ids, self.start, self.end):
            lv[s:e] = lut.get(int(rid), 0.0)
        depth = np.zeros(int(np.prod(self.shape)), np.float32)
        depth[self.idx] = np.maximum(lv - self.b, 0)
        return depth.reshape(self.shape)


def volume_by_reach(R, src, up_km2, rain10_mm, frac=VOL_FRAC):
    """Volume máximo (m³) de cada trecho: fração da chuva de 10 dias sobre a maior bacia que o alimenta."""
    lab = R * src
    ids = np.unique(lab[lab > 0])
    if len(ids) == 0:
        return {}
    up = ndi.maximum(np.nan_to_num(up_km2), lab, ids)
    rain = ndi.mean(np.nan_to_num(rain10_mm), lab, ids)
    return {int(i): float(frac * r / 1000.0 * u * 1e6) for i, u, r in zip(ids, up, rain)}


def apply(prob, B, reaches, levels, thresholds=(0.3, 0.5, 0.7), min_depth=MIN_DEPTH):
    """Combina a probabilidade da U-Net com a física.

    Retorna classe de ameaça por pixel: 0 nenhuma, 1 baixa, 2 média, 3 alta. Só recebe classe
    o pixel que a água alcança (profundidade >= lâmina mínima com o nível permitido pelo volume)."""
    depth = reaches.flood(levels)
    reach_ok = depth >= min_depth
    p = np.nan_to_num(prob)
    cls = np.zeros(p.shape, np.uint8)
    for k, t in enumerate(thresholds, start=1):
        cls[(p >= t) & reach_ok] = k
    return cls, depth


def depth_classes(depth, min_depth=MIN_DEPTH):
    """Versão só com física (sem U-Net): classe pela profundidade."""
    cls = np.zeros(depth.shape, np.uint8)
    cls[depth >= min_depth] = 1; cls[depth >= 1.0] = 2; cls[depth >= 2.0] = 3
    return cls
