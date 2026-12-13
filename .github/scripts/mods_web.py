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
import hashlib, html, io, json, os, re, subprocess, sys, time, urllib.error, urllib.request, zipfile
from datetime import datetime, timezone

WEB = 'https://gta6-mods.fr/es/'
REPO = os.environ.get('GITHUB_REPOSITORY', 'santhysanthy/vice-descargas-2')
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


def tarjetas(slug):
    # Mods de un apartado: [(url, titulo, foto)], todas sus páginas.
    out, vistos, p = [], set(), 1
    while p <= 30:
        t = web(WEB + 'categoria/' + slug + '/' + ('' if p == 1 else 'list/change-page/p/%d/' % p))
        if not t: break
        nuevos = 0
        for m in re.finditer(r'<a href="(https://gta6-mods\.fr/es/[a-z0-9\-]+/)">\s*<img alt="([^"]*)"[^>]*?data-src="([^"]+)"', t):
            url, tit, img = m.group(1), html.unescape(m.group(2)).strip(), m.group(3)
            if url in vistos: continue
            vistos.add(url); nuevos += 1
            out.append((url, tit, re.sub(r'-\d+x\d+(\.\w+)$', r'\1', img)))
        if nuevos == 0 or ('change-page/p/%d/' % (p + 1)) not in t: break
        p += 1
    return out


def pagina(url):
    t = web(url) or ''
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


def release(repo):
    rs = get('https://api.github.com/repos/%s/releases?per_page=10' % repo, api=True)
    if not rs: return None, None
    for r in json.loads(rs):
        if r.get('draft'): continue
        bueno = [a for a in r.get('assets', []) if a['name'].lower().endswith(('.zip', '.asi', '.dll', '.luau'))
                 and not re.search(r'source|src|linux|mac|debug|symbols|pdb', a['name'], re.I)]
        if bueno:
            bueno.sort(key=lambda a: (0 if re.search(r'win|x64', a['name'], re.I) else 1, a['size']))
            return r, bueno[0]
    return None, None


def necesita(b):
    t = b.decode('latin-1')
    if 'vise_plugin_init' in t: return 'vise'
    if 'vicehook.dll' in t.lower(): return 'kerosene'
    return None


def preparar(nombre, b):
    # -> (zip en el orden del launcher, requiere[], motivo si no se puede)
    z = None
    if nombre.lower().endswith('.zip'):
        try: z = zipfile.ZipFile(io.BytesIO(b))
        except Exception: return None, None, 'zip roto'
        files = [(i.filename.replace('\\', '/'), i) for i in z.infolist() if not i.is_dir()]
    else:
        files = [(nombre, None)]
    leer = (lambda i: z.read(i)) if z else (lambda i: b)
    nombres = [n for n, _ in files]
    if any(re.search(r'\.(exe|msi|bat|cmd|ps1|vbs|scr)$', n, re.I) for n in nombres):
        return None, None, 'trae programas o instaladores'
    if any(CARGADORES.search(n) for n in nombres):
        return None, None, 'trae un cargador que choca con otros mods'
    if any(re.search(r'\.(rpf|pak|ucas|utoc)$', n, re.I) for n in nombres):
        return None, None, 'trae archivos de datos del juego'
    utiles = [(n, i) for n, i in files if re.search(r'\.(asi|dll|luau|lua|ini|json|txt|cfg|toml|png|jpg|webp|wav|ogg|mp3)$', n, re.I)]
    codigo = [(n, i) for n, i in utiles if re.search(r'\.(asi|dll|luau)$', n, re.I)]
    if not codigo: return None, None, 'no trae ningún .asi, .dll ni script'
    pre = os.path.commonprefix([n for n, _ in utiles])
    pre = pre[:pre.rfind('/') + 1] if '/' in pre else ''
    req = set()
    for n, i in codigo:
        if n.lower().endswith('.luau'): req.add('vise')
        else:
            r = necesita(leer(i))
            if r: req.add(r)
            elif n.lower().endswith('.asi'): req.add('kerosene')  # .asi suelto: lo carga ViceHook (viene con Kerosene)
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
    r = subprocess.run(['gh', 'release', 'upload', 'motores', p, '-R', REPO, '--clobber'], capture_output=True, text=True)
    if r.returncode != 0: raise Exception('no se pudo subir ' + nombre + ': ' + r.stderr.strip())
    return 'https://github.com/%s/releases/download/motores/%s' % (REPO, nombre)


def idde(s):
    s = re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')
    return (s[:40].strip('-') or 'mod') + '-web'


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
    for slug, cat in APARTADOS.items():
        try: cards = tarjetas(slug)
        except Exception as e: say('!', slug, e); continue
        say('==', cat, len(cards), 'mods en la web')
        for url, tit, foto in cards:
            st = estado['mods'].get(url)
            # los que no se podían se vuelven a mirar cada semana (puede que el autor saque release)
            if st and st.get('estado') == 'ya estaba': continue
            if st and st.get('estado') == 'no se puede' and (datetime.now(timezone.utc) - datetime.fromisoformat(st.get('mirado', '2000-01-01T00:00:00+00:00'))).days < 7: continue
            try:
                if mirar(url, tit, foto, cat, st, mods, conocidos, titulos, estado): cambios += 1
            except Exception as e: say('!', tit, e)
    try:
        if viper(mj): cambios += 1
    except Exception as e: say('! VIper', e)
    try:
        if buildwatch(mj): cambios += 1
    except Exception as e: say('! BuildWatch', e)
    say('cambios:', cambios)
    if PRUEBA: return
    estado['mirado'] = ahora()
    json.dump(estado, open(ESTADO, 'w', encoding='utf-8', newline='\n'), ensure_ascii=False, indent=2)
    if cambios: open(MOTORES, 'w', encoding='utf-8', newline='\n').write(json.dumps(mj, ensure_ascii=False, indent=2))


def mirar(url, tit, foto, cat, st, mods, conocidos, titulos, estado):
    def marca(e, **kw):
        d = {'titulo': tit, 'estado': e, 'mirado': ahora()}
        d.update(kw); estado['mods'][url] = d
        say('  ' + tit + ': ' + e + (' (' + kw['motivo'] + ')' if kw.get('motivo') else ''))
        return e == 'añadido'
    nuevo = not (st and st.get('estado') == 'añadido')
    if not nuevo and (datetime.now(timezone.utc) - datetime.fromisoformat(st.get('mirado', '2000-01-01T00:00:00+00:00'))).total_seconds() < 20 * 3600: return False
    if nuevo and norm(tit) in titulos: return marca('ya estaba')
    reps, desc = pagina(url)
    # El repo del mod: el que más sale, pero antes el que se llama como el mod (la página puede enlazar VISE, Kerosene...).
    reps = sorted(reps.items(), key=lambda x: -(x[1] + (1000 if norm(x[0].split('/')[1]) in norm(tit) or norm(tit) in norm(x[0].split('/')[1]) else 0)))
    if not reps: return marca('no se puede', motivo='sin GitHub: solo se baja desde la web')
    repo = None
    for r, n in reps[:4]:
        info = get('https://api.github.com/repos/' + r, api=True)
        if info: repo = json.loads(info)['full_name']; break
    if not repo: return marca('no se puede', motivo='su GitHub no existe')
    if nuevo and repo.lower() in conocidos: return marca('ya estaba', repo=repo)
    rel, asset = release(repo)
    if not rel: return marca('no se puede', repo=repo, motivo='sin release descargable')
    if not nuevo and st.get('tag') == rel['tag_name']:
        st['mirado'] = ahora(); return False
    zb, req, motivo = preparar(asset['name'], get(asset['browser_download_url'], raw=True))
    if motivo: return marca('no se puede', repo=repo, tag=rel['tag_name'], motivo=motivo)
    mid = st['id'] if not nuevo else idde(tit)
    if nuevo:
        while any(m['id'] == mid for m in mods): mid += '2'
    nombre = 'mod-%s-%s.zip' % (mid, datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
    link = subir(nombre, zb)
    nota = {'vise': ' Necesita VISE (se activa solo).', 'kerosene': ' Necesita Kerosene (se activa solo, trae ViceHook).'}
    d = 'Solo versiones larp. ' + ((desc[:220].rstrip() + ('…' if len(desc) > 220 else '')) if desc else 'Mod de la web de mods.') + ''.join(nota[r] for r in req)
    e = next((m for m in mods if m['id'] == mid), None)
    if e is None: e = {'id': mid}; mods.append(e)
    e.update({'nombre': tit[:60], 'descripcion': d, 'destino': 'motor', 'activo': True, 'url': link,
              'sha': hashlib.sha256(zb).hexdigest(), 'tam': len(zb), 'archivo': nombre,
              'fecha': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'categoria': cat, 'foto': foto,
              'origen': {'web': url, 'repo': repo, 'tag': rel['tag_name']}})
    if req: e['requiere'] = req
    if re.search(r'\b(menu|menú|trainer)\b', tit, re.I): e['tambien'] = ['Menús']
    conocidos.add(repo.lower()); titulos.add(norm(tit))
    return marca('añadido', id=mid, repo=repo, tag=rel['tag_name'])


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


if __name__ == '__main__':
    main()


# BuildWatch (buildwatch.online): si el #1 de NVIDIA o de AMD es un motor que el launcher no tiene, se apunta en
# motores.json["buildwatch"]["pendientes"]. NO se añade solo: el Admin lo enseña y lo añade si el dueño dice que sí.
BW_URL = 'https://buildwatch.online/builds.js'
BW_YA = {'gimzzy', 'victoryxmem', 'vodka', 'whiplash'}  # los que ya lleva el launcher con otro nombre de botón


def bw_clave(nombre):
    return re.sub(r'[^a-z0-9]', '', re.split(r'\s*\(', (nombre or '').lower())[0])


def buildwatch(mj):
    s = get(BW_URL)
    if not s: return False
    d = json.loads(s[s.index('{'):s.rindex('}') + 1])
    bw = mj.get('buildwatch') or {}
    ya = set(BW_YA) | set(bw.get('hechos', []))
    for b in mj.get('botones', []):
        ya.add(bw_clave(b.get('nombre'))); ya.add(bw_clave(b.get('id')))
    cand = [p for p in d.get('projects', []) if not p.get('comingSoon') and p.get('status') == 'Playable'
            and p.get('verified') and (p.get('os') or 'windows') == 'windows' and isinstance(p.get('score'), (int, float))]
    cand.sort(key=lambda p: -p['score'])  # estable: con empate, el orden de la web
    pend = []
    for marca in ('nvidia', 'amd'):
        top = next((p for p in cand if marca in ([p['vendor']] if isinstance(p.get('vendor'), str) else p.get('vendor') or [])), None)
        if not top: continue
        clave = bw_clave(top.get('name'))
        say('BuildWatch #1', marca.upper() + ':', top.get('name'), top.get('score'), '(ya está)' if clave in ya else '(NUEVO)')
        if clave in ya or any(x['clave'] == clave for x in pend): continue
        e = {'clave': clave, 'nombre': re.split(r'\s*\(', top['name'])[0].strip(), 'titulo': top.get('name'), 'autor': top.get('author'),
             'marca': marca.upper(), 'nota': top.get('score'), 'web': top.get('url'), 'desc': (top.get('desc') or '')[:300]}
        m = re.match(r'https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9._-]+)', top.get('url') or '')
        if m:
            r, a = release(m.group(1).rstrip('/'))
            if a and a['name'].lower().endswith('.zip'):
                dg = (a.get('digest') or '')
                e.update({'repo': m.group(1), 'version': r.get('tag_name'), 'url': a['browser_download_url'], 'archivo': a['name'], 'tam': a['size'],
                          'sha': dg[7:] if dg.startswith('sha256:') and re.fullmatch(r'[0-9a-f]{64}', dg[7:]) else None})
        pend.append(e)
    nuevo = {'hechos': bw.get('hechos', []), 'pendientes': pend}
    if {k: v for k, v in bw.items() if k != 'fecha'} == nuevo: return False
    nuevo['fecha'] = ahora()
    mj['buildwatch'] = nuevo
    return True
