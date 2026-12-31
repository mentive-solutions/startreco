"""A lista de regiões do site e o que as rotinas do GitHub fazem com ela."""
import io, os, re, sys, tarfile, urllib.error
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest

import publica
from startreco.regioes import REGIOES

SIGLAS = {"41": "PR", "42": "SC", "43": "RS"}
LISTA = publica.regioes()


def test_a_lista_combina_com_o_cadastro():
    assert [r["nome"] for r in LISTA] == [n for n in REGIOES if n in {r["nome"] for r in LISTA}] and LISTA[0]["nome"] == "guaiba"
    for r in LISTA:
        reg = REGIOES[r["nome"]]; assert set(r) <= {"nome", "titulo", "estados", "areas", "previsao", "release", "corregos", "avisos"}
        assert r["titulo"] == reg.titulo and re.match("bacia ", r["titulo"])  # o site escreve "da bacia" e "na bacia"
        assert r["estados"] and set(r["estados"]) <= {SIGLAS[uf] for uf in reg.estados} and r.get("corregos", False) == bool(reg.corregos)
        assert all(r[k].endswith("/") for k in ("areas", "previsao", "release")) and r["previsao"].startswith("previsao30/") and r["release"].startswith("https://github.com/")
        if not publica.do_site(r):  # a versão está no endereço: pacotes novos vão para outra pasta, e a troca é de uma vez
            assert r["areas"].split("/")[-2] == r["release"].split("/")[-2]
        assert all(re.fullmatch(r"\d{7}", c) and txt.endswith(".") for c, txt in r.get("avisos", {}).items())
    for k in ("areas", "previsao", "release"):
        assert len({r[k] for r in LISTA}) == len(LISTA)


def test_enderecos_do_guaiba_nao_mudam():
    g = LISTA[0]; assert (g["areas"], g["previsao"], publica.pacote(g)) == ("areas30/", "previsao30/", "previsao30.tar.gz")
    m = publica.matriz(LISTA); assert [x["nome"] for x in m] == [r["nome"] for r in LISTA] and len({x["pacote"] for x in m}) == len(m)


def _tar(**arquivos):
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w:gz") as t:
        for n, txt in arquivos.items():
            i = tarfile.TarInfo(n.replace("__", ".")); i.size = len(txt); t.addfile(i, io.BytesIO(txt))
    return b.getvalue()


def test_junta_poe_cada_regiao_na_pasta_dela(tmp_path, capsys):
    lista = [dict(nome="a", areas="areas30/", previsao="previsao30/", release="https://github.com/x/y/releases/download/a-v1/"),
             dict(nome="b", areas="https://x.github.io/dados/b-v1/", previsao="previsao30/b/", release="https://github.com/x/dados/releases/download/b-v1/"),
             dict(nome="c", areas="https://x.github.io/dados/c-v1/", previsao="previsao30/c/", release="https://github.com/x/dados/releases/download/c-v1/")]
    base = "https://github.com/x/y/releases/download/previsao30-latest/"
    tem = {"https://github.com/x/y/releases/download/a-v1/areas30.tar.gz": _tar(areas__json=b"A"), base + "previsao30.tar.gz": _tar(niveis30__json=b"1"), base + "previsao30-b.tar.gz": _tar(niveis30__json=b"2")}
    vistos = []; publica.junta(lista, "x/y", str(tmp_path), lambda u: (vistos.append(u), tem.get(u))[1])
    le = lambda *p: tmp_path.joinpath(*p).read_bytes()
    assert le("areas30", "areas.json") == b"A" and le("previsao30", "niveis30.json") == b"1" and le("previsao30", "b", "niveis30.json") == b"2"
    assert not any("dados" in u for u in vistos) and not (tmp_path / "previsao30" / "c").exists()  # o relevo de fora não entra neste site
    assert "::warning::" in capsys.readouterr().out  # a região c ainda não tem previsão, e as outras saem


def test_falha_de_rede_para_a_publicacao(monkeypatch):
    def abre(codigo):
        def f(url, timeout):
            raise urllib.error.HTTPError(url, codigo, "", {}, None)
        return f
    monkeypatch.setattr(publica.urllib.request, "urlopen", abre(404)); assert publica.baixa("https://x/y") is None
    monkeypatch.setattr(publica.urllib.request, "urlopen", abre(503))
    with pytest.raises(SystemExit, match="HTTP 503"):
        publica.baixa("https://x/y", vezes=2, espera=0)
