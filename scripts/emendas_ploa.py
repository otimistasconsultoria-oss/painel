#!/usr/bin/env python3
"""Emendas apresentadas ao Projeto de Lei Orçamentária (PLOA) para o painel Otimistas.

Fonte: pesquisa de emendas à LOA da Câmara (www.camara.leg.br/orcamento-da-uniao/loa/emendas), a mesma que o Congresso indica
na página da LOA. A página de resultado é HTML com 20 emendas por página; as listas de autores e órgãos vêm em JSON.
Passo 1: todas as emendas de cada autor (número, funcional, ação, localidade, GND, modalidade, RP, fonte, valor).
Passo 2: as emendas de cada órgão, só para saber o ministério de cada emenda (a página do autor não mostra o órgão).
Grava dados/emendas-ploa-<ano>.json. Rodado pela ação do GitHub "Emendas ao PLOA" (manual, diária e quando o script muda).
Só usa a biblioteca padrão do Python. Conferido no navegador em 16/12/2026: PLOA 2027 = codPL 203, etapa 10 = Emendas Apresentadas.
"""
import concurrent.futures as cf, datetime, html, json, os, re, sys, time, urllib.parse, urllib.request

ANO = os.environ.get('ANO', '2027')
COD_PL = os.environ.get('COD_PL', '203')
MOMENTO = os.environ.get('MOMENTO', '10')
BASE = 'https://www.camara.leg.br/orcamento-da-uniao/loa/'
UA = {'User-Agent': 'Mozilla/5.0 (painel Otimistas; consulta pública de emendas)', 'Accept': 'text/html,application/json'}
SAIDA = os.environ.get('SAIDA', 'dados')
AVISOS = []


def pega(url, tentativas=4):
    for i in range(tentativas):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read().decode('utf-8', 'replace')
        except Exception as e:  # noqa
            if i == tentativas - 1:
                raise
            time.sleep(2 + 3 * i)


def lista(tipo):
    return json.loads(pega(BASE + 'emendas-loa/%s?%s' % (tipo, urllib.parse.urlencode({'codPL': COD_PL, 'numMomento': MOMENTO}))))


def limpa(s):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s or ''))).strip()


RX_SUB = re.compile(r"<tr class=[\'\"]table__subhead[\'\"]>\s*<th[^>]*>(.*?)</th>", re.S)   # a Câmara usa aspas simples nos atributos
RX_ROW = re.compile(r"<tr class=[\'\"]g-table__row[\'\"]>(.*?)</tr>", re.S)
RX_TD = re.compile(r"<td[^>]*data-th=[\'\"]([^\'\"]+)[\'\"][^>]*>(.*?)</td>", re.S)
RX_FUNC = re.compile(r'^\d{2}\.\d{3}\.\d{4}\.\w{4}\.\w{4}$')
RX_LOCAL = re.compile(r'^(N[oa]s? |Nacional|Exterior|Em )')
RX_TOT = re.compile(r'Exibindo resultados de\s*(\d+)\s*a\s*(\d+)\s*de\s*(\d+)', re.S)


def pagina(params, n):
    q = dict(codPL=COD_PL, ano=ANO, numMomento=MOMENTO, agruparPor='nomeAutor', pagina=n, **params)
    h = pega(BASE + 'emendas-loa__resultado?' + urllib.parse.urlencode(q))
    linhas, sub = [], ''
    pos = 0
    eventos = sorted([(m.start(), 's', m) for m in RX_SUB.finditer(h)] + [(m.start(), 'r', m) for m in RX_ROW.finditer(h)], key=lambda t: t[0])
    for _, tipo, m in eventos:
        if tipo == 's':
            sub = limpa(m.group(1))
            continue
        cel = {k: limpa(v) for k, v in RX_TD.findall(m.group(1))}
        if cel.get('Emenda'):
            linhas.append((sub, cel))
    t = RX_TOT.search(limpa(h))
    total = int(t.group(3)) if t else len(linhas)
    return linhas, total


def todas(params):
    out, n = [], 1
    while True:
        linhas, total = pagina(params, n)
        out += linhas
        if not linhas or len(out) >= total or n > 200:
            return out
        n += 1


def main():
    os.makedirs(SAIDA, exist_ok=True)
    autores, orgaos = lista('autores'), lista('orgaos')
    print('autores: %d · órgãos: %d' % (len(autores), len(orgaos)), file=sys.stderr)
    if os.environ.get('DIAG') == '4':   # onde a página acha o codPL
        h = pega(BASE + 'emendas?ano=2027')
        srcs = re.findall(r'<script[^>]+src=["\']([^"\']+)', h); print('DIAG srcs', srcs[:30])
        for u in srcs:
            if u.startswith('//'): u = 'https:' + u
            elif u.startswith('/'): u = 'https://www.camara.leg.br' + u
            if 'camara.leg.br' not in u: continue
            try:
                js = pega(u)
            except Exception as ex:
                print('DIAG js erro', u, ex); continue
            if 'emendas-loa' not in u: continue
            for m in list(re.finditer(r'codPL|numMomento|emendas-loa/|ano', js))[:14]:
                print('DIAG js', repr(js[max(0, m.start() - 260):m.start() + 200]))
        for t in ('codPL', 'data-ano', 'ano=', 'emendas'):
            for m in list(re.finditer(t, h))[:3]:
                print('DIAG html', t, repr(h[max(0, m.start() - 120):m.start() + 160]))
        return
    if os.environ.get('DIAG') == '3':   # como achar o codPL de cada ano
        for y in ('2025', '2026', '2027', '2028'):
            try:
                h = pega(BASE + 'emendas?ano=' + y)
                print('DIAG ano', y, len(h), sorted(set(re.findall(r'codPL["\'=:\s]+(\d+)', h)))[:10], sorted(set(re.findall(r'(?:data-[a-z-]*pl[a-z-]*|name=.?codPL.?)[^>]{0,80}', h)))[:5])
                for t in ('codPL', 'momentos', 'emendas-loa/'):
                    i = h.find(t); print('DIAG  ', t, i, repr(h[max(0, i - 150):i + 200]) if i >= 0 else '')
                ms = pega(BASE + 'emendas-loa/momentos?ano=' + y); print('DIAG momentos', y, ms[:300])
            except Exception as ex:
                print('DIAG ano', y, 'erro', ex)
        return
    if os.environ.get('DIAG') == '2':   # etapas da tramitação que já têm dados
        ms = json.loads(pega(BASE + 'emendas-loa/momentos?' + urllib.parse.urlencode({'ano': ANO})))
        print('DIAG momentos', json.dumps(ms, ensure_ascii=False)[:1500])
        for m in (ms if isinstance(ms, list) else []):
            num = str(m.get('numMomento') or m.get('codMomento') or m.get('id') or '')
            if not num: continue
            q = dict(codPL=COD_PL, ano=ANO, numMomento=num, agruparPor='nomeAutor', pagina=1, autor=autores[0]['codAutor'])
            try:
                h = pega(BASE + 'emendas-loa__resultado?' + urllib.parse.urlencode(q))
                ths = re.findall(r"<th[^>]*>(.*?)</th>", h, re.S)
                t = RX_TOT.search(limpa(h))
                print('DIAG momento', num, 'linhas', len(RX_ROW.findall(h)), 'total', t.group(3) if t else '-', 'colunas', [limpa(x) for x in ths][:14],
                      'data-th', sorted(set(re.findall(r"data-th=[\'\"]([^\'\"]+)", h))))
            except Exception as ex:
                print('DIAG momento', num, 'erro', ex)
        return
    if os.environ.get('DIAG'):
        q = dict(codPL=COD_PL, ano=ANO, numMomento=MOMENTO, agruparPor='nomeAutor', pagina=1, autor=autores[0]['codAutor'])
        h = pega(BASE + 'emendas-loa__resultado?' + urllib.parse.urlencode(q))
        print('DIAG len', len(h), 'g-table', h.count('g-table'), 'subhead', h.count('subhead'), 'data-th', h.count('data-th'))
        for t in ('<table', 'g-table__row', 'subhead', 'Exibindo', 'resultado'):
            i = h.find(t); print('DIAG', t, i, repr(h[max(0, i - 80):i + 500]) if i >= 0 else '')
        print('DIAG inicio', repr(h[:1500]))
        return
    emendas, aut = {}, {}
    def por_autor(a):
        return a, todas({'autor': a['codAutor']})
    with cf.ThreadPoolExecutor(6) as ex:
        for a, linhas in ex.map(por_autor, autores):
            for sub, c in linhas:
                m = re.match(r'(.*?)\s+-\s+(S/PARTIDO|[^/]+?)\s*/\s*([A-Z]{2})$', sub)
                aut[a['codAutor']] = [m.group(1), '' if m.group(2) == 'S/PARTIDO' else m.group(2), '' if m.group(3) == 'NA' else m.group(3)] if m else [sub or a['nomAbrevAutor'], '', '']
                tit = c.get('Título/Subtítulo', '')
                partes = [p.strip() for p in tit.split(' - ')]
                funcional = partes[0] if partes and RX_FUNC.match(partes[0]) else ''
                resto = partes[1:] if funcional else partes
                i = next((k for k, p in enumerate(resto) if k and RX_LOCAL.match(p)), len(resto))
                acao, local = ' - '.join(resto[:i]), ' - '.join(resto[i:])
                v = c.get('Valor', '0').replace('.', '').replace(',', '.')
                try:
                    v = float(v)
                except ValueError:
                    v = 0.0
                emendas[c['Emenda']] = [c['Emenda'], a['codAutor'], funcional[:2], funcional, acao, local, c.get('GND', ''), c.get('MA', ''), c.get('RP', ''), c.get('Fonte', ''), v, '']
    print('emendas: %d' % len(emendas), file=sys.stderr)
    def por_orgao(o):
        return o, todas({'orgao': o['codOrgao']})
    with cf.ThreadPoolExecutor(6) as ex:
        for o, linhas in ex.map(por_orgao, orgaos):
            for _, c in linhas:
                if c['Emenda'] in emendas:
                    emendas[c['Emenda']][11] = o['codOrgao']
    POR_ORGAO = {'36000': '10', '42000': '13', '51000': '27', '55000': '08', '26000': '12', '28000': '28', '73000': '28'}
    for e in emendas.values():
        if not e[2] and e[11] in POR_ORGAO:
            e[2] = POR_ORGAO[e[11]]
    sem = sum(1 for e in emendas.values() if not e[11])
    if sem:
        AVISOS.append('%d emendas sem órgão identificado.' % sem)
    coords = {}
    try:   # posição das cidades para o mapa (lista pública de municípios com latitude e longitude, código IBGE)
        import csv, io, unicodedata
        nk = lambda t: re.sub(r'[^a-z0-9]', '', unicodedata.normalize('NFKD', t.lower()).encode('ascii', 'ignore').decode())
        raw = 'https://raw.githubusercontent.com/kelvins/municipios-brasileiros/main/csv/'
        ufs = {r['codigo_uf']: r['uf'] for r in csv.DictReader(io.StringIO(pega(raw + 'estados.csv').lstrip('\ufeff')))}
        pos = {}
        for r in csv.DictReader(io.StringIO(pega(raw + 'municipios.csv').lstrip('\ufeff'))):
            pos[nk(r['nome']) + '|' + ufs.get(r['codigo_uf'], '')] = [round(float(r['latitude']), 3), round(float(r['longitude']), 3)]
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
            AVISOS.append('%d cidades sem posição no mapa: %s' % (len(falta), ', '.join(sorted(falta)[:15])))
    except Exception as ex:  # noqa
        AVISOS.append('Mapa: não consegui ler a lista de municípios (%s).' % ex)
    out = {'coords': coords, 'gerado': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%MZ'), 'ano': ANO, 'etapa': 'Emendas apresentadas',
           'fonte': 'Câmara dos Deputados · pesquisa de emendas à LOA', 'avisos': AVISOS,
           'campos': ['numero', 'autor', 'funcao', 'funcional', 'acao', 'localidade', 'gnd', 'modalidade', 'rp', 'fonte', 'valor', 'orgao'],
           'autores': aut, 'orgaos': {o['codOrgao']: o['nomOrgao'] for o in orgaos}, 'emendas': sorted(emendas.values(), key=lambda e: e[0])}
    alvo = os.path.join(SAIDA, 'emendas-ploa-%s.json' % ANO)
    if len(emendas) < 1000 and os.path.exists(alvo):
        print('poucas emendas (%d): mantive o arquivo anterior' % len(emendas))
        return
    with open(alvo, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    print('gravado: %d emendas de %d autores · %s' % (len(emendas), len(aut), '; '.join(AVISOS) or 'sem avisos'))


if __name__ == '__main__':
    main()
