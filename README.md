# Voyant Teams

Pilote le voyant USB **Plantronics Status Indicator** (Blynclight Plus rebrandé, VID 047F / PID D005)
selon l'état de Microsoft Teams, ou à la main. 100 % local.

> Projet en cours de construction, étape par étape.

## Étape 1 — Test matériel

Prérequis : Windows 11, Python 3.11 ou plus récent, voyant branché,
**application officielle Plantronics Status Indicator fermée** (y compris dans la zone de notification).

```powershell
git clone https://github.com/theophilebersier/voyant-teams-RGB-plantronics.git voyant-teams
cd voyant-teams
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python tools\hardware_test.py
```

Le voyant doit passer en rouge, vert, bleu, jaune, blanc, blanc atténué, puis s'éteindre.
Copiez toute la sortie de la console et renvoyez-la.

Si `Activate.ps1` est bloqué par la stratégie d'exécution, utilisez directement
`.\.venv\Scripts\python.exe tools\hardware_test.py` (après `.\.venv\Scripts\pip.exe install -r requirements.txt`).

### Correctif Windows (constaté à l'étape 1)

`busylight-core` 2.5.0 envoie un paquet de 10 octets sous Windows alors que le voyant
attend exactement 9 octets (`OutputReportByteLength = 9`, mesuré avec `tools/hid_probe.py`).
Le voyant ignore alors la commande sans erreur. Le projet utilise donc
`voyant_teams.hid_driver.StatusIndicatorCorrige`, qui garde le format de commande de la
bibliothèque mais envoie 9 octets et vérifie que l'écriture est complète.

## Étape 2 — Diagnostic Teams

```powershell
git pull
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\python.exe tools\diagnostic.py
```

Options : `--process`, `--registry [--watch N]`, `--teams-api [--seconds N] [--pair]`.
`--pair` demande l'appairage à Teams pendant une réunion : acceptez la fenêtre de Teams ;
le token est enregistré dans `%APPDATA%\VoyantTeams\config.json`.

## Tests (sans voyant)

```powershell
.\.venv\Scripts\pip.exe install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
```
