# AGENTS.md — subaru-telemetry

> Instructions pour agents IA (Grok, Claude, Cursor, Codex, etc.).

## ⛔ RÈGLE DURE — branche + tests avant `main`

**Source de vérité multi-outils :**
[`../GIT-AND-TEST-SAFETY.md`](../GIT-AND-TEST-SAFETY.md)
(ou chemin absolu `VisualCode/GIT-AND-TEST-SAFETY.md`).

**Interdit** : commit/push non testé sur `main`.

**Obligatoire** :

1. Baseline locale sur `main` **avant** de créer la branche (repro / smoke).
2. Branche `fix|feat|chore/...` → **vérif locale** verte → push → **PR**.
3. **Lien PR cliquable** dans la réponse (l’humain regarde, puis dit **merge and delete**).
4. Merger **seulement** sur cet ordre, checks CI verts :
   `gh pr merge <N> --merge --delete-branch`.
   Exception : PR qui ne touche que des tests, CI vert (GIT-AND-TEST-SAFETY §2c).

**Push ≠ livré.** Ne pas merger sans ordre humain.

Identité des commits : Charles Tison `<charles.tison.1@ulaval.ca>` (réglée dans ce dépôt).

## Quality Gate

- Workflow : `.github/workflows/verification.yml` nommé **Vérification** (job **`test`**).
- Local avant push :
  `python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`, puis `.venv/bin/pytest`.
- Pas de Playwright : les pages sont vérifiées par les tests Python (API, HTML hors ligne)
  et à l’œil (capture d’écran) quand le CSS ou `web/charts.js` change.

## Carte / contexte projet

Enregistreur OBD-II **en lecture seule** pour une Subaru Impreza 2014 (FB20), adaptateur
ELM327 Bluetooth sur `/dev/rfcomm0`, Fedora. Python (python-obd, pandas), pages HTML sans
dépendance (`web/`), serveur stdlib (`src/dashboard.py`).

Ne pas casser :

- **Lecture seule.** `READ_ONLY_MODES` dans `src/logger.py` (modes 01, 03, 07). Jamais de
  mode 04 (effacer les codes), 08 ni d’écriture. Les tests le vérifient.
- Le CSV est écrit et vidé sur disque à chaque ligne (résistance aux pannes).
- Le rapport HTML reste autonome et fonctionne hors ligne (pas de CDN).
- `logs/` n’est jamais commité (données de trajet).

## Ledger (optionnel)

Dettes techniques volontaires — une ligne à la fois, avec OK humain.
