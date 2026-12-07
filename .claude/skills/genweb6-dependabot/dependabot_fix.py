#!/usr/bin/env python3
"""Corrige alertas Dependabot npm abiertas en los paquetes genweb6.

Por paquete:
  1. Comprueba working tree limpio, se pone en la rama de trabajo (develop o, si
     no existe, la rama por defecto) y hace pull --rebase.
  2. Lee las alertas abiertas (gh api). Las npm se agrupan por package-lock.
  3. Mira en el lockfile qué versiones hay instaladas: si ninguna es vulnerable,
     la alerta ya está corregida en la rama de trabajo (pendiente de release).
  4. Si el parche está en la misma major que lo instalado, sube la dependencia
     directa o el override de package.json a ^<última de esa línea>, regenera
     el lockfile (con --legacy-peer-deps si hace falta) y verifica.
  5. Commit + pull --rebase + push.

Lo que no puede resolverse sin riesgo (cambio de major, varias majors
vulnerables, ecosistemas no npm) se reporta como "manual".

Si el checkout está en otra rama distinta de la de trabajo, se usa un
git worktree temporal en la rama de trabajo (no se toca la rama del usuario).

Uso: dependabot_fix.py [--dry-run] [--no-push] [--only pkg1,pkg2] [--src DIR]
Salida: resumen JSON en stdout (los logs van a stderr).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

# <buildout>/.claude/skills/genweb6-dependabot/dependabot_fix.py -> <buildout>/src
SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "src")
SRC = os.path.normpath(SRC)
PACKAGES = [
    "genweb6.core", "genweb6.theme", "genweb6.upc", "genweb6.ens",
    "genweb6.esports", "genweb6.gpaq", "genweb6.patents",
    "genweb6.scholarship", "genweb6.tfemarket", "genweb6.serveistic",
    "genweb6.rrhh", "genweb6.guni", "genweb6.leia",
]


def log(*a):
    print(*a, file=sys.stderr)


def run(cmd, cwd, check=True):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)}\n{p.stdout[-2000:]}\n{p.stderr[-2000:]}")
    return p


# --- versiones -------------------------------------------------------------

def vparse(v):
    v = v.strip().lstrip("v")
    main, _, pre = v.partition("-")
    nums = [int(x) if x.isdigit() else 0 for x in re.split(r"\.", main)[:3]]
    nums += [0] * (3 - len(nums))
    # una pre-release es menor que la versión final
    return tuple(nums) + ((0, pre) if pre else (1, ""))


def in_range(version, rng):
    """rng con formato GitHub: '>= 7.0.0, < 7.1.0', '< 0.8.0', '= 1.2.3'."""
    v = vparse(version)
    for part in rng.split(","):
        m = re.match(r"\s*(>=|<=|>|<|=)\s*(\S+)", part)
        if not m:
            continue
        op, bound = m.group(1), vparse(m.group(2))
        ok = {">=": v >= bound, "<=": v <= bound, ">": v > bound,
              "<": v < bound, "=": v == bound}[op]
        if not ok:
            return False
    return True


def installed_versions(lock, name):
    out = set()
    for path, meta in lock.get("packages", {}).items():
        if path == f"node_modules/{name}" or path.endswith(f"/node_modules/{name}"):
            if "version" in meta:
                out.add(meta["version"])
    return out


def latest_in_major(name, patched, cwd):
    major = vparse(patched)[0]
    spec = f"^{patched}" if major > 0 else f">={patched} <{major + 1}.0.0"
    p = run(["npm", "view", f"{name}@{spec}", "version", "--json"], cwd)
    data = json.loads(p.stdout or "null")
    versions = data if isinstance(data, list) else [data]
    versions = [x for x in versions if x and "-" not in x]
    return max(versions, key=vparse) if versions else patched


# --- git -------------------------------------------------------------------

def work_branch(path):
    branches = run(["git", "branch", "-a", "--format=%(refname:short)"], path).stdout.split()
    if "develop" in branches or "origin/develop" in branches:
        return "develop"
    head = run(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], path, check=False)
    return head.stdout.strip().split("/", 1)[-1] if head.returncode == 0 else "master"


def repo_slug(path):
    url = run(["git", "remote", "get-url", "origin"], path).stdout.strip()
    return re.sub(r"\.git$", "", re.sub(r".*github\.com[:/]", "", url))


# --- npm -------------------------------------------------------------------

def regen_lock(cwd, has_node_modules):
    base = ["npm", "install", "--ignore-scripts", "--no-audit", "--no-fund"]
    flags = []
    p = run(base + ["--package-lock-only"], cwd, check=False)
    if p.returncode != 0 and "ERESOLVE" in (p.stdout + p.stderr):
        flags = ["--legacy-peer-deps"]
        p = run(base + ["--package-lock-only"] + flags, cwd, check=False)
    if p.returncode != 0:
        raise RuntimeError(f"npm install --package-lock-only falló:\n{p.stderr[-2000:]}")
    if has_node_modules:
        run(base + flags, cwd, check=False)  # sincronizar node_modules local
    return flags


def fix_manifest(repo, manifest_rel, alerts, dry_run):
    """Devuelve (cambios, ya_corregidas, manual) para un package-lock."""
    mdir = os.path.join(repo, os.path.dirname(manifest_rel))
    lock_path = os.path.join(repo, manifest_rel)
    pkg_path = os.path.join(mdir, "package.json")
    lock = json.load(open(lock_path))

    by_name = {}
    for a in alerts:
        by_name.setdefault(a["dependency"]["package"]["name"], []).append(a)

    plan, already, manual = [], [], []
    for name, al in sorted(by_name.items()):
        nums = sorted(a["number"] for a in al)
        inst = installed_versions(lock, name)
        vuln = {v for v in inst
                if any(in_range(v, a["security_vulnerability"]["vulnerable_version_range"]) for a in al)}
        if not vuln:
            already.append({"package": name, "installed": sorted(inst), "alerts": nums})
            continue
        patched = [a["security_vulnerability"]["first_patched_version"] for a in al]
        if any(p is None for p in patched):
            manual.append({"package": name, "alerts": nums, "reason": "sin versión parcheada publicada"})
            continue
        target_min = max((p["identifier"] for p in patched), key=vparse)
        majors = {vparse(v)[0] for v in vuln}
        if len(majors) > 1 or vparse(target_min)[0] not in majors:
            manual.append({"package": name, "alerts": nums, "installed": sorted(vuln),
                           "patched": target_min,
                           "reason": "el parche implica cambio de major o hay varias majors vulnerables"})
            continue
        target = latest_in_major(name, target_min, mdir)
        plan.append({"package": name, "from": sorted(vuln), "to": target, "alerts": nums,
                     "ranges": [a["security_vulnerability"]["vulnerable_version_range"] for a in al]})

    if not plan or dry_run:
        return plan, already, manual

    raw = open(pkg_path).read()
    indent = len(re.search(r'\n( +)"', raw).group(1)) if re.search(r'\n( +)"', raw) else 2
    pkg = json.loads(raw)
    for item in plan:
        spec = f"^{item['to']}"
        direct = [s for s in ("dependencies", "devDependencies") if item["package"] in pkg.get(s, {})]
        if direct:
            for s in direct:
                pkg[s][item["package"]] = spec
            item["where"] = "+".join(direct)
            pkg.get("overrides", {}).pop(item["package"], None)
        else:
            pkg.setdefault("overrides", {})[item["package"]] = spec
            item["where"] = "overrides"
    open(pkg_path, "w").write(json.dumps(pkg, indent=indent, ensure_ascii=False) + "\n")

    flags = regen_lock(mdir, os.path.isdir(os.path.join(mdir, "node_modules")))
    lock = json.load(open(lock_path))
    ok_plan = []
    for item in plan:
        still = [v for v in installed_versions(lock, item["package"])
                 if any(in_range(v, r) for r in item["ranges"])]
        if still:
            manual.append({"package": item["package"], "alerts": item["alerts"],
                           "reason": f"tras el override siguen versiones vulnerables: {still}"})
        else:
            item["installed_now"] = sorted(installed_versions(lock, item["package"]))
            item["npm_flags"] = flags
            ok_plan.append(item)
    if not ok_plan:
        run(["git", "checkout", "--", os.path.relpath(pkg_path, repo), manifest_rel], repo)
    return ok_plan, already, manual


def process(name, args):
    checkout = os.path.join(args.src, name)
    res = {"package": name, "status": "ok", "changes": [], "already_fixed": [],
           "manual": [], "other_ecosystems": []}
    if not os.path.isdir(os.path.join(checkout, ".git")):
        res["status"] = "missing"
        return res
    run(["git", "fetch", "-q", "origin"], checkout)
    branch = work_branch(checkout)
    res["branch"] = branch
    current = run(["git", "branch", "--show-current"], checkout).stdout.strip()
    if current == branch:
        # Estamos en la rama de trabajo: se trabaja en el propio checkout.
        if run(["git", "status", "--porcelain"], checkout).stdout.strip():
            res["status"] = "dirty"  # no tocamos nada con cambios locales
            return res
        return _process_in(checkout, res, args)
    # Otra rama (p. ej. organs en `rendimiento`): worktree temporal en la rama
    # de trabajo para no tocar el checkout ni la rama actual del usuario.
    tmp = tempfile.mkdtemp(prefix=f"dependabot-{name}-")
    os.rmdir(tmp)
    run(["git", "worktree", "add", "-q", tmp, branch], checkout)
    res["worktree"] = True
    try:
        return _process_in(tmp, res, args)
    finally:
        run(["git", "worktree", "remove", "--force", tmp], checkout, check=False)


def _process_in(path, res, args):
    branch = res["branch"]
    run(["git", "pull", "-q", "--rebase", "origin", branch], path)

    slug = repo_slug(path)
    p = run(["gh", "api", "--paginate", f"repos/{slug}/dependabot/alerts?state=open&per_page=100"], path)
    alerts = json.loads(p.stdout) if p.stdout.strip() else []
    res["repo"] = slug
    res["default_branch"] = json.loads(run(["gh", "api", f"repos/{slug}"], path).stdout)["default_branch"]

    npm_by_manifest = {}
    for a in alerts:
        eco = a["dependency"]["package"]["ecosystem"]
        if eco == "npm" and a["dependency"]["manifest_path"].endswith("package-lock.json"):
            npm_by_manifest.setdefault(a["dependency"]["manifest_path"], []).append(a)
        else:
            res["other_ecosystems"].append({
                "alert": a["number"], "ecosystem": eco,
                "package": a["dependency"]["package"]["name"],
                "manifest": a["dependency"]["manifest_path"],
                "range": a["security_vulnerability"]["vulnerable_version_range"],
                "patched": (a["security_vulnerability"]["first_patched_version"] or {}).get("identifier"),
                "severity": a["security_advisory"]["severity"],
                "summary": a["security_advisory"]["summary"]})

    for manifest, al in npm_by_manifest.items():
        try:
            ch, already, manual = fix_manifest(path, manifest, al, args.dry_run)
        except Exception as e:  # noqa
            run(["git", "checkout", "--", "."], path, check=False)
            res["manual"].append({"manifest": manifest, "reason": f"error: {e}"})
            continue
        for c in ch:
            c["manifest"] = manifest
        res["changes"] += ch
        res["already_fixed"] += already
        res["manual"] += manual

    if res["changes"] and not args.dry_run:
        parts = [f"{c['package']} {', '.join(c['from'])} → {c['to']}" for c in res["changes"]]
        nums = sorted({n for c in res["changes"] for n in c["alerts"]})
        msg = f"[FIX] Dependabot: {'; '.join(parts)} (alertas {', '.join('#%d' % n for n in nums)})"
        run(["git", "add", "-A"], path)
        run(["git", "commit", "-q", "-m", msg], path)
        res["commit_message"] = msg
        if not args.no_push:
            run(["git", "pull", "-q", "--rebase", "origin", branch], path)
            run(["git", "push", "-q", "origin", f"HEAD:{branch}"], path)
            res["pushed"] = True
        res["commit"] = run(["git", "rev-parse", "--short", "HEAD"], path).stdout.strip()
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--src", default=SRC, help="directorio con los paquetes (por defecto <buildout>/src)")
    args = ap.parse_args()
    pkgs = [p.strip() for p in args.only.split(",") if p.strip()] or PACKAGES
    results = []
    for name in pkgs:
        log(f"== {name}")
        try:
            results.append(process(name, args))
        except Exception as e:  # noqa
            results.append({"package": name, "status": "error", "error": str(e)})
        log(f"   {results[-1].get('status')} changes={len(results[-1].get('changes', []))}")
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
