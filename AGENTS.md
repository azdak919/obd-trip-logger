# AGENTS.md — obd-trip-logger

> Instructions pour agents IA (Grok, Claude, Cursor, Codex, etc.).

## ⛔ RÈGLE DURE — branche + tests avant `main`

Si le dépôt est cloné sous `VisualCode/`, la source de vérité est
[`../GIT-AND-TEST-SAFETY.md`](../GIT-AND-TEST-SAFETY.md). En résumé :

1. Baseline locale sur `main` **avant** de créer la branche (repro / smoke).
2. Branche `fix|feat|chore/...` → **vérif locale** verte → push → **PR**.
3. **Lien PR cliquable** dans la réponse (l’humain regarde, puis dit **merge and delete**).
4. Merger **seulement** sur cet ordre, checks CI verts :
   `gh pr merge <N> --merge --delete-branch`.
   Exception : PR qui ne touche que des tests, CI vert.

**Push ≠ livré.** Ne pas merger sans ordre humain.

Identité des commits : Charles Tison `<charles.tison.1@ulaval.ca>` (réglée dans ce dépôt).

## Quality Gate

- Workflow : `.github/workflows/verification.yml` nommé **Vérification** (job **`test`**).
- Local avant push :
  `python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`, puis `.venv/bin/pytest`.
- Pas de Playwright : les pages sont vérifiées par les tests Python (API, HTML hors ligne)
  et à l’œil (capture d’écran) quand le CSS ou `web/charts.js` change.

## Carte / contexte projet

Enregistreur de trajet OBD-II **en lecture seule**, logiciel libre (GPL-2.0-or-later), pour
Linux et adaptateur ELM327 Bluetooth sur `/dev/rfcomm0`. Python (python-obd, pandas, Rich),
graphiques uPlot copiés dans `web/vendor/uplot/`, serveur stdlib (`src/dashboard.py`).
Profils de véhicule dans `config/profiles/` (`generic` par défaut).

Ne pas casser :

- **Lecture seule.** `READ_ONLY_MODES` dans `src/logger.py` (modes 01, 03, 07). Jamais de
  mode 04 (effacer les codes), 08 ni d’écriture. Les tests le vérifient.
- Le CSV est écrit et vidé sur disque à chaque ligne (résistance aux pannes).
- Le rapport HTML reste autonome et fonctionne hors ligne (pas de CDN).
- `logs/` n’est jamais commité (données de trajet).
- Licence : rien d’incompatible avec la GPL-2.0-only de python-obd (donc pas de code GPL-3/AGPL-3).

## Dépannage (lire d'abord)

Quand l'humain dit que « ça ne marche pas » :

1. Journaux de session : `~/.local/share/obd-trip-logger/trips/diagnostics/*.log`
   (copie installée) ou `logs/diagnostics/` (dépôt). Un fichier par lancement ; le
   handshake python-obd y est en DEBUG, puis bilan toutes les 5 min (débit, PID vides,
   temps de réponse par PID), reconnexions et tracebacks.
2. `diagnose_*.txt` au même endroit (`obd-trip-logger diagnose`) : Bluetooth, groupe
   dialout, adaptateur, profil, versions, fin du dernier journal.
3. Chaque trajet : `trip_*.csv` + `trip_*.json` (état, codes, PID non pris en charge).
4. La copie installée ne suit pas le dépôt : après un correctif, relancer
   `packaging/install.sh` (le fichier `app/VERSION` dit quel commit tourne ; le profil
   choisi est dans `~/.local/share/obd-trip-logger/profile`).

## Ledger (optionnel)

Dettes techniques volontaires — une ligne à la fois, avec OK humain.
