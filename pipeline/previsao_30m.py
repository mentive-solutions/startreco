"""Previsão diária a 30 m: o nível da água em cada trecho de rio nos próximos 10 dias.

    python pipeline/previsao_30m.py --motor out/motor30/motor30.npz --out out/previsao30

Vale para qualquer região: tudo que muda de uma para outra está no arquivo do motor (export_areas.py motor).

1. Chuva do Open-Meteo na bacia: os 92 dias que já passaram e os 10 de previsão. Os dias passados põem o solo, os rios e o lago no
   estado de hoje, então nada precisa ser guardado de um dia para o outro.
2. Vazão e nível medidos nas réguas da ANA nos últimos dias, que corrigem a conta (vazao30.vazao_com_regua). Régua fora do ar não
   para a previsão: a conta segue com as outras, e o niveis30.json diz quais entraram.
3. Vazão de cada dia e nível da água por trecho (physics30.niveis).
4. niveis30.bin (gzip: níveis em cm, uint16, dia a dia) e niveis30.json. O navegador faz o mapa com eles e com os pacotes de área.
"""
import argparse, datetime as dt, gzip, json, logging, os, re, sys, time
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np
from startreco import areas30, physics30, vazao30

log = logging.getLogger("previsao_30m")
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
ANA = "http://telemetriaws1.ana.gov.br/ServiceANA.asmx/DadosHidrometeorologicos"
PASSADO, DIAS = 92, 10    # o Open-Meteo devolve no máximo 92 dias passados
DIAS_REGUA = 20           # dias de medida que entram: com 15 a previsão já é a mesma que com 92
DESISTE = 3               # réguas seguidas sem resposta
LEITURAS_MIN = 6          # leituras num dia para valer a média
VEZES_MAXIMO = 1.5        # vazão acima disto vezes a maior já medida no posto é defeito do sensor
# Réguas do Guaíba em Porto Alegre, na ordem de uso, e quanto somar (m) para ficar na referência da 87450005, a da calibração, que não
# transmite. Medido nos dias em que as duas funcionaram (nov/2023 e jun a ago/2025)
REGUAS_LAGO = {"87450004": ("Guaíba no Cais Mauá", -0.15), "87450020": ("Guaíba na Usina do Gasômetro", 0.40)}
NIVEL_LAGO = (-1.0, 7.0)  # m; fora disto é defeito
# Nomes das réguas no motor do Guaíba da Release areas30-v1, que não os traz; os motores novos trazem (chave nomes)
NOMES = {"86510000": "Taquari em Muçum", "87380000": "Sinos em Campo Bom", "87170000": "Caí em Barca do Caí", "87160000": "Caí em Nova Palmira",
         "85900000": "Jacuí em Rio Pardo", "85642000": "Jacuí em Passo São Lourenço", "85400000": "Jacuí em Dona Francisca"}


# ---------- dados do dia ----------
def busca(url, params, sessao=None, vezes=5, espera=10.0, timeout=90):
    """GET com novas tentativas em falha de rede, limite de pedidos (429) e erro do servidor."""
    import requests
    s = sessao or requests
    for k in range(vezes):
        try:
            r = s.get(url, params=params, timeout=timeout)
            if r.status_code == 200:
                return r
            motivo = f"HTTP {r.status_code}"
        except requests.RequestException as e:
            motivo = type(e).__name__
        log.warning("%s: %s (tentativa %d de %d)", url.split("/")[2], motivo, k + 1, vezes)
        if k + 1 < vezes:
            time.sleep(espera * (k + 1) * (6 if motivo.endswith("429") else 1))
    raise RuntimeError(f"{url.split('/')[2]} não respondeu: {motivo}")


def chuva(xy, sessao=None, **k):
    """(dias, chuva em mm (dias, pontos)): PASSADO dias antes de hoje e DIAS a partir de hoje, no horário de Brasília."""
    j = busca(OPEN_METEO, dict(latitude=",".join(f"{y:g}" for y in xy[:, 1]), longitude=",".join(f"{x:g}" for x in xy[:, 0]), daily="precipitation_sum",
                               past_days=PASSADO, forecast_days=DIAS, timezone="America/Sao_Paulo"), sessao, **k).json()
    j = j if isinstance(j, list) else [j]; mm = np.array([[np.nan if v is None else v for v in x["daily"]["precipitation_sum"]] for x in j], np.float32).T
    d = np.array(j[0]["daily"]["time"], "datetime64[D]"); assert mm.shape == (PASSADO + DIAS, len(xy)) == (len(d), len(xy))
    if np.isnan(mm).mean() > 0.02 or np.isnan(mm[-DIAS:]).all(1).any():
        raise RuntimeError("a chuva do Open-Meteo veio com falhas demais")
    return d, np.where(np.isnan(mm), np.nan_to_num(np.nanmean(mm, 1))[:, None], mm)  # falha solta: a média do dia na bacia


def telemetria(cod, campo, dias, sessao=None, **k):
    """Média diária medida pela ANA em cada um dos dias (NaN sem medida). campo: Vazao (m³/s) ou Nivel (cm)."""
    br = lambda d: "/".join(reversed(str(d).split("-"))); out = np.full(len(dias), np.nan); por_dia = {}
    x = busca(ANA, dict(codEstacao=cod, dataInicio=br(dias[0]), dataFim=br(dias[-1])), sessao, **k).text
    for m in re.findall(r"<DadosHidrometereologicos .*?</DadosHidrometereologicos>", x, re.S):
        h, v = re.search(r"<DataHora>\s*(\d{4}-\d\d-\d\d)", m), re.search(rf"<{campo}>\s*(-?[\d.,]+)", m)
        if h and v:
            por_dia.setdefault(h[1], []).append(float(v[1].replace(",", ".")))
    for i, d in enumerate(dias):
        v = por_dia.get(str(d), [])
        if len(v) >= LEITURAS_MIN:
            out[i] = np.mean(v)
    return out


def reguas(m, dias, sessao=None, pausa=2.0, **k):
    """Medidas dos dias: vazão (dias, postos) já na área do trecho, nível do lago (dias,) em m e a lista do que entrou. Um pedido por
    vez: o servidor da ANA recusa vários ao mesmo tempo. Depois de DESISTE réguas seguidas sem resposta, o servidor está fora do ar e
    as outras nem são pedidas."""
    falhas = 0

    def pega(cod, campo):
        nonlocal falhas
        nada = np.full(len(dias), np.nan)
        if falhas >= DESISTE:
            return nada
        try:
            v = telemetria(cod, campo, dias, sessao, **k); falhas = 0; return v
        except RuntimeError as e:
            falhas += 1; log.warning("régua %s: %s", cod, e); return nada
        finally:
            time.sleep(pausa)
    nomes = dict(zip(m["codigos"], m["nomes"])) if "nomes" in m else NOMES
    q, usadas = np.full((len(dias), len(m["codigos"])), np.nan), []; anota = lambda cod, nome, v: usadas.append(dict(codigo=cod, nome=nome, dias=int(np.isfinite(v).sum()), ultimo=str(dias[np.isfinite(v)][-1]))) if np.isfinite(v).any() else None
    for j, cod in enumerate(m["codigos"]):
        v = pega(cod, "Vazao"); v[~((v > 0) & (v < VEZES_MAXIMO * m["maximos"][j]))] = np.nan; q[:, j] = v / m["escala"][j]; anota(str(cod), str(nomes.get(cod, cod)), v)
    nivel = np.full(len(dias), np.nan)
    for cod, (nome, soma) in REGUAS_LAGO.items() if int(m["lago"]) else ():
        if np.isnan(nivel).any():
            v = pega(cod, "Nivel") / 100 + soma; v[~((v > NIVEL_LAGO[0]) & (v < NIVEL_LAGO[1])) | np.isfinite(nivel)] = np.nan
            nivel = np.where(np.isfinite(nivel), nivel, v); anota(cod, nome, v)
    return q, nivel, usadas


# ---------- conta ----------
def preve(m, dias, mm, medida, nivel):
    """Vazão (nos lagos, nível) e altura da água por trecho nos últimos DIAS de dias. medida e nivel: só dos dias antes de hoje."""
    n = len(dias); completa = lambda v: np.concatenate([np.full((n - DIAS - len(v), *v.shape[1:]), np.nan), v, np.full((DIAS, *v.shape[1:]), np.nan)])
    ev = vazao30.evapo_climatica((dias - dias.astype("datetime64[Y]")).astype(int) + 1)
    q, _, _ = vazao30.vazao_com_regua(m, (mm @ m["peso"].T).astype(np.float32), ev, m["postos"], completa(medida), int(m["lago"]) or None, completa(nivel),
                                      json.loads(str(m["param"])) if "param" in m else None); q = q[-DIAS:]
    return q, np.array([physics30.niveis(m, x, m["q_comum"], float(m["fator"])) for x in q])


def grava(out, m, dias, mm, q, h, usadas, agora=None):
    os.makedirs(out, exist_ok=True); cm = areas30.niveis_cm(h); n = int(m["rios"]) if "rios" in m else None  # depois do n vêm os córregos, que já estão na área dos rios
    km2 = m["local_km2"][:n]; media = (mm @ m["peso"][:n].T) @ km2 / km2.sum()
    with open(f"{out}/niveis30.bin", "wb") as f:
        f.write(gzip.compress(cm.astype("<u2").tobytes(), 9, mtime=0))
    r = dict(gerado_em=(agora or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"), versao=str(m["versao"]), arquivo="niveis30.bin", dias=[str(d) for d in dias[-DIAS:]], trechos=cm.shape[1], provisorio=True,
             chuva=dict(fonte="Open-Meteo", media_da_bacia_mm=[round(float(v), 1) for v in media[-DIAS:]]), reguas=usadas, **({"nivel_do_guaiba_m": [round(float(v), 2) for v in q[:, int(m["lago"])]]} if int(m["lago"]) else {}),
             trechos_acima_da_cheia_comum=[int(v) for v in (cm[:, 1:n] > 0).sum(1)], **({"corregos_acima_da_cheia_comum": [int(v) for v in (cm[:, n:] > 0).sum(1)]} if n else {}))
    with open(f"{out}/niveis30.json", "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=1)
    return r


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--motor", default="out/motor30/motor30.npz"); ap.add_argument("--out", default="out/previsao30")
    a = ap.parse_args(); logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s"); t0 = time.time(); m = dict(np.load(a.motor))
    dias, mm = chuva(m["xy"]); log.info("chuva de %s a %s", dias[0], dias[-1])
    medida, nivel, usadas = reguas(m, dias[-DIAS - DIAS_REGUA:-DIAS], vezes=3, timeout=40); log.info("%d réguas com medida", len(usadas))
    q, h = preve(m, dias, mm, medida, nivel); r = grava(a.out, m, dias, mm, q, h, usadas)
    print(json.dumps(dict(r, kb=round(os.path.getsize(f"{a.out}/niveis30.bin") / 1e3, 1), segundos=round(time.time() - t0)), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
