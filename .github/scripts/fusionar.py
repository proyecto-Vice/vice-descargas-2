# Junta lo que cambió el robot con lo que se guardó mientras tanto (Admin, otra pasada): base, robot, actual -> actual.
# Por apartado: si solo cambió uno, se queda ese; si cambiaron los dos, en las listas con «id» se juntan elemento a elemento.
import json, sys
base, rob, act = (json.load(open(p, encoding='utf-8')) for p in sys.argv[1:4])
def lista(b, r, a):
    bi = {x.get('id'): x for x in b if isinstance(x, dict)}
    ai = {x.get('id'): x for x in a if isinstance(x, dict)}
    out = list(a)
    for x in r:
        if not isinstance(x, dict): continue
        i = x.get('id')
        if i not in bi:
            if i not in ai: out.append(x)                               # nuevo del robot
        elif x != bi[i] and i in ai and ai[i] == bi[i]:
            out[out.index(ai[i])] = x                                   # lo cambió solo el robot
    rid = {x.get('id') for x in r if isinstance(x, dict)}
    return [x for x in out if not (isinstance(x, dict) and x.get('id') in bi and x.get('id') not in rid and ai.get(x.get('id')) == bi[x.get('id')])]  # lo quitó el robot
def junta(b, r, a):
    if r == b: return a
    if a == b: return r
    if isinstance(r, list) and isinstance(a, list) and isinstance(b, list) and all(isinstance(x, dict) and 'id' in x for x in r + a): return lista(b, r, a)
    if isinstance(r, dict) and isinstance(a, dict) and isinstance(b, dict):
        o = {}
        for k in list(a.keys()) + [k for k in r if k not in a]:
            v = junta(b.get(k), r.get(k), a.get(k))
            if v is not None: o[k] = v
        return o
    return a  # los dos cambiaron lo mismo: gana lo que guardó el usuario
out = junta(base, rob, act)
crudo = open(sys.argv[3], encoding='utf-8').read()
open(sys.argv[3], 'w', encoding='utf-8', newline='\n').write(json.dumps(out, ensure_ascii=False, indent=2 if crudo.startswith('{\n  "') else 1))
print('fusionado')
