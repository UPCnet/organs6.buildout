---
name: genweb6-organs-dependabot
description: Revisa y corrige las alertas Dependabot abiertas de genweb6.organs, hace commit y push en develop sin tocar la rama local en curso y avisa si hay que generar egg nuevo. Usar cuando se pida arreglar/revisar alertas de Dependabot o vulnerabilidades de dependencias en genweb6.organs.
---

# Alertas Dependabot en genweb6.organs

Paquete: `<buildout>/src/genweb6.organs` (repo `UPCnet/genweb6.organs`, rama de trabajo `develop`, rama por defecto `master`).

Reutiliza el script de la skill `genweb6-dependabot` de este mismo buildout (`.claude/skills/genweb6-dependabot/dependabot_fix.py`); la lógica es la misma, ver su `SKILL.md`.

## Requisitos

- `gh auth status` correcto, con permiso de *security alerts* y de push en `UPCnet/genweb6.organs` (si `gh api …/dependabot/alerts` da 403/404, avisa al usuario).
- `node`/`npm` instalados.

## Pasos

1. Desde la raíz del buildout (timeout alto):
   ```
   python3 "$(git rev-parse --show-toplevel)/.claude/skills/genweb6-dependabot/dependabot_fix.py" --only genweb6.organs
   ```
   Añade `--dry-run` si solo se quiere revisar, `--no-push` si no se quiere subir.

2. Es habitual estar en otra rama de organs con trabajo a medias. En ese caso el script trabaja en un `git worktree` temporal sobre `develop` (commit, `pull --rebase`, push, y borra el worktree): el checkout y la rama actual no se tocan, solo avanza el `develop` local. Si se está en `develop` con cambios sin commit, devuelve `dirty` y no hace nada: díselo al usuario.

3. `manual` / `other_ecosystems`: no forzar cambios de major en transitivas de grunt; no tocar pip/`setuptools` sin preguntar. Commits en castellano `[FIX] Dependabot: …`, sin `Co-Authored-By`.

4. Informe final en castellano:
   - **Cambios subidos → generar egg nuevo de genweb6.organs**: commit, de → a, alertas. Primero y bien visible.
   - **Ya corregido en develop, pendiente de release** (alertas abiertas porque Dependabot mira `master`).
   - **Requiere decisión manual**, con el motivo.
   - Si no había nada, dilo en una línea.
