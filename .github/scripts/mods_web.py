# Añade solos al catálogo del launcher (motores.json) los mods nuevos de la web de mods que se pueden poner.
# Lo ejecuta .github/workflows/mods-web.yml una vez al día (o a mano), y también la tarea diaria del PC del creador
# (herramientas/mods_web_pc.py). No abre ni ejecuta nada de los mods: solo lee sus .zip para saber dónde va cada
# archivo y qué necesita.
#
# Para cada mod nuevo de la web (por apartado):
#   1. Busca en su página el repositorio de GitHub del autor (si no tiene, se salta: la descarga de la web no se toca).
#   2. Coge su última release (.zip, .asi, .dll o .luau). Se salta si trae un .exe/instalador o archivos que
#      chocan con otros mods (dxgi.dll, d3d12.dll, xinput...).
#   3. Mira en los .asi/.dll si son de VISE (exportan vise_plugin_init) o de ViceHook (lo importan) y los coloca
#      como los espera el launcher (bin/plugins, bin/scripts o mods/), con "requiere" para que se activen solos.
#   4. Sube el .zip a la release "motores" y lo añade a motores.json con nombre, descripción, apartado y foto.
# Los añadidos por aquí se rehacen cuando el autor saca versión nueva. Lo revisado queda en mods-web.json.
# --prueba: lo mira todo pero no sube ni guarda nada.
import struct
import urllib.parse
import hashlib, html, io, json, os, re, subprocess, sys, time, urllib.error, urllib.request, zipfile
from datetime import datetime, timezone

WEB = 'https://gta6-mods.fr/es/'
REPO = os.environ.get('GITHUB_REPOSITORY', 'proyecto-Vice/vice-descargas-2')
UA = 'ProyectoVice-catalogo/1.0 (+https://github.com/' + REPO + ')'
TOKEN = os.environ.get('GH_TOKEN', '')
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ESTADO = os.path.join(RAIZ, 'mods-web.json')
MOTORES = os.path.join(RAIZ, 'motores.json')
PRUEBA = '--prueba' in sys.argv
APARTADOS = {'herramientas': 'Herramientas', 'jugador': 'Jugador', 'guiones': 'Scripts', 'graficos': 'Gráficos',
             'mapas': 'Mapas', 'vehiculos': 'Vehículos', 'armas': 'Armas', 'pinturas': 'Pinturas', 'diversos': 'Varios'}
CARGADORES = re.compile(r'(^|/)(vise_core|xinput1_[34]|xinput9_1_0|ViceHook|dinput8|dxgi|d3d12|d3d11|version|winmm|dsound)\.dll$', re.I)
MAX = 150 * 1024 * 1024


def say(*a):
    print(' '.join(str(x) for x in a), flush=True)


def ahora():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def get(url, api=False, raw=False, tries=3):
    h = {'User-Agent': UA}
    if api:
        h['Accept'] = 'application/vnd.github+json'
        if TOKEN: h['Authorization'] = 'Bearer ' + TOKEN
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60) as r:
                b = r.read(MAX + 1)
                if len(b) > MAX: raise Exception('demasiado grande')
                return b if raw else b.decode('utf-8', 'replace')
        except urllib.error.HTTPError as e:
            if e.code in (404, 410, 451): return None
            if i == tries - 1: raise
            time.sleep(10 * (i + 1))
        except Exception:
            if i == tries - 1: raise
            time.sleep(10 * (i + 1))


def web(url):
    time.sleep(2)  # sin prisas con la web
    return get(url)


def tarjetas(slug, base=None, carpeta='categoria'):
    # Mods de un apartado: [(url, titulo, foto)], todas sus páginas.
    base = base or WEB
    pat = r'<a href="(' + re.escape(base) + r'[a-z0-9\-]+/)">\s*<img alt="([^"]*)"[^>]*?data-src="([^"]+)"'
    out, vistos, p = [], set(), 1
    while p <= 40:
        # (14-dic) la web pasó de list/change-page/p/N/ a page/N/ (rel="next"); se aceptan las dos
        t = web(base + carpeta + '/' + slug + '/' + ('' if p == 1 else 'page/%d/' % p))
        if not t and p > 1: t = web(base + carpeta + '/' + slug + '/list/change-page/p/%d/' % p)
        if not t: break
        nuevos = 0
        for m in re.finditer(pat, t):
            url, tit, img = m.group(1), html.unescape(m.group(2)).strip(), m.group(3)
            if url in vistos: continue
            vistos.add(url); nuevos += 1
            out.append((url, tit, re.sub(r'-\d+x\d+(\.\w+)$', r'\1', img)))
        # (20-dic) Un apartado que sale vacío a la primera (Armas dio 0 una pasada: la web falló) se reintenta.
        if nuevos == 0 and p == 1 and not out and not getattr(tarjetas, '_otra', False):
            tarjetas._otra = True
            try:
                time.sleep(15); return tarjetas(slug, base, carpeta)
            finally: tarjetas._otra = False
        if nuevos == 0 or (('change-page/p/%d/' % (p + 1)) not in t and ('/page/%d/' % (p + 1)) not in t): break
        p += 1
    return out


MUESTRA = [False]
FECHA = ['']
def fecha_de(t):
    m = re.search(r'gta6-simple-date"[^>]*data-date="(\d{4}-\d\d-\d\d)"', t or '')
    return (m.group(1) + 'T12:00:00Z') if m else ''
def pagina(url):
    t = web(url) or ''
    FECHA[0] = fecha_de(t)
    # (14-dic) Paginas de muestra de la web (contenido ficticio, «no se ofrece ningún archivo»): salen igual, marcadas.
    MUESTRA[0] = bool(re.search(r'no se ofrece ning[uú]n archivo|contenido ficticio|aucun fichier|contenu fictif', t, re.I))
    # (22-dic) «Repositorio de Github por X»: la pagina no enlaza el repo, pero dice de quien es
    m = re.search(r'ositorio de Git[Hh]ub por\s*(?:<[^>]+>\s*)*([A-Za-z0-9-]{1,39})\s*<', t) or re.search(r'[Dd][ée]p[ôo]t Git[Hh]ub (?:par|de)\s*(?:<[^>]+>\s*)*([A-Za-z0-9-]{1,39})\s*<', t)
    AUTOR[0] = m.group(1) if m else ''
    reps = {}
    for m in re.finditer(r'github\.com/([A-Za-z0-9\-_.]+)/([A-Za-z0-9\-_.]+?)(?:\.git)?(?=[/#"&?\s<)]|$)', t):
        o, r = m.group(1), m.group(2)
        if o.lower() in ('sponsors', 'orgs', 'topics', 'features', 'settings', 'login', 'apps', 'user-attachments', 'collections', 'marketplace'): continue
        k = (o + '/' + r).lower().rstrip('.')
        reps[k] = reps.get(k, 0) + 1
    desc = ''
    m = re.search(r'data-cdt-field="description"[^>]*>(.*?)</div>', t, re.S)
    if m:
        for p in re.findall(r'<p[^>]*>(.*?)</p>', m.group(1), re.S):
            s = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', '', p))).strip()
            if len(s) > 25: desc = s; break
    return reps, desc


def buscar_repo(tit):
    """Repos de GitHub que se llaman como el mod (p. ej. «Taxi Leonida» -> v3ry/taxi-leonida) y dicen ser para el juego.
    Solo se acepta si el nombre del repo coincide con el del mod y su descripción o temas hablan de GTA VI / VISE / Leonida."""
    n = norm(tit)
    if len(n) < 5: return []
    time.sleep(2.5)  # la búsqueda de GitHub deja 30 por minuto
    try:
        r = get('https://api.github.com/search/repositories?q=' + urllib.parse.quote(tit + ' in:name') + '&per_page=10', api=True)
        items = json.loads(r or '{}').get('items', [])
    except Exception:
        return []
    out = []
    for it in items:
        rn = norm(it.get('name', ''))
        if not rn or not (rn == n or (len(rn) >= 6 and (rn in n or n in rn))): continue
        txt = ((it.get('description') or '') + ' ' + ' '.join(it.get('topics') or [])).lower()
        if not re.search(r'gta ?(vi|6)|vise|leonida|vice ?city|larp|vodka|viper', txt): continue
        if it.get('fork') or it.get('archived'): continue
        out.append((it['full_name'], 1000))
        say('  ' + tit + ': GitHub encontrado por el nombre: ' + it['full_name'])
    return out


AUTOR = ['']


def repo_de_autor(autor, tit):
    """El repo del mod entre los de su autor (el que dice la pagina): el que se llama como el mod. «Vice Unbound – Removes
    the altitude ceiling» de paulohenriquekavasouza -> paulohenriquekavasouza/viceunbound."""
    if not autor: return []
    try: items = json.loads(get('https://api.github.com/users/%s/repos?per_page=100&sort=updated' % autor, api=True) or '[]')
    except Exception: return []
    n = norm(tit); corto = norm(re.split(r'\s[–—|:-]\s|[(\[]', tit)[0]); out = []
    for it in items:
        rn = norm(it.get('name', ''))
        if it.get('fork') or len(rn) < 4: continue
        nota = 3 if rn in (n, corto) else 2 if len(rn) >= 6 and n.startswith(rn) else 1 if len(rn) >= 6 and len(corto) >= 6 and (corto in rn or rn in n) else 0
        if nota: out.append((nota, it['full_name']))
    if not out: return []
    out.sort(key=lambda x: -x[0])
    if len(out) > 1 and out[0][0] == out[1][0] and out[0][0] < 3: return []  # varios igual de parecidos: no se adivina
    say('  ' + tit + ': GitHub encontrado por su autor: ' + out[0][1])
    return [(out[0][1], 1000)]


# ---- (22-dic) ¿El mod de ViceHook va tambien con VISE? VISE trae su propio ViceHook.dll y carga esos .asi desde plugins/
# (docs/compat-layer.md de VISE). Va si todo lo que importa de ViceHook.dll esta en el de VISE. En la ficha: "conVise".
def pe_nombres(b, dll=None):
    # dll=None: lo que exporta; dll='vicehook.dll': lo que importa de ella (None si no la importa)
    p = struct.unpack_from('<I', b, 60)[0]; n, o = struct.unpack_from('<H', b, p + 6)[0], struct.unpack_from('<H', b, p + 20)[0]
    dd = p + 24 + 112; S = [struct.unpack_from('<IIII', b, p + 24 + o + 40 * i + 8) for i in range(n)]
    def off(r):
        for vs, va, rs, ro in S:
            if va <= r < va + max(vs, rs): return r - va + ro
        raise ValueError('rva')
    def s(r): i = off(r); return b[i:b.index(0, i)].decode('latin-1')
    if dll is None:
        r = struct.unpack_from('<I', b, dd)[0]
        if not r: return set()
        e = off(r); c, a = struct.unpack_from('<I', b, e + 24)[0], off(struct.unpack_from('<I', b, e + 32)[0])
        return {s(struct.unpack_from('<I', b, a + 4 * i)[0]) for i in range(c)}
    r = struct.unpack_from('<I', b, dd + 8)[0]
    if not r: return None
    i = off(r)
    while True:
        oft, _, _, nm, ft = struct.unpack_from('<5I', b, i); i += 20
        if not nm: return None
        if s(nm).lower() != dll: continue
        l, k = set(), off(oft or ft)
        while True:
            v = struct.unpack_from('<Q', b, k)[0]; k += 8
            if not v: return l
            l.add('#' if v >> 63 else s((v & 0x7fffffff) + 2))


VISE_EXP = [None]


def con_vise(zb, req, mods):
    if 'kerosene' not in req or 'vise' in req or 'vicemenu' in req: return False
    try:
        if VISE_EXP[0] is None:
            v = next(m for m in mods if m['id'] == 'vise'); z = zipfile.ZipFile(io.BytesIO(get(v['url'], raw=True)))
            VISE_EXP[0] = pe_nombres(z.read(next(n for n in z.namelist() if n.lower().endswith('vicehook.dll'))))
        z = zipfile.ZipFile(io.BytesIO(zb)); alguno = False
        for n in z.namelist():
            if not re.search(r'\.(asi|dll)$', n, re.I): continue
            b = z.read(n)
            if b'vicehook.dll' not in b.lower(): continue
            i = pe_nombres(b, 'vicehook.dll')
            if not re.fullmatch(r'mods/[^/]+\.asi', n, re.I) or not i or not i <= VISE_EXP[0]: return False
            alguno = True
        return alguno
    except Exception as e: say('! con VISE', e); return False


FORGE = re.compile(r'https://((?!github\.com)[a-z0-9.-]+\.[a-z]{2,})/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)')


def release_forge(host, repo):
    """(16-dic) Motores en un Forgejo/Gitea (larp-more-better en git.gtahub.st): su API /api/v1 y el SHA-256 del zip
    sacado de su lista SHA256SUMS de la misma release (no dan «digest» como GitHub)."""
    rs = get('https://%s/api/v1/repos/%s/releases?limit=10' % (host, repo))
    if not rs: return None, None
    for r in json.loads(rs):
        if r.get('draft'): continue  # (21-dic) tambien las pre-releases, como en GitHub
        assets = r.get('assets', [])
        bueno = [a for a in assets if a['name'].lower().endswith('.zip') and not re.search(r'source|src|linux|mac|debug|symbols|pdb|shaders|dropin|delta', a['name'], re.I)]
        if not bueno: continue
        bueno.sort(key=lambda a: (0 if re.search(r'universal|win|x64', a['name'], re.I) else 1, -a['size']))
        a = dict(bueno[0]); a.setdefault('browser_download_url', a.get('browser_download_url'))
        sums = next((x for x in assets if re.search(r'sha256sums', x['name'], re.I) and 'shaders' not in x['name'].lower()), None)
        if sums:
            txt = get(sums['browser_download_url']) or ''
            m = re.search(r'(?im)^([0-9a-f]{64})\s+\*?' + re.escape(a['name']) + r'\s*$', txt)
            if m: a['digest'] = 'sha256:' + m.group(1)
        return r, a
    return None, None


def ver_clave(t):
    """Para ordenar versiones: 0.9.0 > 0.9.0-rc.4 > 0.8.1 (como el launcher)."""
    core, _, pre = (t or '').strip().lstrip('vV').partition('-')
    nums = [int(x) for x in re.findall(r'\d+', core)][:4]
    return (nums + [0] * (4 - len(nums)), 0 if pre else 1, [int(x) for x in re.findall(r'\d+', pre)])  # pre.4.1 > pre.4


def forja_autor(host, repo, estables=False, hasta=None):
    """(25-dic) La versión más nueva de una fork de un Forgejo/Gitea (GTA Hub), sin bajarla ni subirla: sus enlaces (el .zip entero o
    sus trozos .001, .002...) y el SHA-256 del .zip entero. El launcher la baja de allí y la comprueba (campo «autor»)."""
    mejor = None
    for r in json.loads(get('https://%s/api/v1/repos/%s/releases?limit=20' % (host, repo)) or '[]'):
        tag = r.get('tag_name') or ''
        if r.get('draft') or not re.fullmatch(r'[A-Za-z0-9._+-]{1,40}', tag): continue
        if estables and r.get('prerelease'): continue  # auto.soloEstables: sin versiones de prueba
        # (27-dic) vodka-continued-1.0.2 -> 1.0.2 (solo el nombre de la fork: native-renderer-test-3 no es la version 3)
        tag = re.sub(r'(?i)^' + re.escape(repo.split('/')[-1]) + r'-(?=v?\d)', '', tag)
        if not re.match(r'[vV]?\d', tag) or (hasta and ver_clave(tag) > ver_clave(hasta)): continue  # auto.hasta: las de despues no van con el launcher
        if mejor and ver_clave(tag) <= ver_clave(mejor['version']): continue
        zips, sumas, propias = {}, None, {}
        for a in r.get('assets') or []:
            n, u = a.get('name') or '', a.get('browser_download_url') or ''
            if not u.lower().startswith('https://' + host.lower() + '/') or '|' in u: continue  # solo de esa misma página
            if re.search(r'sha256sums', n, re.I) and 'shaders' not in n.lower(): sumas = u; continue
            if n.lower().endswith('.sha256'): propias[n[:-7]] = u; continue
            t = re.fullmatch(r'(.+\.zip)\.(\d{3})', n, re.I)
            base = t.group(1) if t else n
            if not base.lower().endswith('.zip') or re.search(r'dropin|delta|patch|source|src|linux|mac|debug|symbols|pdb|shaders', base, re.I): continue
            zips.setdefault(base, {})[int(t.group(2)) if t else 0] = (u, int(a.get('size') or 0))
        buenos = [k for k, v in zips.items() if (sumas or k in propias) and (0 in v or max(v) == len(v))]
        if not buenos: continue
        peso = lambda k: zips[k][0][1] if 0 in zips[k] else sum(x[1] for x in zips[k].values())
        k = sorted(buenos, key=lambda k: (0 if re.search(r'universal|win|x64', k, re.I) else 1, -peso(k)))[0]
        txt = get(propias.get(k) or sumas) or ''
        m = re.search(r'(?im)^([0-9a-f]{64})[ \t]+\*?(?:\./)?' + re.escape(k) + r'[ \t]*\r?$', txt) or (k in propias and re.search(r'(?i)\b([0-9a-f]{64})\b', txt))
        if not m: continue
        v = zips[k]
        mejor = {'version': tag, 'urls': [v[0][0]] if 0 in v else [v[i][0] for i in sorted(v)], 'sha': m.group(1).lower(), 'tam': peso(k)}
    return mejor


def forja_vale(n, exe, nativo=None):
    """(27-dic) Baja la version y mira que traiga el motor (larp.exe o su exe), como hara el launcher. MORE BETTER 0.9.0 ya no lo trae."""
    data = b''.join(urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': UA}), timeout=300).read() for u in n['urls'])
    if hashlib.sha256(data).hexdigest() != n['sha']: raise Exception('el SHA-256 no coincide')
    ns = [x.replace('\\', '/') for x in zipfile.ZipFile(io.BytesIO(data)).namelist() if not x.endswith('/')]
    tops = {x.split('/')[0] for x in ns}
    if len(tops) == 1 and all('/' in x for x in ns): ns = [x.split('/', 1)[1] for x in ns]
    ns = {x.lower() for x in ns}
    if nativo: return {nativo.lower(), 'tools/larp-convert.exe'} <= ns  # (27-dic) «nativo»: su launcher fabrica el motor en el PC del jugador
    return bool(ns & {'larp.exe', 'bin/larp.exe', (exe or 'larp.exe').lower()})


def forja_pon(b, a, n, pedida):
    """Apunta en la fork la versión de su página si es más nueva, si su autor la ha rehecho o si se pide en el Admin."""
    v = b.get('autor') or {}
    if not n or not (ver_clave(n['version']) > ver_clave(a.get('version')) or (v.get('version') == n['version'] and v != n) or (pedida and v != n)): return False
    if not forja_vale(n, b.get('exeOriginal'), b.get('launcherExe') if b.get('nativo') else None):
        say('! No se pone', b.get('nombre'), n['version'] + ': no trae el motor'); return False
    if a.get('version') and b.get('descripcion'):
        b['descripcion'] = b['descripcion'].replace(a['version'].lstrip('vV'), n['version'].lstrip('vV'))
    a['version'] = n['version']; b['autor'] = n; b['fecha'] = ahora()
    return True


def licencia_forge(host, repo):
    info = json.loads(get('https://%s/api/v1/repos/%s' % (host, repo)) or '{}')
    rama = info.get('default_branch') or 'main'
    for f in ('LICENSE', 'LICENSE.txt', 'LICENSE.md', 'COPYING'):
        t = get('https://%s/%s/raw/branch/%s/%s' % (host, repo, rama, f)) or ''
        if 'GNU GENERAL PUBLIC LICENSE' in t and 'Version 3' in t: return 'GPL-3.0'
        if 'GNU GENERAL PUBLIC LICENSE' in t: return 'GPL-2.0'
        if 'MIT License' in t or 'Permission is hereby granted, free of charge' in t: return 'MIT'
        if 'Apache License' in t: return 'Apache-2.0'
    return ''


def repo_estado(repo):
    """(20-dic) None si el repositorio sigue abierto; «borrado» si ya no existe; «archivado» si su autor lo cerró."""
    try:
        if repo.count('/') >= 2:  # Forgejo/Gitea
            h, r = repo.split('/', 1)
            txt = get('https://%s/api/v1/repos/%s' % (h, r))
        else:
            txt = get('https://api.github.com/repos/' + repo, api=True)
    except Exception:
        return None  # la web no responde: no se sabe, no se marca nada
    if txt is None: return 'borrado'
    try: return 'archivado' if json.loads(txt).get('archived') else None
    except Exception: return None


PALABRAS_NO = {'mod', 'mods', 'the', 'for', 'and', 'gta', 'gta6', 'vi', 'vise', 'larp', 'with', 'your', 'menu', 'v1', 'v2'}


def por_nombre(bueno, tit):
    # (22-dic) Un repo con varios mods en la misma release (LoronsoDev: ImmersiveLights, RadioVolume, AutoIndicators...):
    # el archivo cuyo nombre lleva más palabras del título del mod. Sin ninguna, None (se elige como siempre).
    if not tit or len(bueno) < 2: return None
    pals = [w for w in re.findall(r'[a-z0-9]+', tit.lower()) if len(w) >= 3 and w not in PALABRAS_NO]
    if not pals: return None
    nota = lambda a: sum(1 for w in pals if w in re.sub(r'[^a-z0-9]', '', a['name'].lower()))
    mejor = max(bueno, key=lambda a: (nota(a), -a['size']))
    return mejor if nota(mejor) > 0 else None


def release(repo, tit=None):
    if repo.count('/') >= 2:  # host/dueño/repo: un Forgejo/Gitea
        h, r = repo.split('/', 1)
        # (22-dic) larp-more-better: en su Forgejo el .zip entero va partido (.zip.001...) y solo queda suelto el «dropin»
        # (lo que cambia desde la anterior). Su copia en GitHub trae el .zip entero con su SHA-256: primero esa.
        try:
            rg, ag = release(r)
            if ag and ag['name'].lower().endswith('.zip') and ag.get('digest'): return rg, ag
        except Exception: pass
        return release_forge(h, r)
    rs = get('https://api.github.com/repos/%s/releases?per_page=10' % repo, api=True)
    if not rs: return None, None
    for r in json.loads(rs):
        if r.get('draft'): continue
        bueno = [a for a in r.get('assets', []) if a['name'].lower().endswith(('.zip', '.asi', '.dll', '.luau'))
                 and not re.search(r'source|src|linux|mac|debug|symbols|pdb|dropin|delta', a['name'], re.I)]
        if bueno:
            bueno.sort(key=lambda a: (0 if re.search(r'win|x64', a['name'], re.I) else 1, a['size']))
            return r, (por_nombre(bueno, tit) or bueno[0])
    return None, None


def necesita(b):
    t = b.decode('latin-1')
    if 'vise_plugin_init' in t: return 'vise'
    if 'vicehook.dll' in t.lower(): return 'kerosene'
    return None


def preparar(nombre, b, extras=()):
    # -> (zip en el orden del launcher, requiere[], motivo si no se puede)
    z = None
    if nombre.lower().endswith('.zip'):
        try: z = zipfile.ZipFile(io.BytesIO(b))
        except Exception: return None, None, 'zip roto'
        files = [(i.filename.replace('\\', '/'), i) for i in z.infolist() if not i.is_dir()]
    else:
        files = [(nombre, None)]
    leer0 = (lambda i: z.read(i)) if z else (lambda i: b)
    # (15-dic) .asi/.dll sueltos de la misma release (p. ej. ViceJobs: el script en un .zip y su ViceJobsBank.asi aparte)
    tops = set(n.split('/')[0] for n, _ in files if '/' in n)
    pre0 = (tops.pop() + '/') if len(tops) == 1 and all('/' in n for n, _ in files) else ''
    if pre0.lower() in ('scripts/', 'plugins/', 'mods/', 'bin/'): pre0 = ''
    for en, eb in extras: files.append((pre0 + en, ('extra', eb)))
    leer = lambda i: i[1] if isinstance(i, tuple) and i and i[0] == 'extra' else leer0(i)
    nombres = [n for n, _ in files]
    # (21-dic) Si trae el plugin listo (.asi, .luau o .dll de VISE), se pone normal y los programas que trae al lado
    # (herramientas de ajustes, instaladores opcionales) se dejan fuera: antes el mod entero quedaba «con instalador».
    progs = re.compile(r'\.(exe|msi|bat|cmd|ps1)$', re.I)
    if any(progs.search(n) for n in nombres) and not any(re.search(r'\.(scr|vbs)$', n, re.I) for n in nombres):
        def es_plug(n, i):
            if re.search(r'\.(asi|luau)$', n, re.I): return True
            if n.lower().endswith('.dll'):
                try: return necesita(leer(i)) == 'vise'
                except Exception: return False
            return False
        if any(es_plug(n, i) for n, i in files) and not any(re.search(r'(^|/)vodka\.exe$|(^|/)larp\.exe$', n, re.I) for n in nombres):
            files = [(n, i) for n, i in files if not progs.search(n)]
            nombres = [n for n, _ in files]
    if any(re.search(r'\.(exe|msi|bat|cmd|ps1|vbs|scr)$', n, re.I) for n in nombres):
        # (14-dic) Con instalador: se pone entero en instaladores/<carpeta> del motor; el launcher NO lo ejecuta: al
        # activarlo avisa y abre su carpeta con el instalador marcado para que cada uno lo pase si se fía.
        if any(re.search(r'\.(scr|vbs)$', n, re.I) for n in nombres): return None, None, 'trae programas raros (.scr/.vbs)'
        if not z: return None, None, 'es un programa suelto'
        base = re.sub(r'[^A-Za-z0-9_-]+', '-', os.path.splitext(nombre)[0])[:40].strip('-') or 'mod'
        pre = os.path.commonprefix(nombres); pre = pre[:pre.rfind('/') + 1] if '/' in pre else ''
        inst = sorted([n[len(pre):] for n in nombres if re.search(r'\.(exe|msi|bat|cmd|ps1)$', n, re.I)],
                      key=lambda n: (0 if re.search(r'setup|install', n, re.I) else 1, n.count('/'), 0 if n.lower().endswith(('.cmd', '.bat', '.exe')) else 1))
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as o:
            for n, i in files:
                r = n[len(pre):]
                if not r or r.startswith('/') or '..' in r.split('/'): continue
                o.writestr('instaladores/' + base + '/' + r, leer(i))
        return out.getvalue(), [], {'instalador': 'instaladores/' + base + '/' + inst[0]}
    if any(CARGADORES.search(n) for n in nombres):
        return None, None, 'trae un cargador que choca con otros mods'
    if any(re.search(r'\.(rpf|pak|ucas|utoc)$', n, re.I) for n in nombres):
        return None, None, 'trae archivos de datos del juego'
    utiles = [(n, i) for n, i in files if re.search(r'\.(asi|dll|luau|lua|ini|json|txt|cfg|toml|png|jpg|webp|wav|ogg|mp3)$', n, re.I)]
    codigo = [(n, i) for n, i in utiles if re.search(r'\.(asi|dll|luau|lua)$', n, re.I)]
    if not codigo: return None, None, 'no trae ningún .asi, .dll ni script'
    pre = os.path.commonprefix([n for n, _ in utiles])
    pre = pre[:pre.rfind('/') + 1] if '/' in pre else ''
    req = set(); suelto = False
    for n, i in codigo:
        if n.lower().endswith('.luau'): req.add('vise')
        elif n.lower().endswith('.lua'): req.add('vicemenu')  # (15-dic) mods Lua de ViceHook (ViceMenu)
        else:
            r = necesita(leer(i))
            if r: req.add(r)
            elif n.lower().endswith('.asi') and not any(x.lower().endswith('.lua') for x, _ in codigo): suelto = True
    # .asi suelto: lo carga ViceHook (viene con Kerosene)... salvo que el mod sea de VISE (trae .luau o un plugin de VISE):
    # entonces va en plugins/ y VISE lo carga tambien (Kerosene y VISE no pueden ir juntos).
    if suelto and 'vise' not in req: req.add('kerosene')
    rel = [(n[len(pre):], i) for n, i in utiles]
    layout = any(n.lower().startswith(('bin/', 'mods/')) for n, _ in rel)
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as o:
        for n, i in rel:
            if not n or n.startswith('/') or '..' in n.split('/'): continue
            low = n.lower()
            if layout: dest = n
            elif 'vise' in req:
                dest = 'bin/' + n if low.startswith(('plugins/', 'scripts/')) else ('bin/scripts/' + n if low.endswith('.luau') else 'bin/plugins/' + n)
            else: dest = 'mods/' + n
            o.writestr(dest, leer(i))
    return out.getvalue(), sorted(req), None


def subir(nombre, b):
    if PRUEBA: return 'https://prueba/' + nombre
    p = os.path.join(os.environ.get('RUNNER_TEMP') or os.environ.get('TEMP') or '/tmp', nombre)
    open(p, 'wb').write(b)
    try: r = subprocess.run(['gh', 'release', 'upload', 'motores', p, '-R', REPO, '--clobber'], capture_output=True, text=True)
    finally:
        try: os.remove(p)  # (14-dic) en el PC de quien lo pasa no se queda nada: subido y borrado
        except OSError: pass
    if r.returncode != 0: raise Exception('no se pudo subir ' + nombre + ': ' + r.stderr.strip())
    return 'https://github.com/%s/releases/download/motores/%s' % (REPO, nombre)


def idde(s):
    s = re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')
    return (s[:40].strip('-') or 'mod') + '-web'


VISTOS, CATS_VISTAS = {}, set()
FR = None  # (21-dic) la web principal (en francés) tiene más mods que la española
FR_SLUG = {'herramientas': 'outils', 'jugador': 'joueur', 'guiones': 'scripts', 'graficos': 'graphiques', 'mapas': 'maps',
           'vehiculos': 'vehicules', 'armas': 'armes', 'pinturas': 'peintures', 'diversos': 'divers'}
PW_CATS = {'fixes': 'Arreglos', 'fun': 'Diversión', 'graphics': 'Gráficos', 'hooks': 'Hooks', 'menus': 'Menús',
           'multiplayer': 'Multijugador', 'other': 'Otros', 'launchers': 'Lanzadores'}


def mods_web(mj, estado, tope=400):
    # (14-dic) Los que no se pueden poner solos (solo se bajan desde la web, traen instaladores o ReShade...) salen
    # igual en el launcher, en su apartado, con un botón «Ver en la web»: cada uno se lo baja desde su página.
    # Nada se baja ni se sube aquí. Van en motores.json["modsWeb"] (los launchers viejos y el Admin no lo leen).
    if '--max' in sys.argv:
        try: tope = int(sys.argv[sys.argv.index('--max') + 1])
        except Exception: pass
    # (20-dic) Antes: 100 en total por orden de llegada (Scripts se llevaba 50 y lo nuevo de Armas o Pinturas no entraba)
    # y las páginas que la web ya quitó se quedaban. Ahora: hasta «tope» por apartado, los más nuevos primero, sin lo
    # que ya no está en su apartado de la web, y también los de PortWatch Mods que no se pueden poner solos.
    l, ids = [], set()
    for url, st in estado['mods'].items():
        pw = url.startswith(PW_MODS + '/mods/')
        if st.get('estado') != 'no se puede' or not st.get('categoria') or not (url.startswith(WEB) or (FR and url.startswith(FR)) or pw): continue
        if not pw and st['categoria'] in CATS_VISTAS and url not in VISTOS: continue  # la web ya no lo tiene
        if pw and st.get('motivo') == 'sin release descargable' and not st.get('repo'): continue
        mid = re.sub(r'-web$', '', idde(st.get('titulo') or 'mod'))[:34].rstrip('-') + '-pag'
        while mid in ids: mid += '2'
        ids.add(mid)
        d = (st.get('desc') or '').strip()
        d = (d[:260].rstrip() + ('…' if len(d) > 260 else '')) if d else 'Mod de la web de mods.'
        e = {'id': mid, 'nombre': (st.get('titulo') or mid)[:60], 'descripcion': d, 'categoria': st['categoria'], 'pagina': url}
        if st.get('foto', '').startswith('https://'): e['foto'] = st['foto']
        if st.get('motivo'): e['motivo'] = st['motivo']
        if st.get('muestra'): e['muestra'] = True
        if pw:
            e['web'] = 'portwatch'; e['categoria'] = st.get('pwCat') or 'Otros'
            if st.get('repo'): e['pagina'] = 'https://github.com/' + st['repo']
        e['_pos'] = VISTOS.get(url, 10 ** 6)
        e['_fecha'] = st.get('publicado') or st.get('listado') or st.get('mirado') or ''
        if st.get('publicado') or st.get('listado') or st.get('visto'): e['alta'] = st.get('publicado') or st.get('listado') or st.get('visto')
        l.append(e)
    # por apartado: lo más nuevo primero y como mucho «tope»; luego se intercalan los apartados (si un launcher viejo
    # corta en 100, quedan de todos)
    por = {}
    for e in sorted(l, key=lambda x: (x['_pos'], [-ord(c) for c in x['_fecha']])):
        por.setdefault((e.get('web', ''), e['categoria']), []).append(e)
    for k in por: por[k] = por[k][:tope]
    l = []
    while any(por.values()):
        for k in sorted(por):
            if por[k]: l.append(por[k].pop(0))
    for e in l: e.pop('_pos', None); e.pop('_fecha', None)
    if l == mj.get('modsWeb'): return False
    mj['modsWeb'] = l
    say('modsWeb:', len(l), 'mods para bajar desde la web')
    return True


def norm(s):
    return re.sub(r'[^a-z0-9]', '', (s or '').lower())


def main():
    estado = json.load(open(ESTADO, encoding='utf-8')) if os.path.exists(ESTADO) else {'mods': {}}
    mj = json.load(open(MOTORES, encoding='utf-8'))
    mods = mj.setdefault('mods', [])
    conocidos, titulos = set(), set()
    for m in mods:
        mm = re.search(r'github\.com/([^/]+/[^/]+)/releases', m.get('url', ''))
        if mm and not re.search(r'/vice-descargas(-\d+)?$', mm.group(1).lower()): conocidos.add(mm.group(1).lower())
        o = m.get('origen') or {}
        if o.get('repo'): conocidos.add(o['repo'].lower())
        if o.get('web') and o['web'] not in estado['mods']: estado['mods'][o['web']] = {'titulo': m.get('nombre'), 'estado': 'ya estaba'}
        titulos.add(norm(m.get('nombre')))
    cambios = 0
    # (21-dic) «alta»: cuándo se añadió cada mod (su «fecha» cambia en cada actualización). Los de antes: cuando salió
    # en PortWatch o, si no se sabe, su fecha de ahora (una sola vez).
    pw_alta = {st.get('id'): st.get('listado') for st in estado['mods'].values() if st.get('id') and st.get('listado')}
    for m in mods:
        if not m.get('alta') and (pw_alta.get(m.get('id')) or m.get('fecha')):
            m['alta'] = pw_alta.get(m.get('id')) or m['fecha']; cambios += 1
    solo_bw = '--buildwatch' in sys.argv or '--forks' in sys.argv  # (cada 2 horas) solo las forks (PortWatch)
    solo_mods = '--mods' in sys.argv  # (robot del PC) solo los mods
    # Interruptores del Admin («Actualizaciones»): sin marcar, no se añade ni se actualiza nada solo.
    auto_mods = (mj.get('config') or {}).get('autoMods', True) is not False
    if not auto_mods: say('Mods automáticos: apagados en el Admin')
    # (20-dic) Todo se configura en el Admin (pestaña Robots): la web de mods, sus apartados, PortWatch Mods y cuántos por pasada.
    cf = mj.get('config') or {}
    global WEB, FR
    if str(cf.get('webMods') or '').startswith('https://'): WEB = cf['webMods'].rstrip('/') + '/'
    if WEB.endswith('/es/'): FR = WEB[:-3]
    webs_ya = {(m.get('origen') or {}).get('web') for m in mods if (m.get('origen') or {}).get('web')}
    def sigue_ahi(st, url):
        # (21-dic) «ya estaba» solo si de verdad sigue en el launcher (si se quitó de la lista, se vuelve a mirar)
        return url in webs_ya or norm(st.get('titulo')) in titulos or (st.get('repo') or '').lower() in conocidos
    aps = {k: v for k, v in APARTADOS.items() if not isinstance(cf.get('modsApartados'), list) or k in cf['modsApartados']}
    for slug, cat in ({} if solo_bw or not auto_mods else aps).items():
        try: cards = tarjetas(slug)
        except Exception as e: say('!', slug, e); continue
        n_es = len(cards)
        if FR and FR_SLUG.get(slug):
            # los de la principal que no salen en la española, en su sitio (la principal va por lo más nuevo primero)
            try:
                fr = tarjetas(FR_SLUG[slug], FR, 'categorie')
                por_slug = {u.rstrip('/').rsplit('/', 1)[-1]: (u, t, f) for u, t, f in cards}
                junto, usados = [], set()
                for u, t, f in fr:
                    k = u.rstrip('/').rsplit('/', 1)[-1]
                    if k in por_slug: junto.append(por_slug[k]); usados.add(k)
                    elif WEB + k + '/' in estado['mods']: junto.append((WEB + k + '/', t, f))
                    else: junto.append((u, t, f))
                junto += [c for c in cards if c[0].rstrip('/').rsplit('/', 1)[-1] not in usados and c not in junto]
                cards = junto
            except Exception as e: say('! web principal', slug, e)
        say('==', cat, len(cards), 'mods en la web (' + str(n_es) + ' en la española)')
        if cards: CATS_VISTAS.add(cat)
        for pos, (url, tit, foto) in enumerate(cards):
            VISTOS[url] = pos  # (20-dic) la web pone primero los más nuevos
            st = estado['mods'].get(url)
            if st and cat and st.get('categoria') != cat and st.get('estado') == 'no se puede': st['categoria'] = cat
            # los que no se podían se vuelven a mirar cada semana (puede que el autor saque release)
            if st and st.get('estado') == 'ya estaba' and sigue_ahi(st, url): continue
            if st and st.get('estado') == 'ya estaba': say('  ' + tit + ': ya no está en el launcher, se vuelve a mirar')
            if st and st.get('estado') == 'no se puede' and not st.get('publicado'): st['_sinfecha'] = True
            if st and st.get('estado') == 'no se puede' and st.get('motivo') != 'sin GitHub' and '--todo' not in sys.argv and (datetime.now(timezone.utc) - datetime.fromisoformat(st.get('mirado', '2000-01-01T00:00:00+00:00'))).days < 7: continue
            try:
                if mirar(url, tit, foto, cat, st, mods, conocidos, titulos, estado): cambios += 1
            except Exception as e: say('!', tit, e)
    try:
        hechas = 0
        for url, st in estado['mods'].items():
            if st.pop('_sinfecha', None) and hechas < 150 and url.startswith('https://gta6-mods.fr/'):
                st['publicado'] = fecha_de(web(url)) or st.get('visto') or ''; hechas += 1
        if hechas: say('Fecha de publicación puesta a', hechas, 'mods de la web')
    except Exception as e: say('! fechas', e)
    try:
        if not solo_bw and auto_mods and cf.get('portwatchMods', True) is not False:
            cambios += portwatch_mods(mods, conocidos, titulos, estado, int(cf.get('modsPorPasada') or 40))
    except Exception as e: say('! PortWatch Mods', e)
    try:
        if not solo_bw and auto_mods and mods_web(mj, estado): cambios += 1
    except Exception as e: say('! modsWeb', e)
    try:
        if not solo_bw and auto_mods and viper(mj): cambios += 1
    except Exception as e: say('! VIper', e)
    try:
        if not solo_mods and buildwatch(mj): cambios += 1
    except Exception as e: say('! BuildWatch', e)
    try:
        if auto_mods and fuentes(mj): cambios += 1
        if teclas_auto(mj): cambios += 1
    except Exception as e: say('! Autores', e)
    say('cambios:', cambios)
    if PRUEBA:
        if os.environ.get('PRUEBA_SALIDA'): json.dump({'modsWeb': mj.get('modsWeb'), 'mods': mj.get('mods')}, open(os.environ['PRUEBA_SALIDA'], 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        return
    if not solo_bw:
        estado['mirado'] = ahora()
        json.dump(estado, open(ESTADO, 'w', encoding='utf-8', newline='\n'), ensure_ascii=False, indent=2)
    if cambios:
        # misma sangría que ya tiene el archivo (si no, cada pasada lo reescribe entero y choca con otros cambios)
        crudo = open(MOTORES, encoding='utf-8').read()
        ind = 2 if crudo.startswith('{\n  "') else 1
        open(MOTORES, 'w', encoding='utf-8', newline='\n').write(json.dumps(mj, ensure_ascii=False, indent=ind))


# (21-dic) Repos que las páginas enlazan como REQUISITO (no son el mod): si solo sale uno de estos y no se llama como el
# mod, se busca el repo del mod por su nombre (p. ej. Native First Person enlazaba VISE y se publicó el kit de VISE).
DEPENDENCIAS = {'letilav0/vise', 'skuza-oss/vodka', 'viper-community/viper', 'iamwhiskey/whiskey', 'recompdev/tequila',
                'gamingwithhomie/larp', 'larp-more-better/larp-more-better', 'kerosene-vi/kerosene', '0x000null/vicehook',
                '0x000null/vicerpf'}
# (22-dic) Mods cuyo paquete se hace con los archivos de su repo: su release no trae todo (ViceJobs: falta su plugin de
# pagos, que esta compilado en el repo del que lo continua, con licencia MIT). ruta del repo -> ruta en el zip.
PAQUETES = {'https://gta6-mods.fr/es/vicejobs/': {'repo': 'PunkstaRR/ViceJobs', 'requiere': ['kerosene', 'vicemenu'], 'mapa': [
    ('mod/', 'mods/scripts/vicelyfe/'), ('bank/prebuilt/ViceLyfeBank.asi', 'mods/ViceLyfeBank.asi'), ('LICENSE', 'mods/scripts/vicelyfe/LICENSE')]}}


def paquete_repo(paq):
    # -> (sha corta del ultimo commit, zip ya en el orden del launcher)
    c = json.loads(get('https://api.github.com/repos/%s/commits/HEAD' % paq['repo'], api=True))['sha']
    z = zipfile.ZipFile(io.BytesIO(get('https://codeload.github.com/%s/zip/%s' % (paq['repo'], c), raw=True)))
    sal, puestos = io.BytesIO(), set()
    with zipfile.ZipFile(sal, 'w', zipfile.ZIP_DEFLATED) as o:
        for n in sorted(z.namelist()):
            r = n.split('/', 1)[1] if '/' in n else n
            if not r or r.endswith('/') or '..' in r: continue
            for a, b in paq['mapa']:
                if r == a or (a.endswith('/') and r.startswith(a)):
                    o.writestr(b + r[len(a):] if a.endswith('/') else b, z.read(n)); puestos.add(a); break
    falta = [a for a, _ in paq['mapa'] if a not in puestos]
    if falta: raise Exception('faltan en ' + paq['repo'] + ': ' + ', '.join(falta))
    return c[:12], sal.getvalue()


PREP = 3  # (21-dic) se sube cuando cambia cómo se prepara un paquete: los mods mal puestos se vuelven a preparar una vez


def es_dependencia(r, tit):
    r = (r or '').lower()
    if r not in DEPENDENCIAS: return False
    n = norm(r.split('/')[1])
    return not (n in norm(tit) or norm(tit) in n)


def mirar(url, tit, foto, cat, st, mods, conocidos, titulos, estado, repo_dado=None, desc_dada=''):
    def marca(e, **kw):
        d = {'titulo': tit, 'estado': e, 'mirado': ahora(), 'categoria': cat, 'foto': foto}
        # (21-dic) cuándo lo vimos por primera vez: el launcher pone arriba lo añadido más recientemente
        d['visto'] = (estado['mods'].get(url) or {}).get('visto') or ahora()
        # (21-dic) y cuándo lo publicó su autor en la web (para ordenar por lo más nuevo de verdad)
        d['publicado'] = FECHA[0] or (estado['mods'].get(url) or {}).get('publicado') or ''
        if not d['publicado']: d.pop('publicado')
        if e == 'no se puede' and desc_v[0]: d['desc'] = desc_v[0]
        d.update(kw); estado['mods'][url] = d
        # (14-dic) Los de la web van igual al launcher: «Bajar en la web» y luego «Instalar lo bajado».
        if e == 'no se puede' and kw.get('categoria', True): say('  ' + tit + ': en el launcher para bajar desde la web (' + kw.get('motivo', '') + ')')
        else: say('  ' + tit + ': ' + e + (' (' + kw['motivo'] + ')' if kw.get('motivo') else ''))
        return e == 'añadido'
    desc_v = [(st or {}).get('desc', '')]
    FECHA[0] = ''
    nuevo = not (st and st.get('estado') == 'añadido')
    em = next((m for m in mods if st and m['id'] == st.get('id')), None)
    rehacer = bool(not nuevo and em and st.get('prep') != PREP and (em.get('instalador') or es_dependencia((em.get('origen') or {}).get('repo'), tit)))
    # (22-dic) Los ya puestos de un repo con varios mods en la misma release: si con el título sale otro archivo, se rehace.
    if not nuevo and not rehacer and em and st.get('prep') != PREP and (em.get('origen') or {}).get('repo'):
        try:
            _, a_viejo = release(em['origen']['repo']); _, a_nuevo = release(em['origen']['repo'], tit)
            rehacer = bool(a_viejo and a_nuevo and a_viejo['name'] != a_nuevo['name'])
            if rehacer: say('  ' + tit + ': tenía el archivo de otro mod (' + a_viejo['name'] + '), ahora ' + a_nuevo['name'])
            else: st['prep'] = PREP
        except Exception: pass
    if not nuevo and not rehacer and not es_dependencia(st.get('repo'), tit) and (datetime.now(timezone.utc) - datetime.fromisoformat(st.get('mirado', '2000-01-01T00:00:00+00:00'))).total_seconds() < 20 * 3600: return False
    if nuevo and norm(tit) in titulos: return marca('ya estaba')
    if repo_dado: MUESTRA[0] = False; reps, desc = {repo_dado.lower(): 1}, desc_dada  # (20-dic) PortWatch Mods: su repo ya se sabe
    else: reps, desc = pagina(url)
    desc_v[0] = desc
    # Los que traen ReShade (sus binarios no se pueden repartir) no se añaden nunca
    if re.search(r'reshade', tit + ' ' + desc, re.I): return marca('no se puede', motivo='trae ReShade: hay que bajarlo desde la web')
    # El repo del mod: el que más sale, pero antes el que se llama como el mod (la página puede enlazar VISE, Kerosene...).
    paq = PAQUETES.get(url)
    if paq: reps = {paq['repo'].lower(): 1}
    reps = sorted(reps.items(), key=lambda x: -(x[1] + (1000 if norm(x[0].split('/')[1]) in norm(tit) or norm(tit) in norm(x[0].split('/')[1]) else 0)))
    if MUESTRA[0]: return marca('no se puede', motivo='de muestra: aún sin archivo', muestra=True)
    if reps and es_dependencia(reps[0][0], tit):
        propio = buscar_repo(tit)
        if propio: reps = propio + [x for x in reps if x[0].lower() not in {p[0].lower() for p in propio}]
        else:
            # su página solo enlaza lo que necesita (VISE, VODKA...): no se publica eso como si fuera el mod
            if em: mods[:] = [m for m in mods if m is not em]
            return marca('no se puede', motivo='su página solo enlaza ' + reps[0][0] + ' (lo que necesita, no el mod)')
    if not reps and not paq and AUTOR[0]: reps = repo_de_autor(AUTOR[0], tit)
    if not reps: reps = buscar_repo(tit)  # (15-dic) sin enlace en su página: se busca en GitHub por su nombre
    if not reps: return marca('no se puede', motivo='sin GitHub')
    repo = None
    for r, n in reps[:4]:
        # (22-dic) si el repo del mod ya no existe, no se coge en su lugar el de lo que necesita (salia ViceHook por ViceJobs)
        if es_dependencia(r, tit): continue
        info = get('https://api.github.com/repos/' + r, api=True)
        if info: repo = json.loads(info)['full_name']; break
    if not repo:
        # lo que se publico en su lugar (el paquete de lo que necesita, no el mod) se quita
        if em and es_dependencia((em.get('origen') or {}).get('repo'), tit): mods[:] = [m for m in mods if m is not em]
        return marca('no se puede', motivo='su GitHub no existe')
    if nuevo and repo.lower() in conocidos: return marca('ya estaba', repo=repo)
    if paq:
        tg, zp = paquete_repo(paq); rel, asset = {'tag_name': tg, 'assets': []}, {'name': 'paquete.zip'}
    else: rel, asset = release(repo, tit)
    if not rel: return marca('no se puede', repo=repo, motivo='sin release descargable')
    if not nuevo and not rehacer and st.get('tag') == rel['tag_name']:
        st['mirado'] = ahora(); return False
    extras = []
    if asset['name'].lower().endswith('.zip'):
        for a2 in rel.get('assets', []):
            if a2 is not asset and re.search(r'\.(asi|dll)$', a2['name'], re.I) and a2['size'] < 30 * 1024 * 1024:
                extras.append((a2['name'], get(a2['browser_download_url'], raw=True)))
    if paq: zb, req, motivo = zp, list(paq['requiere']), None
    else: zb, req, motivo = preparar(asset['name'], get(asset['browser_download_url'], raw=True), extras)
    inst = motivo.get('instalador') if isinstance(motivo, dict) else None
    if motivo and not inst: return marca('no se puede', repo=repo, tag=rel['tag_name'], motivo=motivo)
    mid = st['id'] if not nuevo else idde(tit)
    if nuevo:
        while any(m['id'] == mid for m in mods): mid += '2'
    nombre = 'mod-%s-%s.zip' % (mid, datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
    link = subir(nombre, zb)
    nota = {'vise': ' Necesita VISE (se activa solo).', 'kerosene': ' Necesita Kerosene (se activa solo, trae ViceHook).', 'vicemenu': ' Necesita ViceMenu (se activa solo).'}
    d = 'Solo versiones larp. ' + ((desc[:220].rstrip() + ('…' if len(desc) > 220 else '')) if desc else 'Mod de la web de mods.') + ''.join(nota[r] for r in req)
    e = next((m for m in mods if m['id'] == mid), None)
    if e is None: e = {'id': mid, 'alta': FECHA[0] or ahora()}; mods.append(e)
    e.update({'nombre': tit[:60], 'descripcion': d, 'destino': 'motor', 'activo': True, 'url': link,
              'sha': hashlib.sha256(zb).hexdigest(), 'tam': len(zb), 'archivo': nombre,
              'fecha': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'categoria': cat, 'foto': foto,
              'origen': {'web': url, 'repo': repo, 'tag': rel['tag_name']}})
    if req: e['requiere'] = req
    if paq or con_vise(zb, req, mods): e['conVise'] = True
    else: e.pop('conVise', None)
    if inst:
        e['instalador'] = True
        e['descripcion'] = d + ' ⚠ Trae su propio instalador: al activarlo se abre su carpeta; pásalo tú si te fías del autor.'
        e['alActivar'] = {'texto': '⚠ Este mod trae su propio instalador. El launcher lo baja pero no lo ejecuta.\n\n'
                          'Si te fías del autor, cierra el juego y dale doble clic al archivo marcado; sigue sus pasos.', 'abrir': inst}
    else:
        e.pop('instalador', None); e.pop('alActivar', None)
    if re.search(r'\b(menu|menú|trainer)\b', tit, re.I): e['tambien'] = ['Menús']
    conocidos.add(repo.lower()); titulos.add(norm(tit))
    return marca('añadido', id=mid, repo=repo, tag=rel['tag_name'], prep=PREP)


# ---- VIper (viper-mods.com) ----
# Su catálogo (mods.json, con la suma SHA-256 de cada mod) y sus apartados van a motores.json["viper"]. El launcher
# los enseña en su propio apartado «VIper» y baja cada mod de viper-mods.com al activarlo (comprobando la suma).
# Son mods de VIper: se juegan con viper.exe (su release de GitHub, también con su suma).
VIPER = 'https://viper-mods.com'
VIPER_AP = [('trainers', 'Trainers y menús'), ('appearance', 'Apariencia y modelos'), ('vehicles', 'Vehículos'),
            ('gameplay', 'Jugabilidad y combate'), ('roleplay', 'Rol, policía y crimen'), ('vr-camera', 'VR y cámara'),
            ('multiplayer', 'Cooperativo'), ('weapons', 'Armas'), ('performance', 'FPS y rendimiento'),
            ('audio-radio', 'Música y radio'), ('controls', 'Mandos y controles'), ('tools', 'Herramientas y mapas')]


def viper(mj):
    cat = json.loads(get(VIPER + '/mods.json'))
    en = {}
    for slug, nom in VIPER_AP:
        h = web(VIPER + '/mods/category/' + slug) or ''
        for i in re.findall(r'href="/mods/([a-z0-9-]+)"', h):
            if i != 'category': en.setdefault(i, [])
            if i != 'category' and nom not in en[i]: en[i].append(nom)
    viejo = {m['id']: m for m in (mj.get('viper') or {}).get('mods', [])}
    # Descripciones en español (traducciones-viper.json: id -> {en, es}); si el autor cambia el texto, sale en inglés
    # hasta que se traduzca de nuevo (se avisa en el registro).
    try: como = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'como-viper.json'), encoding='utf-8'))
    except Exception: como = {}
    try: tr = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'traducciones-viper.json'), encoding='utf-8'))
    except Exception: tr = {}
    mods = []
    for m in cat.get('mods', []):
        if m.get('status'): continue  # en mantenimiento
        f, u, sha = m.get('file', ''), m.get('url', ''), (m.get('sha256') or '').lower()
        if not re.fullmatch(r'[A-Za-z0-9_.-]+\.dll', f) or not u.startswith(VIPER + '/') or not re.fullmatch(r'[0-9a-f]{64}', sha): continue
        aps = en.get(m['id']) or ['Herramientas y mapas']
        foto = m.get('thumbnailUrl') or (viejo.get(m['id']) or {}).get('foto')
        if not foto:
            h = web(VIPER + '/mods/' + m['id']) or ''
            g = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', h)
            if g and g.group(1).startswith('https://') and 'og-default' not in g.group(1): foto = html.unescape(g.group(1))
        autor = (m.get('author') or {}).get('name') or ''
        e = {'id': m['id'], 'nombre': m.get('name') or m['id'], 'version': m.get('version') or '', 'autor': autor,
             'descripcion': (m.get('description') or '').strip()[:400], 'archivo': f, 'url': u, 'sha': sha, 'tam': m.get('size') or 0,
             'categoria': aps[0], 'licencia': m.get('license') or '', 'fuente': m.get('source') or ''}
        t = tr.get(m['id']) or {}
        if t.get('es') and t.get('en') == e['descripcion']: e['descripcion'] = t['es']
        # (14-dic) Cómo se usa cada uno (como-viper.json: id -> texto), al final de su descripción.
        cs = como.get(m['id'])
        if cs and cs not in e['descripcion']: e['descripcion'] = (e['descripcion'].rstrip() + ' ' if e['descripcion'] else '') + 'Cómo se usa: ' + cs
        elif e['descripcion']: say('  VIper sin traducir:', m['id'])
        if aps[1:]: e['tambien'] = aps[1:]
        if foto: e['foto'] = foto
        mods.append(e)
    retirados = [{'archivo': r['file'], 'shas': [x.lower() for x in r.get('sha256s', [])]} for r in cat.get('replaced', []) if r.get('file')]
    rel = json.loads(get('https://api.github.com/repos/viper-community/viper/releases/latest', api=True))
    zp = next(a for a in rel['assets'] if re.fullmatch(r'viper-[0-9.]+-windows\.zip', a['name']))
    zsha = (zp.get('digest') or '').replace('sha256:', '')
    if not re.fullmatch(r'[0-9a-f]{64}', zsha): zsha = hashlib.sha256(get(zp['browser_download_url'], raw=True)).hexdigest()
    nuevo = {'version': rel['tag_name'].lstrip('v'), 'url': zp['browser_download_url'], 'sha': zsha, 'tam': zp['size'],
             'apartados': [n for _, n in VIPER_AP], 'mods': mods, 'retirados': retirados}
    antes = dict(mj.get('viper') or {}); antes.pop('fecha', None)
    if json.dumps(antes, sort_keys=True) == json.dumps(nuevo, sort_keys=True):
        say('VIper: sin cambios,', len(mods), 'mods'); return False
    nuevo['fecha'] = ahora(); mj['viper'] = nuevo
    say('VIper:', len(mods), 'mods, viper', nuevo['version']); return True


# BuildWatch (buildwatch.online): si el #1 de NVIDIA o de AMD es nuevo, está en GitHub, tiene licencia y es de la familia
# larp, se añade solo (bw_motor); si no, queda en motores.json["buildwatch"]["pendientes"] para el Admin.
BW_URL = 'https://buildwatch.online/builds.js'
BW_YA = {'gimzzy', 'victoryxmem', 'vodka', 'whiplash'}  # los que ya lleva el launcher con otro nombre de botón


# (20-dic) BuildWatch cerró: las forks salen de PortWatch (portwatch-vi.xyz, su clasificación del laboratorio:
# la mejor nota de cada build, como su #top). Si PortWatch no responde, se mira la reserva (BuildWatch u otra web
# que se ponga en el Admin: config.fuenteForks / config.fuenteForksReserva). Las de PortWatch se pasan al formato
# de BuildWatch para que el resto (bw_motor, notas, pendientes) no cambie.
PW_URL = 'https://portwatch-vi.xyz'
# Forks que se quitaron del launcher: no se vuelven a meter nunca (más las de config.forksQuitadas del Admin).
QUITADAS = {'larp', 'vodka2', 'larpcity', 'cnf', 'victorynvidia', 'darner', 'mandy', 'luciamandy'}


# Misma regla que PortWatch (assets/js/lab-engine.js): una marca o sistema con 5+ informes "va" si saca al menos la
# mitad de FPS que el mejor; con menos informes, lo que diga el autor (gpus/platforms) o sus listas; sin nada, Windows.
PW_MIN_INF, PW_PARTE = 5, 0.5
PW_SOLO = {'victory-xmem': 'Linux', 'vktory': 'Linux', 'slaktarnvi': 'Linux', 'victorynvidialinux': 'Linux', 'pengvin': 'Linux'}
PW_DICEN = {'victory-intel': ['Intel'], 'clancy-larp': ['Intel'], 'larp-amd': ['Intel'], 'larp-amd-rdna1': ['Intel'], 'port-live': ['Intel'],
            'projectmattia': ['Intel'], 'leila': ['Intel'], 'longroad': ['Intel'], 'victory-lite': ['Intel'], 'jlvi': ['Intel'],
            'miamivice': ['Intel'], 'palmline': ['Intel']}


def pw_van(b, clave, nombres):
    src = b if b.get('rt') == 'on' else ((b.get('modes') or {}).get('on') or {})
    filas = {n: x for n, x in (src.get(clave) or {}).items() if n in nombres and isinstance(x, dict)
             and (x.get('reports') or 0) >= PW_MIN_INF and isinstance(x.get('fps'), (int, float))}
    mejor = max((x['fps'] for x in filas.values()), default=0)
    return {n: x['fps'] >= mejor * PW_PARTE for n, x in filas.items()}


def pw_etiquetas(bid, b):
    """-> (gráficas con las que va, sistemas con los que va), como las etiquetas de PortWatch (sin las tachadas)."""
    marcas = ['NVIDIA', 'AMD', 'Intel']
    g = pw_van(b, 'byVendor', marcas)
    suyas = [n for n in marcas if n in (b.get('gpus') or [])] or PW_DICEN.get(bid, [])
    for n in suyas: g.setdefault(n, True)
    sistemas = ['Windows', 'Linux']
    suyos = [n for n in sistemas if n in (b.get('platforms') or [])]
    solo = (suyos[0] if len(suyos) == 1 else None) if suyos else PW_SOLO.get(bid)
    if solo: s = {solo: True}
    else:
        s = pw_van(b, 'byOs', sistemas)
        for n in suyos: s.setdefault(n, True)
        if not suyos: s.setdefault('Windows', True)
    return [n for n in marcas if g.get(n)], [n for n in sistemas if s.get(n)]


def portwatch_proyectos(base):
    base = base.rstrip('/').split('#')[0]
    if base.endswith('.json'): base = base.rsplit('/data/', 1)[0]
    c = get(base + '/data/community.json')
    if not c: return None
    c = json.loads(c)
    try: tr = json.loads(get(base + '/data/tracker.json') or '{}')
    except Exception: tr = {}
    ef = {e.get('id'): e for e in tr.get('efforts', []) if isinstance(e, dict)}
    out = []
    for bid, b in (c.get('builds') or {}).items():
        if not isinstance(b, dict) or b.get('status') == 'retired': continue
        notas = [((m or {}).get('score')) for m in (b.get('modes') or {}).values()] + [((b.get('lab') or {}).get('score'))]
        notas = [n for n in notas if isinstance(n, (int, float))]
        if not notas: continue
        e = ef.get(b.get('effortId')) or ef.get(bid) or {}
        repo = b.get('repo') or e.get('repo') or ''
        if re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9._-]+', repo): url = 'https://github.com/' + repo
        elif re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo): url = 'https://' + repo
        else: url = ''  # radicle u otros sin descarga: salen en «pendientes» del Admin
        texto = (bid + ' ' + (b.get('name') or '')).lower()
        # (20-dic) Para el launcher: con qué gráficas y sistemas va, con la misma regla que la web de PortWatch
        # (lab-engine.js: labGpus / labSystems).
        graf, sist = pw_etiquetas(bid, b)
        out.append({'graficas': graf, 'sistemas': sist, 'name': b.get('name') or bid, 'score': round(max(notas), 1), 'url': url, 'status': 'Playable', 'verified': True,
                    'os': 'windows', 'vendor': ['amd'] if re.search(r'amd|rdna|radeon', texto) else ['nvidia'],
                    'updated': ((e.get('stats') or {}).get('pushedAt') or ''), 'author': repo.split('/')[-2] if repo.count('/') else '',
                    'desc': (e.get('summary') or '')[:300], 'testers': b.get('testers') or 0})
    out.sort(key=lambda p: (-p['score'], -p['testers']))
    return out


def fuente_forks(mj):
    """-> (nombre de la web, lista de proyectos) de la fuente que responda: la del Admin, PortWatch y BuildWatch."""
    cf = mj.get('config') or {}
    for u in [cf.get('fuenteForks'), PW_URL, cf.get('fuenteForksReserva'), BW_URL]:
        if not u or not str(u).startswith('https://'): continue
        try:
            if 'buildwatch' in u:
                s = get(u if u.endswith('.js') else u.rstrip('/') + '/builds.js')
                if s: return 'BuildWatch', json.loads(s[s.index('{'):s.rindex('}') + 1]).get('projects', [])
            else:
                l = portwatch_proyectos(u)
                if l: return 'PortWatch', l
        except Exception as ex: say('! Fuente de forks', u, 'no responde:', ex)
    return None, None


# ---- Mods de PortWatch (portwatch-vi.xyz/mods): los que tienen release en GitHub se añaden como los de la web ----
PW_AP = {'fixes': 'Herramientas', 'hooks': 'Herramientas', 'fun': 'Scripts', 'graphics': 'Gráficos', 'menus': 'Menús',
         'multiplayer': 'Varios', 'other': 'Varios'}  # «launchers» no: son programas aparte


PW_MODS = PW_URL


def portwatch_mods(mods, conocidos, titulos, estado, tope=40):
    s = get(PW_MODS + '/data/mods.json')
    if not s: say('! PortWatch Mods no responde'); return 0
    lista = json.loads(s).get('mods', [])
    lista.sort(key=lambda m: m.get('listedAt') or m.get('createdAt') or '', reverse=True)  # los más nuevos primero
    say('== PortWatch Mods', len(lista), 'mods')
    cambios = hechos = 0
    for m in lista:
        g = m.get('gh') or {}
        cat = PW_AP.get(m.get('category'))
        pwcat = PW_CATS.get(m.get('category'), 'Otros')
        repo = m.get('repo') or g.get('fullName') or ''
        if not cat or not g.get('release') or g.get('archived') or not re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9._-]+', repo): continue
        if not g.get('licence'): continue
        clave = PW_MODS + '/mods/#' + m.get('id', repo)
        st = estado['mods'].get(clave)
        if st:  # (20-dic) su apartado de PortWatch y cuándo salió (para ponerlo arriba)
            st['pwCat'] = pwcat; st['listado'] = m.get('listedAt') or m.get('createdAt') or ''
            if st.get('id'):
                e0 = next((x for x in mods if x.get('id') == st['id']), None)
                if e0 is not None and e0.get('pwCat') != pwcat: e0['pwCat'] = pwcat; cambios += 1
        if st and st.get('estado') == 'ya estaba' and (norm(st.get('titulo')) in titulos or (st.get('repo') or repo).lower() in conocidos): continue
        if st and st.get('estado') == 'no se puede' and (datetime.now(timezone.utc) - datetime.fromisoformat(st.get('mirado', '2000-01-01T00:00:00+00:00'))).days < 3: continue
        if hechos >= tope: continue  # (20-dic) sigue para ponerles su apartado de PortWatch a todos
        hechos += 1
        foto = g.get('image') if (g.get('image') or '').startswith('https://') else (g.get('avatar') or '')
        desc = (g.get('lead') or g.get('description') or '').strip()
        try:
            if mirar(clave, m.get('name') or repo.split('/')[1], foto, cat, st, mods, conocidos, titulos, estado, repo_dado=repo, desc_dada=desc): cambios += 1
        except Exception as ex: say('!', m.get('name'), ex)
        st = estado['mods'].get(clave)
        if st:
            st['pwCat'] = pwcat; st['listado'] = m.get('listedAt') or m.get('createdAt') or ''
            e0 = next((x for x in mods if st.get('id') and x.get('id') == st['id']), None)
            if e0 is not None and e0.get('pwCat') != pwcat: e0['pwCat'] = pwcat; cambios += 1
    return cambios


def bw_clave(nombre):
    return re.sub(r'[^a-z0-9]', '', re.split(r'\s*\(', (nombre or '').lower())[0])


COLORES_BW = ['#E0902C', '#2CC8E0', '#7CE02C', '#E02C6E', '#B48CFF', '#FFD23C', '#3CE6A0', '#FF6A3C']
NO_EXE = re.compile(r'launcher|setup|install|update|uninst|crash|helper', re.I)
# (25-dic) Hechos solo para algunos procesadores (vodka-znver5.exe: AMD Zen 5): en los demas no arrancan. Solo si no hay otro.
SOLO_CPU = re.compile(r'znver\d|zen[-_ ]?\d|avx[-_]?512|x86[-_]64[-_]v4', re.I)


def bw_motor(mj, e, viejo=None):
    """Baja el .zip del autor (comprobado con su SHA-256), lo deja como los motores del Admin (su exe como larp.exe)
    y lo sube a la release «motores». Solo motores de la familia larp (los ajustes y mods del launcher van con ellos)
    y con licencia que deje repartirlos."""
    if e['repo'].count('/') >= 2:
        h, rr = e['repo'].split('/', 1); lic = licencia_forge(h, rr)
    else:
        info = json.loads(get('https://api.github.com/repos/' + e['repo'], api=True) or '{}')
        lic = ((info.get('license') or {}).get('spdx_id') or '')
    if not lic or lic == 'NOASSERTION': say('BuildWatch:', e['nombre'], 'sin licencia: no se reparte'); return False
    data = urllib.request.urlopen(urllib.request.Request(e['url'], headers={'User-Agent': UA}), timeout=300).read()
    if hashlib.sha256(data).hexdigest() != e['sha'].lower(): raise Exception('el SHA-256 no coincide')
    zi = zipfile.ZipFile(io.BytesIO(data))
    nombres = [n for n in zi.namelist() if not n.endswith('/')]
    raiz = ''
    tops = {n.split('/')[0] for n in nombres}
    if len(tops) == 1 and all('/' in n for n in nombres): raiz = tops.pop() + '/'
    rel = {n[len(raiz):]: n for n in nombres}
    # Motores con todo en una subcarpeta (AURA: engine\aura.exe y engine\shader-replace): esa carpeta es el motor.
    if 'larp.exe' not in rel and not any(k.startswith('shader-replace/') for k in rel):
        sub = next((k.split('/')[0] + '/' for k in rel if k.count('/') >= 2 and k.split('/')[1] == 'shader-replace'), None)
        if sub: rel = {k[len(sub):]: v for k, v in rel.items() if k.startswith(sub)}
    # (16-dic) Motores con su larp.exe en bin\ (larp-more-better): bin\ pasa a ser la raiz, como los demas.
    if 'larp.exe' not in rel and 'bin/larp.exe' in rel:
        rel = {(k[4:] if k.startswith('bin/') else k): v for k, v in rel.items()}
        e['_plano'] = True
    if not ('scripts/get-runtimes.ps1' in rel or 'larp.exe' in rel or any(k.startswith('shader-replace/') for k in rel)):
        say('BuildWatch:', e['nombre'], 'no es de la familia larp: no se añade solo'); return False
    exes = [k for k in rel if '/' not in k and k.lower().endswith('.exe')]
    exe = 'larp.exe' if 'larp.exe' in rel else max((k for k in exes if not NO_EXE.search(k)), key=lambda k: (not SOLO_CPU.search(k), zi.getinfo(rel[k]).file_size), default=None)
    if not exe: raise Exception('no hay exe de motor')
    mid = (viejo or {}).get('id') or re.sub(r'[^a-z0-9]', '', e['nombre'].lower())[:20] or 'motor'
    ids = {b.get('id') for b in mj.get('botones', [])}
    if not viejo:
        base = mid; k = 2
        while mid in ids: mid = base + str(k); k += 1
    ver = re.sub(r'[^0-9A-Za-z._-]', '', (e.get('version') or 'v1').lstrip('vV')) or '1'
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as zo:
        zo.writestr('larp.exe', zi.read(rel[exe]))
        for k, n in rel.items():
            kl = k.lower()
            if k == exe or kl.endswith('.log') or kl.startswith('linux/') or k in ('README.md', 'CHANGELOG.md'): continue
            if re.search(r'gta|rockstar', k, re.I): continue
            if '/' not in k and kl.endswith('.exe') and not kl.endswith('-launcher.exe'): continue
            zo.writestr(k, zi.read(n))
        zo.writestr('vice-version.txt', ver)
        zo.writestr('vice-limpiar.txt', 'shader-replace\n')
    blob = out.getvalue()
    archivo = 'motor-%s-%s.zip' % (mid, ver)
    tmp = os.path.join(os.environ.get('RUNNER_TEMP', '.'), archivo)
    open(tmp, 'wb').write(blob)
    if not PRUEBA: subprocess.run(['gh', 'release', 'upload', 'motores', tmp, '--clobber', '-R', REPO], check=True)  # (20-dic) --prueba no sube nada
    os.remove(tmp)
    b = viejo if viejo is not None else {}
    b.update({'id': mid, 'nombre': b.get('nombre') or e['nombre'].upper()[:14], 'color': b.get('color') or COLORES_BW[len(ids) % len(COLORES_BW)],
              'tipo': 'motor', 'marca': b.get('marca') or (e.get('marca') or 'NVIDIA').upper(),
              'url': 'https://github.com/%s/releases/download/motores/%s' % (REPO, archivo), 'sha': hashlib.sha256(blob).hexdigest(), 'tam': len(blob), 'fecha': ahora(),
              'acceso': b.get('acceso') or e['nombre'].upper()[:14],
              'descripcion': '%s %s: n.º 1 en %s (%s). De %s (%s). Añadido solo.' % (e['nombre'], ver, FUENTE[0], e.get('marca') or '', e['repo'].split('/')[-2], lic),
              'auto': {'repo': e['repo'], 'version': e.get('version'), 'web': e.get('web'), 'fuente': FUENTE[0].lower(), 'zipAutor': e.get('archivo')}})
    b.pop('parches', None)
    # Para «Su launcher» (Admin): como se llama su exe (su launcher lo busca así) y su launcher, si trae uno.
    if exe != 'larp.exe': b['exeOriginal'] = exe
    lan = next((k for k in rel if '/' not in k and k.lower().endswith('-launcher.exe')), None)
    if lan and not e.get('_plano'): b['launcherExe'] = lan  # el de larp-more-better busca bin\, que ya no esta
    # Hecho sobre VODKA (lo dice su README): comparte los pipelines ya compilados y la precarga de VODKA.
    try:
        txt = ' '.join(zi.read(rel[k]).decode('utf-8', 'ignore') for k in ('README.md',) if k in rel)
        if re.search(r'\b(built on|based on|fork of)\s+\[?vodka', txt, re.I) and any(x.get('id') == 'vodka' for x in mj.get('botones', [])) and mid != 'vodka':
            b['cacheDe'] = 'vodka'
    except Exception: pass
    if viejo is None:
        bs = mj.setdefault('botones', [])
        i = max([k for k, x in enumerate(bs) if x.get('tipo') == 'motor'] + [len(bs) - 1])
        bs.insert(i + 1, b)
    say(FUENTE[0] + ':', 'actualizado' if viejo is not None else 'AÑADIDO', b['nombre'], ver, archivo)
    return True


BW_DE = {'nvidia': 'gimzzy', 'amd': 'victoryxmem'}  # botones integrados -> su nombre en BuildWatch


def bw_notas(mj, projects):
    """Pone en cada motor su nota de BuildWatch y marca el más nuevo (el último actualizado en la web)."""
    por = {}
    for p in projects:
        if isinstance(p.get('score'), (int, float)) and p.get('status') != 'Private': por.setdefault(bw_clave(p.get('name')), p)
    hay = []
    for b in mj.get('botones', []):
        p = por.get(BW_DE.get(b.get('id'), '')) or por.get(bw_clave(b.get('id'))) or por.get(bw_clave(b.get('nombre'))) or por.get(bw_clave(b.get('acceso')))
        if not p and (b.get('auto') or {}).get('repo'):
            p = next((q for q in projects if (b['auto']['repo'].lower() in (q.get('url') or '').lower())), None)
        hay.append((b, p))
    fechas = [p.get('updated') or '' for b, p in hay if p]
    top = max(fechas) if fechas else None
    cambio = False
    for b, p in hay:
        n = {'nota': int(p['score']), 'nueva': bool(top) and (p.get('updated') or '') == top, 'nombre': p.get('name')} if p else None
        if n:  # (20-dic) con qué gráficas y sistemas va (PortWatch; de BuildWatch, su vendor/os)
            gr = p['graficas'] if 'graficas' in p else [{'nvidia': 'NVIDIA', 'amd': 'AMD', 'intel': 'Intel'}.get(str(v).lower(), str(v)) for v in ([p['vendor']] if isinstance(p.get('vendor'), str) else p.get('vendor') or [])]
            si = p.get('sistemas') or [{'windows': 'Windows', 'linux': 'Linux'}.get(str(p.get('os') or 'windows').lower(), 'Windows')]
            n['graficas'] = gr  # vacía si PortWatch aún no lo sabe: el launcher lo saca de la descripción
            if si: n['sistemas'] = si
        if b.get('buildwatch') != n:
            if n: b['buildwatch'] = n
            else: b.pop('buildwatch', None)
            cambio = True
    return cambio


def teclas_auto(mj):
    """Los mods que se abren con una tecla (la dice su descripción: «F4: su menú», «pulsa F4»...) llevan solos el botón
    «Tecla para abrir» del launcher: la nueva se cambia con su atajo de teclado (remap), sin tocar sus archivos.
    No se tocan los que ya tienen tecla ni los marcados con "teclaAuto": false."""
    cambio = False
    for x in mj.get('mods', []):
        if x.get('tecla') or x.get('teclaAuto') is False: continue
        d = x.get('descripcion') or ''
        m = re.search(r'(?<![+\w])(F(?:1[0-2]|[1-9]))(?!\w)', d)
        if not m: continue
        x['tecla'] = {'def': m.group(1), 'remap': True}
        say('Tecla:', x.get('nombre'), m.group(1))
        cambio = True
    return cambio


def fuentes(mj):
    """Mods que se actualizan desde el GitHub de su autor (fuenteId): la versión nueva se pone aquí, con su SHA-256,
    para que el launcher no tenga que preguntar a GitHub (sin cuenta solo deja 60 consultas por hora)."""
    cambio = False
    for x in mj.get('mods', []):
        fid = x.get('fuenteId')
        if not fid or not re.fullmatch(r'[0-9]+', str(fid)): continue
        try:
            s = get('https://api.github.com/repositories/%s/releases/latest' % fid, api=True)
            if not s: continue
            r = json.loads(s)
            tag = r.get('tag_name')
            if not tag or tag == x.get('fuenteVersion'): continue
            want = re.compile(x.get('fuenteZip') or r'\.zip$', re.I)
            a = next((a for a in r.get('assets', []) if want.search(a['name'])), None)
            dg = (a or {}).get('digest') or ''
            if not a or not dg.startswith('sha256:') or not re.fullmatch(r'[0-9a-f]{64}', dg[7:]): continue
            if not a['browser_download_url'].startswith('https://github.com/'): continue
            x.update({'url': a['browser_download_url'], 'sha': dg[7:], 'tam': a['size'], 'fuenteVersion': tag, 'fecha': ahora()})
            say('Autor:', x.get('nombre'), 'actualizado a', tag)
            cambio = True
        except Exception as ex: say('! Autor: no se pudo mirar', x.get('nombre'), ex)
    return cambio


FUENTE = ['PortWatch']


def buildwatch(mj):
    fu, proy = fuente_forks(mj)
    if not proy: say('! Ninguna web de forks responde'); return False
    FUENTE[0] = fu
    say('Forks: clasificación de', fu, '(', len(proy), 'builds )')
    d = {'projects': proy}
    bw = mj.get('buildwatch') or {}
    fuera = {bw_clave(x) for x in ((mj.get('config') or {}).get('forksQuitadas') or [])} | QUITADAS
    ya = set(BW_YA) | set(bw.get('hechos', [])) | fuera
    for b in mj.get('botones', []):
        ya.add(bw_clave(b.get('nombre'))); ya.add(bw_clave(b.get('id')))
    cand = [p for p in d.get('projects', []) if not p.get('comingSoon') and p.get('status') == 'Playable'
            and p.get('verified') and (p.get('os') or 'windows') == 'windows' and isinstance(p.get('score'), (int, float))]
    cand.sort(key=lambda p: -p['score'])  # estable: con empate, el orden de la web
    pend = []
    cambio = bw_notas(mj, d.get('projects', []))
    auto_mot = (mj.get('config') or {}).get('autoMotores', True) is not False
    if not auto_mot: say('Forks automáticas: apagadas en el Admin')
    for marca in ('nvidia', 'amd'):
        # el n.º 1 que se puede bajar (con GitHub o Forgejo) y que no se quitó del launcher
        top = next((p for p in cand if marca in ([p['vendor']] if isinstance(p.get('vendor'), str) else p.get('vendor') or []) and p.get('url') and bw_clave(p.get('name')) not in fuera), None)
        if not top: continue
        clave = bw_clave(top.get('name'))
        say(fu + ' #1', marca.upper() + ':', top.get('name'), top.get('score'), '(ya está)' if clave in ya else '(NUEVO)')
        if clave in ya or any(x['clave'] == clave for x in pend): continue
        e = {'clave': clave, 'nombre': re.split(r'\s*\(', top['name'])[0].strip(), 'titulo': top.get('name'), 'autor': top.get('author'),
             'marca': marca.upper(), 'nota': top.get('score'), 'web': top.get('url'), 'desc': (top.get('desc') or '')[:300]}
        m = re.match(r'https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+)', top.get('url') or '')
        mf = None if m else FORGE.match(top.get('url') or '')
        if mf:  # (16-dic) en un Forgejo/Gitea: repo = host/dueño/repo
            m = re.match(r'(.*)', mf.group(1) + '/' + mf.group(2).rstrip('/'))
        if m:
            r, a = release(m.group(1).rstrip('/'))
            if a and a['name'].lower().endswith('.zip'):
                dg = (a.get('digest') or '')
                e.update({'repo': m.group(1), 'version': r.get('tag_name'), 'url': a['browser_download_url'], 'archivo': a['name'], 'tam': a['size'],
                          'sha': dg[7:] if dg.startswith('sha256:') and re.fullmatch(r'[0-9a-f]{64}', dg[7:]) else None})
        # Si se puede, se añade solo al launcher (sin esperar al Admin).
        if e.get('url') and e.get('sha') and auto_mot:
            try:
                if bw_motor(mj, e):
                    bw.setdefault('hechos', []).append(clave); ya.add(clave); cambio = True
                    continue
            except Exception as ex: say('! BuildWatch: no se pudo añadir', e['nombre'], ex)
        pend.append(e)
    # Los motores con repositorio (los añadidos solos y los del Admin) se actualizan cuando su autor saca otra versión.
    # (20-dic) Las forks OCULTAS solo se actualizan cuando en el Admin se le da a «Actualizar ahora» (auto.actualizarYa);
    # las visibles, solas. Y si su repositorio se cierra (borrado o archivado) se apunta en auto.cerrado para el Admin.
    for b in (mj.get('botones', []) if auto_mot else []):
        a = b.get('auto') or {}
        if not a.get('repo') or b.get('fijo'): continue  # «fijo»: versión elegida a mano (AURA para GTX), no se toca
        ya_pedida = bool(a.pop('actualizarYa', None))
        if ya_pedida: cambio = True
        est = repo_estado(a['repo'])
        if est and a.get('cerrado') != est:
            a['cerrado'] = est; a['cerradoFecha'] = ahora(); cambio = True
            say('! Repositorio', est + ':', b.get('nombre'), a['repo'])
        elif not est and a.get('cerrado'):
            a.pop('cerrado', None); a.pop('cerradoFecha', None); cambio = True
        if est == 'borrado': continue
        if b.get('oculto') and not ya_pedida:
            say('Fork oculta (solo con «Actualizar ahora»):', b.get('nombre')); continue
        if a['repo'].count('/') >= 2:  # (25-dic) GTA Hub: se apunta su enlace y su SHA-256; no se copia en nuestro GitHub
            try:
                if forja_pon(b, a, forja_autor(*a['repo'].split('/', 1), estables=bool(a.get('soloEstables')), hasta=a.get('hasta')), ya_pedida): cambio = True; say('Fork actualizada (de su página):', b.get('nombre'), a['version'])
            except Exception as ex: say('! No se pudo mirar la página de', b.get('nombre'), ex)
            continue
        try:
            r, asset = release(a['repo'])
            # (22-dic) En un Forgejo, la misma versión se rehace si se puso otro .zip (larp-more-better 0.8.1 se publicó con el «dropin»)
            rehacer = a['repo'].count('/') >= 2 and asset and a.get('zipAutor') != asset['name']
            if not r or not asset or (r.get('tag_name') == a.get('version') and not rehacer): continue
            dg = asset.get('digest') or ''
            e = {'clave': bw_clave(b.get('nombre')), 'nombre': b.get('acceso') or b.get('nombre'), 'marca': b.get('marca'), 'repo': a['repo'], 'version': r.get('tag_name'),
                 'url': asset['browser_download_url'], 'archivo': asset['name'], 'sha': dg[7:] if dg.startswith('sha256:') else None, 'web': a.get('web'), 'desc': ''}
            if e['sha'] and bw_motor(mj, e, b): cambio = True
        except Exception as ex: say('! BuildWatch: no se pudo actualizar', b.get('nombre'), ex)
    nuevo = {'hechos': sorted(set(bw.get('hechos', []))), 'pendientes': pend}
    if not cambio and {k: v for k, v in bw.items() if k != 'fecha'} == nuevo: return False
    nuevo['fecha'] = ahora()
    mj['buildwatch'] = nuevo
    return True


if __name__ == '__main__':
    main()
