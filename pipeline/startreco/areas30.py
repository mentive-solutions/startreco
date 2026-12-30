"""Pacotes de 30 m para o navegador: formato dos ladrilhos, montagem de um quadro e a previsão de um dia nele.

Um quadro (AREA x AREA pixels, uns 15 km) é montado com ladrilhos de LADO pixels, mais uma FOLGA em volta para as faixas de
alerta não pararem na beira. Assim o quadro pode ficar em qualquer lugar e nenhum pixel é gravado duas vezes.

O web/src/motor/fisica.js faz as mesmas contas. Para os dois darem o mesmo resultado, tudo aqui é inteiro, em centímetros.

Ladrilho (gzip): "ST30", versão (uint16), número de trechos (uint16), o trecho de cada índice local (int32) e quatro camadas de
LADO x LADO, linha a linha:
    barreira   cm acima do rio; diferença para o pixel da esquerda (na 1ª coluna, o de cima), em zigue-zague, 2 planos de bytes
    chão       dm; do mesmo jeito; SEM_CHAO onde nenhuma faixa chega
    trecho     índice local, 1 byte (0 = a água não chega)
    suscetib.  0 a 250; AGUA = rio ou lago permanente; FORA = fora da bacia
Na região com córregos (versão 2 do formato), mais duas: a barreira e o trecho da camada dos córregos, do mesmo jeito.
"""
import gzip
import numpy as np
from . import physics30

MAGIA, VERSAO, COM_CORREGOS = b"ST30", 1, 2
LADO, AREA = 256, 512
FOLGA = 20               # pixels: a faixa mais larga (500 m) tem 19
AGUA, FORA = 254, 255
SEM_CHAO = 32000         # dm: acima do ponto mais alto do Brasil, e a diferença para qualquer pixel cabe em 16 bits


# ---------- ladrilho ----------
def _codifica(a):
    a = a.astype(np.int32); d = a.copy()
    d[:, 1:] -= a[:, :-1]; d[1:, 0] -= a[:-1, 0]
    z = ((d << 1) ^ (d >> 31)).astype(np.uint32); assert z.max(initial=0) < 65536
    return (z & 255).astype(np.uint8).tobytes() + (z >> 8).astype(np.uint8).tobytes()


def _decodifica(b, n):
    p = np.frombuffer(b, np.uint8).reshape(2, n, n).astype(np.int32); z = p[0] | p[1] << 8
    d = (z >> 1) ^ -(z & 1)
    d[:, 0] = np.cumsum(d[:, 0])
    return np.cumsum(d, 1)


def empacota(barreira, trecho, chao_dm, susc, corregos=None):
    """Bytes de um ladrilho. barreira: cm; trecho: número global (0 = a água não chega); chao_dm: inteiro ou SEM_CHAO; corregos: (barreira,
    trecho) da camada deles, se a região tiver."""
    rt = [(barreira, trecho)] + ([corregos] if corregos else [])
    ids, loc = np.unique(np.concatenate([[0]] + [r.ravel() for _, r in rt]), return_inverse=True); loc = loc.ravel()[1:].reshape(-1, *trecho.shape)
    assert len(ids) <= 256 and trecho.shape == (LADO, LADO)
    cab = MAGIA + np.array([COM_CORREGOS if corregos else VERSAO, len(ids)], "<u2").tobytes() + ids.astype("<i4").tobytes()
    alt, num = [_codifica(np.where(r > 0, b, 0)) for b, r in rt], [x.astype(np.uint8).tobytes() for x in loc]
    corpo = b"".join([alt[0], _codifica(chao_dm), num[0], susc.astype(np.uint8).tobytes()] + ([alt[1], num[1]] if corregos else []))
    return gzip.compress(cab + corpo, 9, mtime=0)


def abre(dados):
    """O contrário de empacota: dict com barreira (cm), trecho (global), chao (dm) e susc; com córregos, também barreira_corrego e corrego."""
    b = gzip.decompress(dados); assert b[:4] == MAGIA
    v, n = np.frombuffer(b, "<u2", 2, 4); assert v in (VERSAO, COM_CORREGOS)
    ids = np.frombuffer(b, "<i4", n, 8); i = 8 + 4 * int(n); q = LADO * LADO
    num = lambda p: ids[np.frombuffer(b, np.uint8, q, p)].reshape(LADO, LADO)
    return dict(barreira=_decodifica(b[i:i + 2 * q], LADO), chao=_decodifica(b[i + 2 * q:i + 4 * q], LADO),
                trecho=num(i + 4 * q), susc=np.frombuffer(b, np.uint8, q, i + 5 * q).reshape(LADO, LADO),
                **(dict(barreira_corrego=_decodifica(b[i + 6 * q:i + 8 * q], LADO), corrego=num(i + 8 * q)) if v == COM_CORREGOS else {}))


# ---------- quadro ----------
def ladrilhos_do_quadro(r0, c0, lado=AREA):
    """Ladrilhos (linha, coluna) que cobrem o quadro que começa no pixel (r0, c0), com a folga."""
    a = lambda x: range((x - FOLGA) // LADO, (x + lado + FOLGA - 1) // LADO + 1)
    return [(i, j) for i in a(r0) for j in a(c0)]


def monta(ladrilhos, r0, c0, lado=AREA):
    """Junta os ladrilhos ({(linha, coluna): abre(...)}) num quadro com folga. Ladrilho que não existe é terra fora da bacia."""
    n = lado + 2 * FOLGA; vazio = dict(barreira=0, trecho=0, chao=SEM_CHAO, susc=FORA)
    if any("corrego" in l for l in ladrilhos.values()):
        vazio.update(barreira_corrego=0, corrego=0)
    q = {k: np.full((n, n), v, np.int32) for k, v in vazio.items()}
    for (i, j), l in ladrilhos.items():
        a, b = i * LADO - (r0 - FOLGA), j * LADO - (c0 - FOLGA)
        ra, rb, ca, cb = max(a, 0), min(a + LADO, n), max(b, 0), min(b + LADO, n)
        if ra < rb and ca < cb:
            for k in q:
                q[k][ra:rb, ca:cb] = l[k][ra - a:rb - a, ca - b:cb - b]
    return q


def passo_m(res, north, r0, lado=AREA):
    """Altura e largura (m) do pixel no meio do quadro."""
    m = res * 111320.0
    return m, m * np.cos(np.deg2rad(north - (r0 + lado / 2) * res))


def niveis_cm(nivel_m):
    """Nível da água de cada trecho, como vai para o navegador (uint16, cm)."""
    return np.rint(np.clip(np.nan_to_num(nivel_m), 0, 600) * 100).astype(np.uint16)


def preve(q, nivel, limiar, passo):
    """Faixa do mapa em cada pixel do quadro (sem a folga). nivel: cm por trecho, de niveis_cm; limiar: suscetibilidade
    mínima (0 a 250); passo: de passo_m."""
    chao = np.where(q["chao"] == SEM_CHAO, np.nan, q["chao"] / 10.0); agua = q["susc"] == AGUA

    def uma(barreira, trecho):
        lamina = np.where(trecho > 0, nivel.astype(np.int32)[trecho] - barreira, 0)
        prevista = (lamina >= round(physics30.MIN_DEPTH * 100)) & (q["susc"] >= limiar) & (q["susc"] < AGUA)
        return physics30.faixas(prevista, agua, chao, np.maximum(lamina, 0) / 100.0, passo)
    f = uma(q["barreira"], q["trecho"])
    if "corrego" in q:
        f = physics30.junta_corregos(f, uma(q["barreira_corrego"], q["corrego"]))
    return f[FOLGA:-FOLGA, FOLGA:-FOLGA]
