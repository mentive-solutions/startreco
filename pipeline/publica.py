"""A lista de regiões do site (web/public/regioes.json) nas rotinas do GitHub. Só a biblioteca padrão do Python.

    python pipeline/publica.py matriz                  # previsao30: uma tarefa por região
    python pipeline/publica.py junta --site web/dist   # pages: os arquivos de cada região dentro do site

Cada região da lista tem:
- areas: a pasta dos pacotes do relevo. Um caminho é deste site, e o junta a preenche; um endereço https é de um repositório de dados;
- release: de onde baixar o areas30.tar.gz e o motor30.npz dela;
- previsao: a pasta da previsão, sempre neste site. O nome do arquivo dela na Release previsao30-latest sai daqui (pacote).
"""
import argparse, io, json, os, tarfile, time, urllib.error, urllib.request

LISTA = os.path.join(os.path.dirname(__file__), "..", "web", "public", "regioes.json")
PREVISOES = "https://github.com/{repo}/releases/download/previsao30-latest/"


def regioes(arq=LISTA):
    with open(arq, encoding="utf-8") as f:
        return json.load(f)


def do_site(reg):
    """Os pacotes do relevo desta região ficam neste site?"""
    return not reg["areas"].startswith("https://")


def pacote(reg):
    """Nome do arquivo da previsão: previsao30/ dá previsao30.tar.gz, e previsao30/chopim/ dá previsao30-chopim.tar.gz."""
    return reg["previsao"].strip("/").replace("/", "-") + ".tar.gz"


def matriz(lista):
    return [dict(nome=r["nome"], release=r["release"], pacote=pacote(r)) for r in lista]


def pedidos(lista, repo):
    """[(endereço, pasta do site)]: o que o site publica além das páginas."""
    base = PREVISOES.format(repo=repo)
    return [(r["release"] + "areas30.tar.gz", r["areas"]) for r in lista if do_site(r)] + [(base + pacote(r), r["previsao"]) for r in lista]


def baixa(url, vezes=5, espera=5.0):
    """Bytes do arquivo, ou None se ele não existe (404). Outra falha, depois das tentativas, é erro: melhor o site de antes no ar do que um
    sem os mapas."""
    for k in range(1, vezes + 1):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            motivo = f"HTTP {e.code}"
        except OSError as e:
            motivo = str(e)
        print(f"{url}: {motivo} (tentativa {k} de {vezes})", flush=True)
        if k < vezes:
            time.sleep(espera * k)
    raise SystemExit(f"Não foi possível baixar {url}: {motivo}")


def junta(lista, repo, site, baixa=baixa):
    for url, pasta in pedidos(lista, repo):
        b = baixa(url)
        if b is None:
            print(f"::warning::Ainda não existe {url}"); continue
        destino = os.path.join(site, *pasta.strip("/").split("/")); os.makedirs(destino, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(b)) as t:
            t.extractall(destino, filter="data")
        print(f"{pasta}: {len(b) / 1e6:.1f} MB")


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("o_que", choices=("matriz", "junta")); ap.add_argument("--site", default="web/dist")
    a = ap.parse_args()
    if a.o_que == "matriz":
        print(json.dumps(matriz(regioes()), ensure_ascii=False))
    else:
        junta(regioes(), os.environ["GITHUB_REPOSITORY"], a.site)


if __name__ == "__main__":
    main()
