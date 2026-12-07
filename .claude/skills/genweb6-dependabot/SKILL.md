---
name: genweb6-dependabot
description: Revisa y corrige las alertas Dependabot abiertas de los paquetes genweb6 clonados en este buildout (core, theme, upc…), hace commit y push en su rama de trabajo y avisa de qué paquetes han cambiado para generar eggs nuevos. Para genweb6.organs usar genweb6-organs-dependabot. Usar cuando se pida arreglar/revisar alertas de Dependabot o vulnerabilidades de dependencias en genweb6.
---

# Alertas Dependabot en paquetes genweb6 (desde organs6.buildout)

Mismo script que en `genweb6.buildout`. Trabaja sobre `<buildout>/src/<paquete>`; aquí solo están clonados algunos (`genweb6.core`, `genweb6.theme`, `genweb6.upc`…), el resto sale como `missing` y no se toca. Ojo: son clones distintos de los de `genweb6.buildout`, pero el repo remoto es el mismo, así que basta con lanzarlo en uno de los dos buildouts.

## Requisitos (comprobar antes de lanzar)

- `gh auth status` correcto, con acceso a `UPCnet` y permiso de *security alerts* en los repos (si `gh api …/dependabot/alerts` da 403/404, avisa al usuario).
- Permiso de push y `node`/`npm` instalados.

## Pasos

1. Desde la raíz del buildout (timeout alto):
   ```
   python3 "$(git rev-parse --show-toplevel)/.claude/skills/genweb6-dependabot/dependabot_fix.py"
   ```
   Opciones: `--dry-run`, `--no-push`, `--only genweb6.core,genweb6.upc`, `--src DIR`.

2. Comportamiento (rama de trabajo, worktree temporal si el checkout está en otra rama, qué se corrige solo y qué queda `manual`): igual que en la skill de `genweb6.buildout`; resumen en la cabecera de `dependabot_fix.py`.

3. `manual` / `other_ecosystems`: no forzar cambios de major en transitivas (p. ej. `glob` de grunt); no tocar pip/`setuptools` sin preguntar. Commits en castellano `[FIX] Dependabot: …`, sin `Co-Authored-By`, `pull --rebase` antes del push.

4. Informe final en castellano: primero **paquetes con cambios subidos → generar eggs nuevos** (commit, de → a, alertas); luego ya corregidos pendientes de release, decisiones manuales y saltados (`dirty`/`missing`/`error`).
