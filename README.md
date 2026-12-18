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
