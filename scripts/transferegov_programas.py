#!/usr/bin/env python3
"""Programas do TransfereGov abertos (proposta voluntária, emenda e beneficiário específico) para o painel Otimistas.

Fontes, na ordem: (1) endereços fixados em FONTES_MANUAIS (abaixo), (2) a nova área de downloads do TransfereGov
(api-publica.transferegov.gestao.gov.br/downloads, que substituiu o repositório antigo em 31/08/2026: o script descobre os
arquivos sozinho), (3) o repositório antigo repositorio.dados.gov.br/seges/detru/ (desligado; fica como última tentativa).
Arquivos procurados (antigo Siconv):
  - siconv_programa.csv.zip           (programas: órgão, modalidade, quem pode propor, janelas de recebimento)
  - siconv_programa_proposta.csv.zip  (qual proposta foi para qual programa)
  - siconv_proposta.csv.zip           (propostas: proponente, cidade, estado, valor, situação, data)
e grava em dados/:
  - transferegov-programas.json     (programas abertos ou que abrem em até 60 dias, com as propostas já enviadas a cada um)
  - transferegov-diagnostico.json   (colunas encontradas em cada arquivo, contagens e avisos: serve para conferir o formato)
Rodado pela ação do GitHub "Programas TransfereGov" (manual e diária). Só usa a biblioteca padrão do Python.
O Apps Script não aguenta esses arquivos (passam de 100 MB descompactados); por isso o trabalho é feito aqui.
Para testar sem internet: TG_LOCAL=pasta_com_os_zips python transferegov_programas.py
"""
import csv, io, json, os, re, statistics, sys, tempfile, unicodedata, urllib.request, urllib.error, zipfile, datetime

BASE = 'https://repositorio.dados.gov.br/seges/detru/'
NOVA = 'https://api-publica.transferegov.gestao.gov.br'
DADOSGOV = NOVA + '/downloads/dadosgov/'   # carga diária dos siconv_*.zip (conferido em 14/12/2026 por terceiros que usam a mesma fonte)
ARQ = {'programa': 'siconv_programa.csv.zip', 'prog_prop': 'siconv_programa_proposta.csv.zip', 'proposta': 'siconv_proposta.csv.zip'}
# Se o diagnóstico mostrar o endereço certo de cada arquivo e a descoberta automática falhar, cole aqui (ex.: 'programa': 'https://...zip')
FONTES_MANUAIS = {}
UA = {'User-Agent': 'Mozilla/5.0 (painel Otimistas; dados abertos TransfereGov)', 'Accept': '*/*'}
SAIDA = os.environ.get('SAIDA', 'dados')
LOCAL = os.environ.get('TG_LOCAL', '')
JANELA_FUTURA = 60          # dias: programa que abre em até 60 dias entra como "previsto"
MAX_PROPS = 60              # propostas mais recentes guardadas por programa (as contagens usam todas)
csv.field_size_limit(10 ** 8)
DIAG = {'arquivos': {}, 'avisos': []}


def norm(s):
    s = unicodedata.normalize('NFD', str(s or '')).encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', s.upper()).strip()


def pega_texto(url, limite=3_000_000):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
            return r.status, r.headers.get('Content-Type', ''), r.read(limite).decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, '', ''
    except Exception as e:  # noqa
        return 'erro', '', str(e)


def descobre_fontes():
    """Procura os endereços dos arquivos na nova área de downloads e a documentação da nova API. Tudo vai para o diagnóstico."""
    D = DIAG.setdefault('descoberta', {'testados': [], 'links': [], 'api': {}})
    achados = set()
    def guarda(u, cod, tipo, txt):
        D['testados'].append({'url': u, 'http': cod, 'tipo': tipo, 'inicio': txt[:300]})
        for m in re.findall(r'https?://[^\s"\'<>()]+?\.(?:zip|csv)(?:\?[^\s"\'<>()]*)?', txt):
            achados.add(m)
        for m in re.findall(r'["\'](/[^"\'\s<>]*?\.(?:zip|csv))["\']', txt):
            achados.add(NOVA + m)
    c0, t0, lst = pega_texto(DADOSGOV)
    guarda(DADOSGOV, c0, t0, lst or '')
    for m in re.findall(r'href=["\']([^"\'?#]+?\.zip)["\']', lst or '', re.I):
        achados.add(m if m.startswith('http') else (NOVA + m if m.startswith('/') else DADOSGOV + m))
    cod, tp, html = pega_texto(NOVA + '/downloads')
    guarda(NOVA + '/downloads', cod, tp, html)
    scripts = re.findall(r'<script[^>]+src="([^"]+)"', html or '')
    for sc in scripts[:8]:
        u = sc if sc.startswith('http') else NOVA + ('' if sc.startswith('/') else '/downloads/') + sc
        c2, t2, js = pega_texto(u, 6_000_000)
        guarda(u, c2, t2, '')
        for m in re.findall(r'["\'`](/?[\w./-]*(?:arquivo|download|file|csv)[\w./?=&-]*)["\'`]', js or '', re.I)[:80]:
            D['links'].append(m)
        for m in re.findall(r'https?://[^\s"\'`<>()]+', js or '')[:200]:
            if re.search(r'transferegov|gestao\.gov|csv|zip|download|arquivo', m, re.I):
                D['links'].append(m)
        for m in re.findall(r'https?://[^\s"\'`<>()]+?\.(?:zip|csv)', js or ''):
            achados.add(m)
    for cand in ['/downloads/api/arquivos', '/downloads/arquivos', '/api/downloads', '/downloads/api/files', '/downloads/files', '/downloads/lista', '/downloads/api',
                 '/downloads/manifest.json', '/downloads/arquivos.json']:
        c3, t3, tx = pega_texto(NOVA + cand)
        guarda(NOVA + cand, c3, t3, tx if c3 == 200 else '')
    for cand in ['/discricionarias/openapi.json', '/discricionarias/docs/openapi.json', '/discricionarias/v3/api-docs', '/discricionarias/swagger.json', '/discricionarias/api-docs']:
        c4, t4, tx = pega_texto(NOVA + cand)
        if c4 == 200 and tx.strip().startswith('{'):
            try:
                spec = json.loads(tx)
                D['api'] = {'documento': NOVA + cand, 'caminhos': sorted(spec.get('paths', {}).keys())[:300],
                            'servidores': spec.get('servers', [])}
                break
            except ValueError:
                pass
        D['testados'].append({'url': NOVA + cand, 'http': c4, 'tipo': t4, 'inicio': (tx or '')[:200]})
    D['links'] = sorted(set(D['links']))[:300]
    D['arquivos_encontrados'] = sorted(achados)
    mapa = {}
    for u in sorted(achados):
        n = norm(u.rsplit('/', 1)[-1]).replace('-', '_')
        if 'PROGRAMA' in n and 'PROPOSTA' in n:
            mapa.setdefault('prog_prop', u)
        elif 'PROPOSTA' in n and not re.search(r'JUSTIFIC|HISTOR|ADITIVO', n):
            mapa.setdefault('proposta', u)
        elif 'PROGRAMA' in n:
            mapa.setdefault('programa', u)
    D['usados'] = mapa
    return mapa


FONTES = {}


def baixa(chave):
    """Baixa para um arquivo temporário (o de propostas é grande) e devolve o caminho."""
    nome = ARQ[chave]
    if LOCAL:
        return os.path.join(LOCAL, nome)
    cands = [u for u in [FONTES_MANUAIS.get(chave), FONTES.get(chave), DADOSGOV + nome, DADOSGOV + nome.replace('.csv.zip', '.zip'), BASE + nome] if u]
    erro = None
    for url in cands:
        DIAG['arquivos'].setdefault(chave, {})['url'] = url
        print('baixando', url, file=sys.stderr)
        fd, cam = tempfile.mkstemp(suffix='.zip')
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=900) as r, os.fdopen(fd, 'wb') as f:
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
            if not zipfile.is_zipfile(cam):
                raise ValueError('não é zip')
            erro = None
            break
        except Exception as e:  # tenta o próximo endereço
            erro = e
            DIAG['arquivos'][chave].setdefault('falhas', []).append('%s: %s' % (url, e))
    if erro:
        raise erro
    print('  ', os.path.getsize(cam) // (1 << 20), 'MB', file=sys.stderr)
    return cam


def abre_csv(cam, rotulo):
    """Abre o CSV de dentro do zip, descobre a codificação (UTF-8 ou Latin-1) e o separador; devolve (leitor, colunas)."""
    z = zipfile.ZipFile(cam)
    nome = next(n for n in z.namelist() if n.lower().endswith('.csv'))
    amostra = z.open(nome).read(400000)
    try:
        amostra.decode('utf-8')
        cod = 'utf-8-sig'
    except UnicodeDecodeError:
        cod = 'latin-1'
    primeira = amostra.split(b'\n', 1)[0].decode(cod, 'replace')
    sep = ';' if primeira.count(';') >= primeira.count(',') else ','
    leitor = csv.reader(io.TextIOWrapper(z.open(nome), encoding=cod, errors='replace', newline=''), delimiter=sep)
    cab = [norm(c).replace(' ', '_') for c in next(leitor)]
    DIAG['arquivos'].setdefault(rotulo, {}).update({'arquivo': nome, 'codificacao': cod, 'separador': sep, 'colunas': cab})
    return leitor, cab


def col(cab, *nomes):
    for n in nomes:
        if n in cab:
            return cab.index(n)
    return -1


def data(s):
    s = str(s or '').strip()
    m = re.match(r'(\d{4})-(\d{2})-(\d{2})', s)
    if m:
        return datetime.date(int(m[1]), int(m[2]), int(m[3]))
    m = re.match(r'(\d{2})/(\d{2})/(\d{4})', s)
    if m:
        return datetime.date(int(m[3]), int(m[2]), int(m[1]))
    return None


def br(d):
    return d.strftime('%d/%m/%Y') if d else ''


def valor(s):
    s = str(s or '').strip()
    if not s:
        return 0.0
    if ',' in s:
        s = s.replace('.', '').replace(',', '.')
    try:
        return float(s)
    except ValueError:
        return 0.0


def eh_osc(nat):
    return bool(re.search(r'SEM FINS|PRIVADA|SOCIEDADE CIVIL|\bOSC\b|ORGANIZAC|ENTIDADE|CONSORCIO PUBLICO E PRIVAD|TODAS|QUALQUER', norm(nat)))


def pega(linha, i):
    return linha[i].strip() if 0 <= i < len(linha) else ''


def main():
    os.makedirs(SAIDA, exist_ok=True)
    hoje = datetime.date.today()
    lim = hoje + datetime.timedelta(days=JANELA_FUTURA)

    # 1) programas
    if not LOCAL:
        try:
            FONTES.update(descobre_fontes())
        except Exception as e:  # noqa
            DIAG['avisos'].append('Descoberta da nova área de downloads falhou: %s' % e)
    try:
        leitor, cab = abre_csv(baixa('programa'), 'programa')
    except Exception as e:
        DIAG['avisos'].append('Não consegui baixar o arquivo de programas (%s). O TransfereGov desligou o repositório antigo em 31/08/2026; '
                              'veja "descoberta" neste diagnóstico e cole o endereço certo em FONTES_MANUAIS no script.' % e)
        with open(os.path.join(SAIDA, 'transferegov-diagnostico.json'), 'w', encoding='utf-8') as f:
            json.dump(DIAG, f, ensure_ascii=False, indent=1)
        alvo = os.path.join(SAIDA, 'transferegov-programas.json')
        if not os.path.exists(alvo):   # não apaga um arquivo bom de antes
            with open(alvo, 'w', encoding='utf-8') as f:
                json.dump({'gerado': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%MZ'), 'fonte': 'TransfereGov · dados abertos',
                           'avisos': DIAG['avisos'], 'programas': []}, f, ensure_ascii=False)
        print('sem arquivo de programas:', e)
        return
    I = {k: col(cab, *v) for k, v in {
        'id': ['ID_PROGRAMA'], 'cod': ['COD_PROGRAMA'], 'nome': ['NOME_PROGRAMA'], 'org': ['DESC_ORGAO_SUP_PROGRAMA', 'DESC_ORGAO_SUP'],
        'orgCod': ['COD_ORGAO_SUP_PROGRAMA', 'COD_ORGAO_SUP'], 'sit': ['SIT_PROGRAMA'], 'uf': ['UF_PROGRAMA'], 'nat': ['NATUREZA_JURIDICA_PROGRAMA'],
        'mod': ['MODALIDADE_PROGRAMA'], 'acao': ['ACAO_ORCAMENTARIA'], 'disp': ['DATA_DISPONIBILIZACAO'],
        'ip': ['DT_PROG_INI_RECEB_PROP'], 'fp': ['DT_PROG_FIM_RECEB_PROP'], 'ie': ['DT_PROG_INI_EMENDA_PAR'], 'fe': ['DT_PROG_FIM_EMENDA_PAR'],
        'ib': ['DT_PROG_INI_BENEF_ESP'], 'fb': ['DT_PROG_FIM_BENEF_ESP']}.items()}
    faltam = [k for k in ('id', 'cod', 'nome', 'ip', 'fp') if I[k] < 0]
    if faltam:
        DIAG['avisos'].append('Arquivo de programas sem as colunas: ' + ', '.join(faltam) + '. Veja "colunas" no diagnóstico.')
    janelas = [('voluntaria', 'ip', 'fp'), ('emenda', 'ie', 'fe'), ('especifico', 'ib', 'fb')]
    progs, lidos = {}, 0
    for p in leitor:
        lidos += 1
        if I['sit'] >= 0 and 'DISPONIBILIZADO' not in norm(pega(p, I['sit'])):
            continue
        jan = []
        for tipo, a, b in janelas:
            if I[a] < 0 or I[b] < 0:
                continue
            ini, fim = data(pega(p, I[a])), data(pega(p, I[b]))
            if ini and fim and fim >= hoje and ini <= lim:
                jan.append([tipo, br(ini), br(fim)])
        if not jan:
            continue
        pid = pega(p, I['id']) or pega(p, I['cod'])
        uf = pega(p, I['uf']).upper()
        g = progs.get(pid)
        if g:
            if re.fullmatch(r'[A-Z]{2}', uf) and uf not in g['ufs']:
                g['ufs'].append(uf)
            for j in jan:
                if j not in g['jan']:
                    g['jan'].append(j)
            continue
        nat = pega(p, I['nat'])
        progs[pid] = {'id': pid, 'cod': pega(p, I['cod']), 'nome': pega(p, I['nome']), 'orgao': pega(p, I['org']), 'mod': pega(p, I['mod']),
                      'nat': nat, 'osc': eh_osc(nat), 'acao': pega(p, I['acao']), 'disp': br(data(pega(p, I['disp']))),
                      'ufs': [uf] if re.fullmatch(r'[A-Z]{2}', uf) else [], 'jan': jan,
                      'qtd': 0, 'porUf': {}, 'oscProp': 0, 'vals': [], 'props': []}
    DIAG['programas'] = {'linhas_lidas': lidos, 'abertos_ou_previstos': len(progs), 'abertos_a_osc': sum(1 for g in progs.values() if g['osc'])}
    print('programas: %d linhas, %d abertos ou previstos (%d a OSC)' % (lidos, len(progs), DIAG['programas']['abertos_a_osc']), file=sys.stderr)

    # 2) propostas de cada programa aberto
    try:
        leitor, cab = abre_csv(baixa('prog_prop'), 'programa_proposta')
        ip, ipr = col(cab, 'ID_PROGRAMA'), col(cab, 'ID_PROPOSTA')
        if ip < 0 or ipr < 0:
            raise ValueError('colunas ID_PROGRAMA/ID_PROPOSTA não encontradas no arquivo programa_proposta')
        de = {}
        for r in leitor:
            g = pega(r, ip)
            if g in progs:
                de.setdefault(pega(r, ipr), []).append(g)
        DIAG['programa_proposta'] = {'propostas_ligadas_a_programas_abertos': len(de)}
        leitor, cab = abre_csv(baixa('proposta'), 'proposta')
        P = {k: col(cab, *v) for k, v in {
            'id': ['ID_PROPOSTA'], 'uf': ['UF_PROPONENTE'], 'mun': ['MUNIC_PROPONENTE'], 'nat': ['NATUREZA_JURIDICA'], 'nome': ['NM_PROPONENTE'],
            'sit': ['SIT_PROPOSTA'], 'vg': ['VL_GLOBAL_PROP'], 'vr': ['VL_REPASSE_PROP'], 'dia': ['DIA_PROP', 'DIA_PROPOSTA', 'DATA_PROPOSTA'],
            'obj': ['OBJETO_PROPOSTA'], 'mod': ['MODALIDADE']}.items()}
        if P['id'] < 0:
            raise ValueError('coluna ID_PROPOSTA não encontrada no arquivo de propostas')
        n = 0
        for r in leitor:
            gs = de.get(pega(r, P['id']))
            if not gs:
                continue
            n += 1
            uf, nat, v = pega(r, P['uf']).upper(), pega(r, P['nat']), valor(pega(r, P['vg'])) or valor(pega(r, P['vr']))
            d = data(pega(r, P['dia']))
            item = [pega(r, P['nome']), uf, pega(r, P['mun']), round(v, 2), pega(r, P['sit']), br(d), 1 if eh_osc(nat) and not re.search(r'PUBLICA|MUNICIP|ESTAD', norm(nat)) else 0,
                    re.sub(r'\s+', ' ', pega(r, P['obj']))[:180], pega(r, P['id'])]   # id da proposta: para abrir a proposta direto no TransfereGov
            for g in gs:
                pg = progs[g]
                pg['qtd'] += 1
                pg['porUf'][uf] = pg['porUf'].get(uf, 0) + 1
                pg['oscProp'] += item[6]
                if v > 0:
                    pg['vals'].append(v)
                pg['props'].append((d or datetime.date(1900, 1, 1), item))
        DIAG['proposta'] = {'propostas_encontradas': n}
    except Exception as e:  # sem as propostas, os programas continuam valendo
        DIAG['avisos'].append('Propostas não lidas: %s' % e)
        print('propostas não lidas:', e, file=sys.stderr)

    saida = []
    for g in progs.values():
        g['props'].sort(key=lambda t: t[0], reverse=True)
        vals = g.pop('vals')
        g['mediana'] = round(statistics.median(vals), 2) if vals else 0
        g['soma'] = round(sum(vals), 2)
        g['props'] = [it for _, it in g['props'][:MAX_PROPS]]
        g['ufs'].sort()
        g['jan'].sort(key=lambda j: j[2][6:] + j[2][3:5] + j[2][:2])
        saida.append(g)
    saida.sort(key=lambda g: min(j[2][6:] + j[2][3:5] + j[2][:2] for j in g['jan']))
    gerado = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%MZ')
    with open(os.path.join(SAIDA, 'transferegov-programas.json'), 'w', encoding='utf-8') as f:
        json.dump({'gerado': gerado, 'fonte': 'TransfereGov · dados abertos (repositorio.dados.gov.br/seges/detru)', 'avisos': DIAG['avisos'],
                   'campos_props': ['proponente', 'uf', 'municipio', 'valor', 'situacao', 'data', 'osc', 'objeto', 'id_proposta'], 'programas': saida},
                  f, ensure_ascii=False, separators=(',', ':'))
    DIAG['gerado'] = gerado
    with open(os.path.join(SAIDA, 'transferegov-diagnostico.json'), 'w', encoding='utf-8') as f:
        json.dump(DIAG, f, ensure_ascii=False, indent=1)
    print('gravado: %d programas · avisos: %s' % (len(saida), '; '.join(DIAG['avisos']) or 'nenhum'))


if __name__ == '__main__':
    main()
