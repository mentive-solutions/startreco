"""Pacotes de área a 30 m: ida e volta do formato, montagem de um quadro em qualquer lugar e quadros de cada município."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import pytest
from scipy import ndimage as ndi

import export_areas as E
from startreco import areas30 as A, physics30 as p3

L = A.LADO


def cena(n=5, seed=0, corregos=False):
    """Grade de n x n ladrilhos com relevo, rios, suscetibilidade e, se pedir, a camada dos córregos, tudo inventado."""
    rng = np.random.default_rng(seed); liso = lambda s: (lambda v: (v - v.min()) / (v.max() - v.min()))(ndi.gaussian_filter(rng.normal(size=(n * L, n * L)), s))
    chao = np.rint(liso(20) * 300 + rng.normal(size=(n * L, n * L)) * 2).astype(int); trecho = np.where(chao < 200, 1 + 7 * (np.arange(n * L) // 90)[:, None] + 100 * (np.arange(n * L) // 130), 0)
    susc = np.rint(liso(12) * 250).astype(int); susc[chao < 40] = A.AGUA; susc[:, -30:] = A.FORA; chao[:40, :60] = A.SEM_CHAO; trecho[:40, :60] = 0
    g = dict(barreira=np.where(trecho > 0, np.maximum(chao - 40, 0) * 10 + rng.integers(0, 9, chao.shape), 0), chao=chao, trecho=trecho, susc=susc)
    if corregos:
        c = np.where((liso(25) > 0.6) & (chao != A.SEM_CHAO), 2000 + np.arange(n * L)[:, None] // 70 + 30 * (np.arange(n * L) // 110), 0)
        g.update(corrego=c, barreira_corrego=np.where(c > 0, np.maximum(chao - 90, 0) * 10, 0))
    return g


def corta(g, n=5, faltam=()):
    s = lambda v, i, j: v[i * L:(i + 1) * L, j * L:(j + 1) * L]; dois = lambda i, j: tuple(s(g[k], i, j) for k in ("barreira_corrego", "corrego")) if "corrego" in g else None
    return {(i, j): A.empacota(*(s(g[k], i, j) for k in ("barreira", "trecho", "chao", "susc")), dois(i, j)) for i in range(n) for j in range(n) if (i, j) not in faltam}


def test_ladrilho_ida_e_volta():
    g = cena(1); g["chao"][5, 5], g["chao"][5, 6], g["chao"][200, 0] = -120, A.SEM_CHAO, 29950; b = A.empacota(g["barreira"], g["trecho"], g["chao"], g["susc"]); v = A.abre(b)
    assert all(np.array_equal(v[k], g[k]) for k in g) and len(b) < 0.6 * 6 * L * L
    assert b == A.empacota(g["barreira"], g["trecho"], g["chao"], g["susc"])  # o mesmo dado dá o mesmo arquivo


def test_ladrilho_com_corregos():
    g = cena(1, corregos=True); b = corta(g, 1)[0, 0]; v = A.abre(b); assert set(v) == set(g) and all(np.array_equal(v[k], g[k]) for k in g) and (g["corrego"] > 0).mean() > 0.1
    sem = A.abre(corta(cena(1), 1)[0, 0]); assert "corrego" not in sem  # região sem córregos: o formato de sempre


@pytest.mark.parametrize("r0,c0,ladrilhos,corregos", [(300, 411, 9, False), (276, 276, 9, True), (512, 700, 12, False), (500, 500, 16, True)])
def test_quadro_montado_e_igual_a_grade(r0, c0, ladrilhos, corregos):
    g = cena(corregos=corregos); lad = corta(g); usa = A.ladrilhos_do_quadro(r0, c0); q = A.monta({k: A.abre(lad[k]) for k in usa}, r0, c0); F = A.FOLGA
    s = (slice(r0 - F, r0 + A.AREA + F), slice(c0 - F, c0 + A.AREA + F)); assert all(np.array_equal(q[k], g[k][s]) for k in g)
    assert len(usa) == ladrilhos


def test_quadro_na_beira_da_bacia():
    g = cena(); lad = corta(g, faltam={(0, 1)}); q = A.monta({k: A.abre(lad[k]) for k in A.ladrilhos_do_quadro(-100, 0) if k in lad}, -100, 0); F = A.FOLGA
    assert (q["susc"][:100 + F] == A.FORA).all() and (q["trecho"][:100 + F] == 0).all() and (q["chao"][:, :F] == A.SEM_CHAO).all()  # fora da grade
    assert (q["susc"][100 + F:100 + F + L, F + L:F + 2 * L] == A.FORA).all() and np.array_equal(q["susc"][100 + F:, F:F + L], g["susc"][:q["susc"].shape[0] - 100 - F, :L])


def test_previsao_do_quadro_e_a_da_grade_inteira():
    """As faixas perto da beira dependem de água que está fora do quadro: a folga tem de bastar."""
    g = cena(); lad = corta(g); nivel = np.full(g["trecho"].max() + 1, 900, np.uint16); passo = (30.92, 26.65); r0, c0 = 300, 411
    f = A.preve(A.monta({k: A.abre(lad[k]) for k in A.ladrilhos_do_quadro(r0, c0)}, r0, c0), nivel, 60, passo)
    lam = np.where(g["trecho"] > 0, 900 - g["barreira"], 0); prev = (lam >= 30) & (g["susc"] >= 60) & (g["susc"] <= 250)
    t = p3.faixas(prev, g["susc"] == A.AGUA, np.where(g["chao"] == A.SEM_CHAO, np.nan, g["chao"] / 10), np.maximum(lam, 0) / 100, passo)[r0:r0 + A.AREA, c0:c0 + A.AREA]
    assert all((f == k).mean() > 0.01 for k in (1, 2, 3)) and (f != t).mean() < 1e-4  # só ilha seca que sai pela folga


def test_corrego_para_no_laranja_e_nao_mexe_no_rio():
    g = cena(corregos=True); lad = corta(g); r0, c0 = 300, 411; q = A.monta({k: A.abre(lad[k]) for k in A.ladrilhos_do_quadro(r0, c0)}, r0, c0); passo = (30.92, 26.65)
    rio, fio = np.zeros((2, g["corrego"].max() + 1), np.uint16); rio[:2000] = 700; fio[2000:] = 600; f = lambda n, x=q: A.preve(x, n, 60, passo); so = {k: v for k, v in q.items() if "corrego" not in k}
    a, b, ab = f(rio), f(fio), f(rio + fio); assert np.array_equal(a, f(rio, so)) and (a == p3.VERMELHO).any() and not f(fio, so).any()
    assert b.max() == p3.LARANJA and all((b == k).mean() > 0.01 for k in (1, 2))  # a água só do córrego nunca dá vermelho
    assert np.array_equal(ab, np.maximum(a, b)) and np.array_equal(ab == p3.VERMELHO, a == p3.VERMELHO)


def test_niveis_em_centimetros():
    assert A.niveis_cm(np.array([0, 0.304, 5.331, np.nan, -1, 9999])).tolist() == [0, 30, 533, 0, 0, 60000]


# ---------- quadros de cada município ----------
KM2 = np.full(4000, 0.00082)


def test_cidade_pequena_tem_um_quadro_que_cobre_tudo():
    m = np.zeros((4000, 4000), bool); m[1000:1400, 1500:1930] = True; q = E.quadros(m, KM2); (r, c), = q
    assert r <= 1000 and r + A.AREA >= 1400 and c <= 1500 and c + A.AREA >= 1930 and abs(r + 256 - 1200) <= 56 and abs(c + 256 - 1715) <= 41  # quase no centro


def test_cidade_grande_vira_blocos_sem_buraco_nem_repeticao():
    yy, xx = np.mgrid[:4000, :4000]; m = ((yy - 1800) / 700) ** 2 + ((xx - 2000) / 1100) ** 2 < 1; q = E.quadros(m, KM2); n = np.zeros(m.shape, int)
    for r, c in q:
        n[r:r + A.AREA, c:c + A.AREA] += 1
    assert n.max() == 1 and (n[m] == 0).sum() * KM2[0] < 4 * E.MIN_BLOCO_KM2 and q == sorted(q) and 10 < len(q) <= 15


def test_quadro_usa_poucos_ladrilhos_quando_da():
    for ini in range(0, 1000, 37):
        r = E.comeco(ini + 2000, ini + 2400, 1); assert r <= ini + 2000 and r + A.AREA >= ini + 2400
        if any((x - A.FOLGA) % L <= 3 * L - A.AREA - 2 * A.FOLGA for x in range(ini + 2400 - A.AREA, ini + 2001)):
            assert len(A.ladrilhos_do_quadro(r, r)) == 9
