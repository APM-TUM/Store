#!/usr/bin/env python3
"""Genera versiones.json leyendo el versionCode/versionName REAL de cada APK publicado en los Releases de este repo.
Solo vuelve a descargar un APK si cambio (id / fecha / tamano). Sin listas que mantener: el paquete sale del propio APK."""
import glob, json, os, re, shutil, subprocess, sys, tempfile

REPO = os.environ["GITHUB_REPOSITORY"]
SALIDA = os.environ.get("SALIDA", "versiones.json")


def sh(cmd, check=True):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:4])}... fallo: {r.stderr.strip()[:300]}")
    return r.stdout


def buscar_aapt():
    for nombre in ("aapt2", "aapt"):
        if shutil.which(nombre):
            return [shutil.which(nombre)]
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or "/usr/local/lib/android/sdk"
    c = sorted(glob.glob(os.path.join(sdk, "build-tools", "*", "aapt2")))
    if c:
        return [c[-1]]
    raise RuntimeError("No hay aapt2 ni aapt en el runner")


def leer_apk(aapt, ruta):
    out = sh(aapt + ["dump", "badging", ruta])
    m = re.search(r"package: name='([^']+)' versionCode='(\d+)'(?: versionName='([^']*)')?", out)
    if not m:
        raise RuntimeError("badging sin package/versionCode")
    return m.group(1), int(m.group(2)), (m.group(3) or str(m.group(2)))


def main():
    previo = {}
    if os.path.exists(SALIDA):
        try:
            previo = json.load(open(SALIDA, encoding="utf-8")).get("_assets", {})
        except Exception:
            previo = {}

    lineas = sh(["gh", "api", "--paginate", f"repos/{REPO}/releases?per_page=100", "--jq", ".[] | tojson"]).splitlines()
    releases = [json.loads(l) for l in lineas if l.strip()]

    aapt = None
    assets, errores = {}, []
    tmp = tempfile.mkdtemp()
    for rel in releases:
        if rel.get("draft"):
            continue
        for a in rel.get("assets", []):
            if not a["name"].lower().endswith(".apk"):
                continue
            clave = f'{rel["tag_name"]}/{a["name"]}'
            firma = f'{a["id"]}:{a.get("updated_at","")}:{a.get("size",0)}'
            p = previo.get(clave)
            if p and p.get("firma") == firma and p.get("paquete"):
                assets[clave] = p                       # no cambio: no se descarga nada
                continue
            try:
                if aapt is None:
                    aapt = buscar_aapt()
                sh(["gh", "release", "download", rel["tag_name"], "-R", REPO, "-p", a["name"], "-D", tmp, "--clobber"])
                paquete, code, nombre = leer_apk(aapt, os.path.join(tmp, a["name"]))
                assets[clave] = {"firma": firma, "paquete": paquete, "code": code, "name": nombre}
                print(f"leido {clave}: {paquete} {code} {nombre}")
            except Exception as e:
                errores.append(f"{clave}: {e}")
                if p and p.get("paquete"):
                    assets[clave] = p                   # si falla, se conserva lo ultimo que se sabia
            finally:
                try: os.remove(os.path.join(tmp, a["name"]))
                except OSError: pass

    mejores = {}
    for v in assets.values():
        if v["paquete"] not in mejores or v["code"] > mejores[v["paquete"]]["code"]:
            mejores[v["paquete"]] = {"code": v["code"], "name": v["name"]}

    res = dict(sorted(mejores.items()))
    res["_assets"] = dict(sorted(assets.items()))
    nuevo = json.dumps(res, indent=1, ensure_ascii=False) + "\n"
    viejo = open(SALIDA, encoding="utf-8").read() if os.path.exists(SALIDA) else ""
    if nuevo != viejo:
        open(SALIDA, "w", encoding="utf-8").write(nuevo)
        print("versiones.json actualizado")
    else:
        print("sin cambios")
    for e in errores:
        print("AVISO:", e, file=sys.stderr)
    if not mejores:
        sys.exit("No se encontro ningun APK en los releases")


main()
