"""Empresas que podem incentivar projetos com o Imposto de Renda (lucro real).

Gera dados/empresas-incentivadoras.json para o painel, só com dados públicos:
  1. SUDENE: empresas com incentivo fiscal aprovado (redução de 75%, reinvestimento, isenção).
     Fonte: https://sibf.sudene.gov.br/dados_abertos/pleitos.json (atualizada todo dia pela SUDENE).
  2. Lei Rouanet: empresas que já incentivaram projetos culturais (dados/rouanet-incentivadores-pj.csv,
     exportação pública do SALICNet). A cidade e o estado de cada CNPJ vêm de consulta pública de CNPJ
     (minhareceita.org, com BrasilAPI como reserva) e ficam guardados em dados/cnpj-cache.json.

Nada aqui é dado de cliente. Roda pela ação "Empresas incentivadoras" (toda segunda e à mão).
"""
import csv, io, json, os, re, sys, time, unicodedata, urllib.request, datetime

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DADOS = os.path.join(RAIZ, "dados")
SUDENE_URL = "https://sibf.sudene.gov.br/dados_abertos/pleitos.json"
CACHE = os.path.join(DADOS, "cnpj-cache.json")
MAX_CONSULTAS = int(os.environ.get("MAX_CONSULTAS", "1500"))
UA = {"User-Agent": "painel-otimistas/1.0 (dados publicos)"}
avisos = []


def baixa(url, tempo=180):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=tempo) as r:
        return r.read()


def ano(s):
    m = re.search(r"(\d{4})", str(s or ""))
    return int(m.group(1)) if m else None


def num(s):
    try:
        return float(str(s).replace(",", "."))
    except Exception:
        return 0.0


def titulo(s):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s


# ---------- 1. SUDENE ----------
def le_sudene():
    try:
        L = json.loads(baixa(SUDENE_URL))
    except Exception as e:
        avisos.append(f"SUDENE fora do ar ou bloqueada: {e}")
        return {}
    hoje = datetime.date.today().year
    emp = {}
    for p in L:
        c = re.sub(r"\D", "", str(p.get("cnpj") or ""))
        if len(c) != 14:
            continue
        a = ano(p.get("data_laudo")) or ano(p.get("data_portaria")) or ano(p.get("data_processo"))
        # redução de 75% vale por 10 anos; reinvestimento e isenção também são de empresas no lucro real
        if a and a < hoje - 11:
            continue
        e = emp.setdefault(c, {"nome": titulo(p.get("razao_social")), "uf": str(p.get("uf") or "").upper(),
                               "mun": titulo(p.get("municipio")), "setor": titulo(p.get("setor_economico_abreviado")),
                               "inc": set(), "ano": 0, "emp": 0, "inv": 0.0})
        e["inc"].add(str(p.get("incentivo") or "").strip())
        e["ano"] = max(e["ano"], a or 0)
        e["emp"] = max(e["emp"], int(num(p.get("empregos_diretos"))))
        e["inv"] += num(p.get("valor_investimento"))
    print(f"SUDENE: {len(L)} pleitos, {len(emp)} empresas com incentivo nos últimos 11 anos")
    return emp


# ---------- 2. Rouanet + localização do CNPJ ----------
def fone(t):
    d = re.sub(r"\D", "", str(t or ""))
    if len(d) < 10:
        return ""
    return f"({d[:2]}) {d[2:-4]}-{d[-4:]}"


def completa_contatos(cnpjs, cache):
    """Telefone e e-mail do cadastro público, para quem ainda não tem (Rouanet primeiro, depois SUDENE)."""
    novas = falhas = 0
    for c in cnpjs:
        if novas >= MAX_CONSULTAS:
            break
        v = cache.get(c)
        if v and len(v) >= 7:
            continue
        novas += 1
        info = consulta_cnpj(c)
        if info:
            cache[c] = info
        else:
            falhas += 1
        time.sleep(0.3)
    return novas, falhas


def consulta_cnpj(c):
    for url, f in (
        (f"https://minhareceita.org/{c}", None),
        (f"https://brasilapi.com.br/api/cnpj/v1/{c}", None),
    ):
        try:
            j = json.loads(baixa(url, 30))
            if j.get("uf"):
                return [str(j.get("uf")).upper(), titulo(j.get("municipio")).title(), titulo(j.get("cnae_fiscal_descricao")), titulo(j.get("porte")),
                        titulo(j.get("descricao_situacao_cadastral")), titulo(j.get("email")).lower(), fone(j.get("ddd_telefone_1"))]
        except Exception as e:
            ultimo = str(e)
            continue
    return None


def le_rouanet():
    arq = os.path.join(DADOS, "rouanet-incentivadores-pj.csv")
    if not os.path.exists(arq):
        avisos.append("Base da Rouanet ausente")
        return {}
    cache = {}
    if os.path.exists(CACHE):
        cache = json.load(open(CACHE, encoding="utf-8"))
    out, novas, falhas = {}, 0, 0
    with open(arq, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    rows.sort(key=lambda r: -num(r["valor_incentivado"]))
    for r in rows:
        c = r["cnpj"]
        if (c not in cache or len(cache[c]) < 7) and novas < MAX_CONSULTAS:
            novas += 1
            info = consulta_cnpj(c)
            if info:
                cache[c] = info
            else:
                falhas += 1
            time.sleep(0.35)
        out[c] = {"nome": titulo(r["nome"]), "valor": num(r["valor_incentivado"]), "loc": cache.get(c)}
    json.dump(cache, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    sem = sum(1 for v in out.values() if not v["loc"])
    print(f"Rouanet: {len(out)} empresas; {novas} consultas novas de CNPJ ({falhas} sem resposta); {sem} ainda sem cidade")
    if novas >= 5 and falhas == novas:
        avisos.append("Consulta pública de CNPJ não respondeu nesta rodada")
    return out


def posicoes(linhas):
    """Latitude e longitude de cada cidade (lista pública de municípios), para o mapa do painel."""
    nk = lambda t: re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", str(t).lower()).encode("ascii", "ignore").decode())
    raw = "https://raw.githubusercontent.com/kelvins/municipios-brasileiros/main/csv/"
    try:
        ufs = {r["codigo_uf"]: r["uf"] for r in csv.DictReader(io.StringIO(baixa(raw + "estados.csv").decode("utf-8").lstrip("\ufeff")))}
        pos = {nk(r["nome"]) + "|" + ufs.get(r["codigo_uf"], ""): [round(float(r["latitude"]), 3), round(float(r["longitude"]), 3)]
               for r in csv.DictReader(io.StringIO(baixa(raw + "municipios.csv").decode("utf-8").lstrip("\ufeff")))}
    except Exception as e:
        avisos.append(f"Mapa: lista de municípios indisponível ({e})")
        return {}
    out = {}
    for l in linhas:
        k = nk(l[3]) + "|" + l[2]
        if l[3] and k in pos:
            out[k] = pos[k]
    return out


def main():
    su, ro = le_sudene(), le_rouanet()
    cache = json.load(open(CACHE, encoding="utf-8")) if os.path.exists(CACHE) else {}
    n, f = completa_contatos(sorted(su, key=lambda c: -su[c]["emp"]), cache)
    json.dump(cache, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"Contatos SUDENE: {n} consultas ({f} sem resposta)")
    linhas = []
    for c in sorted(set(su) | set(ro)):
        s, r = su.get(c), ro.get(c)
        loc = cache.get(c) or (r or {}).get("loc")
        uf = (s and s["uf"]) or (loc and loc[0]) or ""
        mun = (s and s["mun"]) or (loc and loc[1]) or ""
        nome = (s and s["nome"]) or (r and r["nome"]) or ""
        setor = (s and s["setor"]) or (loc and loc[2]) or ""
        linhas.append([
            c, nome, uf, mun, setor,
            round(r["valor"]) if r else 0,                         # valor já incentivado na Rouanet (desde 1992)
            "; ".join(sorted(x for x in s["inc"] if x)) if s else "",  # incentivos SUDENE
            s["ano"] if s else 0,                                  # ano mais recente do incentivo SUDENE
            s["emp"] if s else 0,                                  # empregos diretos informados à SUDENE
            (loc[3] if loc and len(loc) > 3 else ""),              # porte (Receita)
            (loc[5] if loc and len(loc) > 5 else ""),              # e-mail do cadastro
            (loc[6] if loc and len(loc) > 6 else ""),              # telefone do cadastro
        ])
    saida = {
        "gerado": datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-3))).strftime("%d/%m/%Y %H:%M"),
        "fontes": {"sudene": SUDENE_URL, "rouanet": "SALICNet (exportação pública de incentivadores)", "cnpj": "minhareceita.org / BrasilAPI"},
        "avisos": avisos,
        "campos": ["cnpj", "nome", "uf", "municipio", "setor", "rouanet", "sudene", "sudene_ano", "empregos", "porte", "email", "tel"],
        "lista": linhas,
    }
    saida["coords"] = posicoes(saida["lista"])
    # se a SUDENE falhou nesta rodada, mantém as empresas da SUDENE do arquivo anterior
    destino = os.path.join(DADOS, "empresas-incentivadoras.json")
    if not su and os.path.exists(destino):
        ant = json.load(open(destino, encoding="utf-8"))
        velhas = [l for l in ant.get("lista", []) if l[6] and l[0] not in ro]
        saida["lista"] = sorted(velhas + [l for l in linhas], key=lambda l: l[0])
        avisos.append("Empresas da SUDENE mantidas da última leitura")
        saida["coords"] = posicoes(saida["lista"])
    json.dump(saida, open(destino, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"Gravado: {len(saida['lista'])} empresas. Avisos: {avisos}")


if __name__ == "__main__":
    main()
