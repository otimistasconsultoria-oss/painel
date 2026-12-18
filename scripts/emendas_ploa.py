#!/usr/bin/env python3
"""Emendas ao Orçamento da União (PLOA/LOA) para o painel Otimistas, por ano e por etapa da tramitação.

Fonte: pesquisa de emendas à LOA da Câmara (www.camara.leg.br/orcamento-da-uniao/loa/emendas). A página de resultado é HTML
(20 emendas por página); as listas de etapas, autores e órgãos vêm em JSON.

Tudo é automático, todo ano:
- Anos: o do próximo Orçamento (ano atual + 1) e o do Orçamento em execução (ano atual), se a Câmara tiver etapas para eles.
- Código do projeto (codPL): guardado em dados/emendas-ploa-config.json; ano novo sem código = procura sozinho
  (testa códigos vizinhos aos já conhecidos até achar um que devolva emendas daquele ano) e grava.
- Etapas: lidas da própria Câmara (Emendas Apresentadas, Relatoria Setorial, Relatoria Geral, Autógrafo...). Cada etapa nova
  que aparecer entra sozinha; o valor de cada emenda é guardado por etapa.
- Tetos: calculados dos próprios dados de cada etapa (cota de deputado e de senador = valor mais comum por autor nas
  individuais; bancada = valor mais comum por bancada; comissões = soma aprovada nas etapas de relatoria em diante).
- Orçamento já virou lei e nada mudou há 30 dias: não lê de novo.
Grava dados/emendas-ploa-<ano>.json e dados/emendas-ploa-anos.json (índice que o painel lê).
Só biblioteca padrão. Conferido em 16/12/2026: PLOA 2027 = codPL 203; etapas 10 e 25 (LOA 2027 aprovada no Congresso em 17/12/2026; etapas finais entram quando a Câmara publicar); 2026 e 2025 com 10, 20, 30 e 60.
"""
import collections, concurrent.futures as cf, csv, datetime, html, io, json, os, re, sys, time, unicodedata, urllib.parse, urllib.request

BASE = 'https://www.camara.leg.br/orcamento-da-uniao/loa/'
UA = {'User-Agent': 'Mozilla/5.0 (painel Otimistas; consulta pública de emendas)', 'Accept': 'text/html,application/json'}
SAIDA = os.environ.get('SAIDA', 'dados')
CONF = os.path.join(SAIDA, 'emendas-ploa-config.json')
HOJE = datetime.datetime.now(datetime.timezone.utc)
FIOS = int(os.environ.get('FIOS', '5'))


def pega(url, tentativas=5):
    for i in range(tentativas):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read().decode('utf-8', 'replace')
        except Exception:  # noqa
            if i == tentativas - 1:
                raise
            time.sleep(3 + 5 * i)


def limpa(s):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s or ''))).strip()


RX_SUB = re.compile(r"<tr class=[\'\"]table__subhead[\'\"]>\s*<th[^>]*>(.*?)</th>", re.S)   # a Câmara usa aspas simples nos atributos
RX_ROW = re.compile(r"<tr class=[\'\"]g-table__row[\'\"]>(.*?)</tr>", re.S)
RX_TD = re.compile(r"<td[^>]*data-th=[\'\"]([^\'\"]+)[\'\"][^>]*>(.*?)</td>", re.S)
RX_FUNC = re.compile(r'^\d{2}\.\d{3}\.\d{4}\.\w{4}\.\w{4}$')
RX_LOCAL = re.compile(r'^(N[oa]s? |Nacional|Exterior|Em )')
RX_TOT = re.compile(r'Exibindo resultados de\s*(\d+)\s*a\s*(\d+)\s*de\s*(\d+)', re.S)


def lista(tipo, cod, mom):
    return json.loads(pega(BASE + 'emendas-loa/%s?%s' % (tipo, urllib.parse.urlencode({'codPL': cod, 'numMomento': mom}))))


def momentos(ano):
    try:
        ms = json.loads(pega(BASE + 'emendas-loa/momentos?' + urllib.parse.urlencode({'ano': ano})))
        return [(str(m['numMomento']), m.get('desMomento') or str(m['numMomento'])) for m in ms if m.get('numMomento')]
    except Exception:  # noqa
        return []


def pagina(cod, ano, mom, params, n):
    q = dict(codPL=cod, ano=ano, numMomento=mom, agruparPor='nomeAutor', pagina=n, **params)
    h = pega(BASE + 'emendas-loa__resultado?' + urllib.parse.urlencode(q))
    linhas, sub = [], ''
    ev = sorted([(m.start(), 's', m) for m in RX_SUB.finditer(h)] + [(m.start(), 'r', m) for m in RX_ROW.finditer(h)], key=lambda t: t[0])
    for _, tipo, m in ev:
        if tipo == 's':
            sub = limpa(m.group(1))
            continue
        cel = {k: limpa(v) for k, v in RX_TD.findall(m.group(1))}
        if cel.get('Emenda'):
            linhas.append((sub, cel))
    t = RX_TOT.search(limpa(h))
    return linhas, (int(t.group(3)) if t else len(linhas))


def todas(cod, ano, mom, params):
    out, n = [], 1
    while True:
        linhas, total = pagina(cod, ano, mom, params, n)
        out += linhas
        if not linhas or len(out) >= total or n > 300:
            return out
        n += 1


def acha_codpl(ano, conf):
    """Procura o código do projeto de lei daquele ano: testa códigos perto dos conhecidos."""
    if conf['pl'].get(ano):
        return conf['pl'][ano]
    ms = momentos(ano)
    if not ms:
        return None
    mom = ms[0][0]
    conh = {int(a): int(c) for a, c in conf['pl'].items()}
    ref_ano, ref_cod = min(conh.items(), key=lambda t: abs(t[0] - int(ano)))
    passo = 1 if int(ano) > ref_ano else -1
    for d in range(1, 160):
        c = ref_cod + passo * d
        try:
            aut = lista('autores', c, mom)
            if not aut:
                continue
            usados = set(conf['pl'].values())
            if str(c) in usados:
                continue
            for a in aut[:3]:
                q = dict(codPL=c, ano=ano, numMomento=mom, agruparPor='nomeAutor', pagina=1, autor=a['codAutor'])
                h = pega(BASE + 'emendas-loa__resultado?' + urllib.parse.urlencode(q))
                if RX_ROW.search(h) and ('OR' + ano) in h:   # o espelho de cada emenda fica em .../OR<ano>/emendas/...
                    print('codPL de %s = %d (achado testando)' % (ano, c))
                    conf['pl'][ano] = str(c)
                    return str(c)
        except Exception:  # noqa
            continue
    return None


def separa_titulo(tit):
    partes = [p.strip() for p in tit.split(' - ')]
    funcional = partes[0] if partes and RX_FUNC.match(partes[0]) else ''
    resto = partes[1:] if funcional else partes
    i = next((k for k, p in enumerate(resto) if k and RX_LOCAL.match(p)), len(resto))
    return funcional, ' - '.join(resto[:i]), ' - '.join(resto[i:])


def num(v):
    try:
        return float(str(v or '0').replace('.', '').replace(',', '.'))
    except ValueError:
        return 0.0


POR_ORGAO = {'36000': '10', '42000': '13', '51000': '27', '55000': '08', '26000': '12', '28000': '28', '73000': '28'}


def le_ano(ano, cod, ms, avisos):
    """Lê todas as etapas de um ano."""
    emendas, aut, nomes_org = {}, {}, {}
    k_et = len(ms)
    for ie, (mom, des) in enumerate(ms):
        autores = lista('autores', cod, mom)
        print('%s · etapa %s (%s): %d autores' % (ano, mom, des, len(autores)), file=sys.stderr)
        def por_autor(a):
            return a, todas(cod, ano, mom, {'autor': a['codAutor']})
        n_et = 0
        with cf.ThreadPoolExecutor(FIOS) as ex:
            for a, linhas in ex.map(por_autor, autores):
                for sub, c in linhas:
                    m = re.match(r'(.*?)\s+-\s+(S/PARTIDO|[^/]+?)\s*/\s*([A-Z]{2})$', sub)
                    if a['codAutor'] not in aut:
                        aut[a['codAutor']] = [m.group(1), '' if m.group(2) == 'S/PARTIDO' else m.group(2), '' if m.group(3) == 'NA' else m.group(3)] if m else [sub or a['nomAbrevAutor'], '', '']
                    e = emendas.get(c['Emenda'])
                    if not e:
                        funcional, acao, local = separa_titulo(c.get('Título/Subtítulo', ''))
                        e = emendas[c['Emenda']] = [c['Emenda'], a['codAutor'], funcional[:2], funcional, acao, local, c.get('GND', ''), c.get('MA', ''), c.get('RP', ''), c.get('Fonte', ''), 0.0, '', [None] * k_et]
                    e[12][ie] = (e[12][ie] or 0) + num(c.get('Valor'))
                    n_et += 1
        print('  linhas: %d' % n_et, file=sys.stderr)
        if ie == 0:   # órgão de cada emenda (a página do autor não mostra), lido uma vez por ano
            orgaos = lista('orgaos', cod, mom)
            nomes_org.update({o['codOrgao']: o['nomOrgao'] for o in orgaos})
            def por_orgao(o):
                return o, todas(cod, ano, mom, {'orgao': o['codOrgao']})
            with cf.ThreadPoolExecutor(FIOS) as ex:
                for o, linhas in ex.map(por_orgao, orgaos):
                    for _, c in linhas:
                        if c['Emenda'] in emendas:
                            emendas[c['Emenda']][11] = o['codOrgao']
    for e in emendas.values():
        if not e[2] and e[11] in POR_ORGAO:
            e[2] = POR_ORGAO[e[11]]
        e[10] = next((v for v in e[12] if v is not None), 0.0)   # valor apresentado (primeira etapa em que aparece)
    sem = sum(1 for e in emendas.values() if not e[11])
    if sem:
        avisos.append('%d emendas sem órgão identificado.' % sem)
    return emendas, aut, nomes_org


def tipo_autor(nome):
    return 'banc' if re.match(r'Bancada', nome, re.I) else 'com' if re.match(r'(Comiss|Com\.)', nome, re.I) else 'out' if re.match(r'(Relat|Mesa)', nome, re.I) else 'ind'


def moda(vals):
    c = collections.Counter(round(v / 1e5) * 1e5 for v in vals if v > 0)
    return c.most_common(1)[0][0] if c else 0


def tetos(emendas, aut, ms):
    """Cotas e espaço de cada tipo de emenda, por etapa, calculados dos próprios dados."""
    out = []
    for ie, (mom, des) in enumerate(ms):
        ind, banc, com = collections.Counter(), collections.Counter(), 0.0
        for e in emendas.values():
            v = e[12][ie]
            if not v:
                continue
            t = tipo_autor(aut.get(e[1], [''])[0])
            if t == 'ind' and e[8] == '6':
                ind[e[1]] += v
            elif t == 'banc':
                banc[e[1]] += v
            elif t == 'com':
                com += v
        dep = moda(ind.values())
        sen = moda([v for v in ind.values() if v > dep * 1.2]) if dep else 0
        uf = moda(banc.values())
        out.append({'etapa': mom, 'nome': des, 'dep': dep, 'sen': sen, 'uf': uf,
                    'ind': (513 * dep + 81 * sen) if dep and sen else sum(ind.values()), 'banc': 27 * uf if uf else sum(banc.values()),
                    'com': com if ie > 0 else None,   # na apresentação o pedido de comissão não é limite; a partir da relatoria é o aprovado
                    'pedido': {'ind': sum(ind.values()), 'banc': sum(banc.values()), 'com': com}})
    return out


def posicoes(emendas, avisos):
    coords = {}
    try:   # posição das cidades para o mapa (lista pública de municípios com latitude e longitude)
        nk = lambda t: re.sub(r'[^a-z0-9]', '', unicodedata.normalize('NFKD', t.lower()).encode('ascii', 'ignore').decode())
        raw = 'https://raw.githubusercontent.com/kelvins/municipios-brasileiros/main/csv/'
        ufs = {r['codigo_uf']: r['uf'] for r in csv.DictReader(io.StringIO(pega(raw + 'estados.csv').lstrip('\ufeff')))}
        pos = {nk(r['nome']) + '|' + ufs.get(r['codigo_uf'], ''): [round(float(r['latitude']), 3), round(float(r['longitude']), 3)]
               for r in csv.DictReader(io.StringIO(pega(raw + 'municipios.csv').lstrip('\ufeff')))}
        falta = set()
        for e in emendas.values():
            m = re.match(r'^.*[Mm]unic[ií]pio de (.+?) - ([A-Z]{2})$', e[5])
            if not m:
                continue
            k = nk(m.group(1)) + '|' + m.group(2)
            if k in pos:
                coords[m.group(1) + '|' + m.group(2)] = pos[k]
            else:
                falta.add(m.group(1) + '/' + m.group(2))
        if falta:
            avisos.append('%d cidades sem posição no mapa: %s' % (len(falta), ', '.join(sorted(falta)[:15])))
    except Exception as ex:  # noqa
        avisos.append('Mapa: não consegui ler a lista de municípios (%s).' % ex)
    return coords


def main():
    os.makedirs(SAIDA, exist_ok=True)
    conf = {'pl': {'2027': '203'}}
    if os.path.exists(CONF):
        try:
            conf = json.load(open(CONF, encoding='utf-8'))
        except Exception:  # noqa
            pass
    idx_p = os.path.join(SAIDA, 'emendas-ploa-anos.json')
    indice = {}
    if os.path.exists(idx_p):
        try:
            indice = {i['ano']: i for i in json.load(open(idx_p, encoding='utf-8'))['anos']}
        except Exception:  # noqa
            pass
    anos = [os.environ['ANO']] if os.environ.get('ANO') else [str(HOJE.year + 1), str(HOJE.year)]
    for ano in anos:
        ms = momentos(ano)
        if not ms:
            print('%s: a Câmara ainda não tem etapas para esse ano' % ano)
            continue
        alvo = os.path.join(SAIDA, 'emendas-ploa-%s.json' % ano)
        ant = None
        if os.path.exists(alvo):
            try:
                ant = json.load(open(alvo, encoding='utf-8'))
            except Exception:  # noqa
                ant = None
        lei = any(re.search(r'aut[óo]grafo|reda[çc][ãa]o final', d, re.I) for _, d in ms)
        if ant and lei and [e['etapa'] for e in ant.get('etapas', [])] == [m for m, _ in ms] and not os.environ.get('FORCAR'):
            g = datetime.datetime.strptime(ant['gerado'], '%Y-%m-%dT%H:%MZ').replace(tzinfo=datetime.timezone.utc)
            if (HOJE - g).days < 30:
                print('%s: Orçamento já aprovado e lido há menos de 30 dias; não li de novo' % ano)
                continue
        cod = acha_codpl(ano, conf)
        if not cod:
            print('%s: não achei o código do projeto de lei; fica para a próxima execução' % ano)
            continue
        avisos = []
        emendas, aut, orgs = le_ano(ano, cod, ms, avisos)
        if len(emendas) < 1000:
            print('%s: poucas emendas (%d); mantive o arquivo anterior' % (ano, len(emendas)))
            continue
        tt = tetos(emendas, aut, ms)
        out = {'gerado': HOJE.strftime('%Y-%m-%dT%H:%MZ'), 'ano': ano, 'codPL': cod, 'lei': lei,
               'etapas': [{'etapa': m, 'nome': d} for m, d in ms], 'tetos': tt,
               'fonte': 'Câmara dos Deputados · pesquisa de emendas à LOA', 'avisos': avisos, 'coords': posicoes(emendas, avisos),
               'campos': ['numero', 'autor', 'funcao', 'funcional', 'acao', 'localidade', 'gnd', 'modalidade', 'rp', 'fonte', 'valor_apresentado', 'orgao', 'valor_por_etapa'],
               'autores': aut, 'orgaos': orgs, 'emendas': sorted(emendas.values(), key=lambda e: e[0])}
        with open(alvo, 'w', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
        indice[ano] = {'ano': ano, 'arquivo': os.path.basename(alvo), 'etapas': out['etapas'], 'lei': lei, 'gerado': out['gerado']}
        print('%s gravado: %d emendas, %d autores, etapas %s · %s' % (ano, len(emendas), len(aut), ', '.join(d for _, d in ms), '; '.join(avisos) or 'sem avisos'))
    with open(CONF, 'w', encoding='utf-8') as f:
        json.dump(conf, f, ensure_ascii=False, indent=1)
    if indice:
        with open(idx_p, 'w', encoding='utf-8') as f:
            json.dump({'gerado': HOJE.strftime('%Y-%m-%dT%H:%MZ'), 'anos': sorted(indice.values(), key=lambda i: i['ano'], reverse=True)}, f, ensure_ascii=False)


if __name__ == '__main__':
    main()
