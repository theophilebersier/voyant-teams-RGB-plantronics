"""Étape 2 — Diagnostic des sources de présence Teams disponibles sur ce PC.

Sources testées, indépendamment :

  --process   : Teams est-il lancé ? (ms-teams.exe / Teams.exe)
  --registry  : usage micro/caméra lu dans le registre Windows (CapabilityAccessManager)
  --audio     : sessions audio de capture (micro) ouvertes, par programme (WASAPI)
  --logs      : lignes de changement de statut dans les journaux de Teams
  --teams-api : API locale de Teams (WebSocket ws://127.0.0.1:8124), messages bruts

Sans option, toutes sont testées.

Exemples :
  python tools\\diagnostic.py
  python tools\\diagnostic.py --audio --watch 90      (scrute les sessions micro 90 s)
  python tools\\diagnostic.py --logs --watch 120      (suit les journaux Teams 120 s)
  python tools\\diagnostic.py --teams-api --seconds 120 (écoute l'API 120 s)

Rien ne quitte le PC : seule connexion ouverte = 127.0.0.1:8124 (Teams local).
Seul l'état de réunion est lu, jamais le contenu des réunions ou messages.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import socket
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Utilitaires
# ---------------------------------------------------------------------------

EST_WINDOWS = platform.system() == "Windows"
MOTS_TEAMS = ("teams",)


def section(titre: str) -> None:
    print()
    print("=" * 70)
    print(titre)
    print("=" * 70)


def horodatage() -> str:
    return datetime.now().strftime("%H:%M:%S")


def dossier_config() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "VoyantTeams"


def lire_config() -> dict:
    chemin = dossier_config() / "config.json"
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def enregistrer_token(token: str) -> Path:
    """Ajoute/actualise la clé teams_api.token dans config.json (le reste est conservé)."""
    config = lire_config()
    config.setdefault("teams_api", {})["token"] = token
    dossier = dossier_config()
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / "config.json"
    chemin.write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")
    return chemin


# ---------------------------------------------------------------------------
# 1. Processus
# ---------------------------------------------------------------------------


def diagnostic_processus() -> None:
    section("1. Processus Teams")
    if not EST_WINDOWS:
        print("(non Windows : ignoré)")
        return
    try:
        sortie = subprocess.run(
            ["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError) as erreur:
        print(f"Impossible de lister les processus : {erreur}")
        return
    noms: dict[str, int] = {}
    for ligne in sortie.splitlines():
        nom = ligne.split(",")[0].strip('"')
        if any(mot in nom.lower() for mot in MOTS_TEAMS):
            noms[nom] = noms.get(nom, 0) + 1
    if noms:
        for nom, nombre in sorted(noms.items()):
            print(f"  {nom} x{nombre}")
    else:
        print("  Aucun processus Teams trouvé (Teams fermé ?).")


# ---------------------------------------------------------------------------
# 2. Registre micro / caméra
# ---------------------------------------------------------------------------

CLE_CONSENT = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"


def filetime_vers_texte(valeur: int) -> str:
    """Convertit un FILETIME Windows (100 ns depuis 1601) en texte lisible."""
    if not valeur:
        return "0"
    date = datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=valeur // 10)
    return date.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def lire_entrees_consentement(capacite: str, ruche: str = "HKCU") -> list[dict]:
    """Liste les applications enregistrées pour une capacité (microphone, webcam).

    Parcourt les sous-clés packagées (ex. MSTeams_8wekyb3d8bbwe) et la
    sous-clé NonPackaged (chemins d'exécutables avec « # » à la place de « \\ »).
    """
    import winreg

    entrees: list[dict] = []

    def lire_valeurs(cle, nom: str, type_app: str) -> None:
        try:
            debut, _ = winreg.QueryValueEx(cle, "LastUsedTimeStart")
        except OSError:
            debut = None
        try:
            fin, _ = winreg.QueryValueEx(cle, "LastUsedTimeStop")
        except OSError:
            fin = None
        if debut is None and fin is None:
            return
        entrees.append(
            {"nom": nom, "type": type_app, "debut": debut or 0, "fin": fin, "actif": fin == 0}
        )

    def parcourir(chemin: str, type_app: str) -> None:
        try:
            base_ruche = winreg.HKEY_CURRENT_USER if ruche == "HKCU" else winreg.HKEY_LOCAL_MACHINE
            racine = winreg.OpenKey(base_ruche, chemin)
        except OSError:
            return
        with racine:
            i = 0
            while True:
                try:
                    nom = winreg.EnumKey(racine, i)
                except OSError:
                    break
                i += 1
                if nom == "NonPackaged":
                    continue
                try:
                    with winreg.OpenKey(racine, nom) as cle:
                        lire_valeurs(cle, nom, type_app)
                except OSError:  # sous-clé illisible (droits) : ignorée
                    continue

    base = f"{CLE_CONSENT}\\{capacite}"
    parcourir(base, "packagée")
    parcourir(f"{base}\\NonPackaged", "non packagée")
    return entrees


def afficher_registre(toutes: bool) -> dict[str, bool]:
    """Affiche les entrées et retourne {capacite: teams_actif}."""
    resultat: dict[str, bool] = {}
    for capacite in ("microphone", "webcam"):
        entrees = lire_entrees_consentement(capacite)
        entrees_hklm = lire_entrees_consentement(capacite, "HKLM")
        if entrees_hklm:
            print(f"\n  [{capacite}] HKLM : {len(entrees_hklm)} entrée(s), dont actives : "
                  f"{[e['nom'] for e in entrees_hklm if e['actif']]}")
            recentes = sorted(entrees_hklm, key=lambda e: e["debut"], reverse=True)[:3]
            for e in recentes:
                print(f"     HKLM récente : {e['nom']}  début={filetime_vers_texte(e['debut'])}")
        teams = [e for e in entrees if "teams" in e["nom"].lower()]
        actives = [e for e in entrees if e["actif"]]
        print(f"\n  [{capacite}] {len(entrees)} application(s) enregistrée(s), "
              f"{len(actives)} en cours d'utilisation")
        a_afficher = entrees if toutes else {id(e): e for e in teams + actives}.values()
        for e in a_afficher:
            marque = "ACTIF " if e["actif"] else "      "
            print(f"   {marque}{e['type']:<13} {e['nom']}")
            print(f"          début={filetime_vers_texte(e['debut'])}  "
                  f"fin={filetime_vers_texte(e['fin']) if e['fin'] is not None else '(absent)'}")
        if not teams:
            print("   Aucune entrée contenant « teams » pour cette capacité.")
        resultat[capacite] = any(e["actif"] for e in teams)
    return resultat


def diagnostic_registre(watch: int) -> None:
    section("2. Registre Windows : usage micro / caméra")
    if not EST_WINDOWS:
        print("(non Windows : ignoré)")
        return
    print(f"  HKCU\\{CLE_CONSENT}\\{{microphone,webcam}} (+ NonPackaged)")
    print("  Une application utilise le périphérique quand LastUsedTimeStop = 0 (« ACTIF »).")
    etat = afficher_registre(toutes=True)
    print(f"\n  => Teams micro actif : {etat.get('microphone')}  |  "
          f"Teams caméra active : {etat.get('webcam')}")

    if watch > 0:
        print(f"\n  Scrutation pendant {watch} s (toutes les 2 s). Rejoignez / quittez un appel")
        print("  pour voir les changements. Ctrl+C pour arrêter.")
        precedent = None
        fin = time.monotonic() + watch
        try:
            while time.monotonic() < fin:
                actuel = {cap: any(e["actif"] for e in lire_entrees_consentement(cap)
                                   if "teams" in e["nom"].lower())
                          for cap in ("microphone", "webcam")}
                if actuel != precedent:
                    print(f"  {horodatage()}  Teams micro={actuel['microphone']}  "
                          f"caméra={actuel['webcam']}")
                    precedent = actuel
                time.sleep(2)
        except KeyboardInterrupt:
            print("  (arrêt)")


# ---------------------------------------------------------------------------
# 3. Sessions audio de capture (WASAPI)
# ---------------------------------------------------------------------------

ETATS_SESSION = {0: "inactive", 1: "ACTIVE", 2: "expirée"}


def chaine_processus(pid: int) -> str:
    """Nom du processus et de ses parents, ex. « msedgewebview2.exe < ms-teams.exe »."""
    try:
        import psutil

        proc = psutil.Process(pid)
        noms = [proc.name()]
        for parent in proc.parents()[:3]:
            noms.append(parent.name())
        return " < ".join(noms)
    except Exception:  # noqa: BLE001
        return f"pid {pid}"


def lister_sessions_capture() -> list[dict]:
    """Toutes les sessions audio des micros actifs, avec leur état et leur programme."""
    from pycaw.constants import DEVICE_STATE, EDataFlow
    from pycaw.pycaw import AudioUtilities, IAudioSessionControl2

    sessions: list[dict] = []
    for appareil in AudioUtilities.GetAllDevices(EDataFlow.eCapture.value, DEVICE_STATE.ACTIVE.value):
        try:
            nom_appareil = appareil.FriendlyName
        except Exception:  # noqa: BLE001
            nom_appareil = "?"
        enumerateur = appareil.AudioSessionManager.GetSessionEnumerator()
        for i in range(enumerateur.GetCount()):
            controle = enumerateur.GetSession(i)
            if controle is None:
                continue
            controle2 = controle.QueryInterface(IAudioSessionControl2)
            pid = controle2.GetProcessId()
            sessions.append({
                "appareil": nom_appareil,
                "pid": pid,
                "programme": chaine_processus(pid) if pid else "(système)",
                "etat": ETATS_SESSION.get(controle2.GetState(), "?"),
            })
    return sessions


def resume_teams_audio(sessions: list[dict]) -> bool:
    return any(s["etat"] == "ACTIVE" and "teams" in s["programme"].lower() for s in sessions)


def diagnostic_audio(watch: int) -> None:
    section("3. Sessions audio de capture (micro) — WASAPI")
    if not EST_WINDOWS:
        print("(non Windows : ignoré)")
        return
    try:
        sessions = lister_sessions_capture()
    except ImportError:
        print("  Modules pycaw/psutil absents : pip install -r requirements.txt")
        return
    except Exception as erreur:  # noqa: BLE001
        import traceback

        print(f"  Erreur : {type(erreur).__name__}: {erreur}")
        traceback.print_exc()
        return

    if not sessions:
        print("  Aucune session de capture.")
    for s in sessions:
        print(f"  {s['etat']:<9} {s['programme']:<60} [{s['appareil']}]")
    print(f"\n  => Teams utilise un micro (session ACTIVE) : {resume_teams_audio(sessions)}")

    if watch > 0:
        print(f"\n  Scrutation pendant {watch} s (toutes les 2 s). Ctrl+C pour arrêter.")
        precedent = None
        fin = time.monotonic() + watch
        try:
            while time.monotonic() < fin:
                sessions = lister_sessions_capture()
                actives = sorted({s["programme"] for s in sessions if s["etat"] == "ACTIVE"})
                if actives != precedent:
                    print(f"  {horodatage()}  sessions micro ACTIVES : {actives or 'aucune'}")
                    precedent = actives
                time.sleep(2)
        except KeyboardInterrupt:
            print("  (arrêt)")


# ---------------------------------------------------------------------------
# 4. Journaux de Teams (lignes de statut uniquement)
# ---------------------------------------------------------------------------


# Seules les lignes contenant ces mots-clés sont affichées (statut de présence),
# tronquées : aucun contenu de réunion ou de message n'est lu au-delà.
MOTIF_STATUT = re.compile(
    r"availability|presence|InAMeeting|OnThePhone|Presenting|DoNotDisturb|BeRightBack"
    r"|callState|call_state|InACall|Busy",
    re.IGNORECASE,
)
LONGUEUR_MAX = 220


def dossiers_logs_teams() -> list[Path]:
    local = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
    return [
        local / "Packages" / "MSTeams_8wekyb3d8bbwe" / "LocalCache" / "Microsoft" / "MSTeams" / "Logs",
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Teams",  # ancien Teams (logs.txt)
    ]


def fichiers_logs() -> list[Path]:
    fichiers: list[Path] = []
    for dossier in dossiers_logs_teams():
        if dossier.is_dir():
            fichiers += [f for f in dossier.glob("*.log")] + [f for f in dossier.glob("logs.txt")]
    return sorted(fichiers, key=lambda f: f.stat().st_mtime)


def tronquer(ligne: str) -> str:
    ligne = ligne.strip()
    return ligne if len(ligne) <= LONGUEUR_MAX else ligne[:LONGUEUR_MAX] + "…"


def diagnostic_logs(watch: int) -> None:
    section("4. Journaux de Teams (lignes de statut uniquement)")
    for dossier in dossiers_logs_teams():
        print(f"  {dossier} : {'présent' if dossier.is_dir() else 'absent'}")
    fichiers = fichiers_logs()
    if not fichiers:
        print("  Aucun fichier journal trouvé.")
        return
    print(f"  {len(fichiers)} fichier(s). Plus récents :")
    for f in fichiers[-3:]:
        modif = datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        print(f"    {f.name}  ({f.stat().st_size // 1024} Ko, modifié {modif})")

    dernier = fichiers[-1]
    compteurs: dict[str, int] = {}
    correspondances: list[str] = []
    with dernier.open(encoding="utf-8", errors="replace") as flux:
        for ligne in flux:
            trouves = {m.group(0).lower() for m in MOTIF_STATUT.finditer(ligne)}
            for mot in trouves:
                compteurs[mot] = compteurs.get(mot, 0) + 1
            if trouves:
                correspondances.append(tronquer(ligne))
    print(f"\n  Mots-clés dans {dernier.name} : {compteurs or 'aucun'}")
    print("  25 dernières lignes correspondantes (vérifiez-les avant de les envoyer) :")
    for ligne in correspondances[-25:]:
        print(f"    {ligne}")

    if watch > 0:
        print(f"\n  Suivi en direct pendant {watch} s. Rejoignez / quittez une réunion.")
        fin = time.monotonic() + watch
        fichier = dernier
        position = fichier.stat().st_size
        try:
            while time.monotonic() < fin:
                plus_recent = fichiers_logs()[-1]
                if plus_recent != fichier:
                    print(f"  {horodatage()}  nouveau fichier : {plus_recent.name}")
                    fichier, position = plus_recent, 0
                taille = fichier.stat().st_size
                if taille > position:
                    with fichier.open(encoding="utf-8", errors="replace") as flux:
                        flux.seek(position)
                        for ligne in flux:
                            if MOTIF_STATUT.search(ligne):
                                print(f"  {horodatage()}  {tronquer(ligne)}")
                        position = flux.tell()
                time.sleep(1)
        except KeyboardInterrupt:
            print("  (arrêt)")


# ---------------------------------------------------------------------------
# 5. API locale de Teams
# ---------------------------------------------------------------------------

HOTE, PORT = "127.0.0.1", 8124
IDENTITE = {
    "protocol-version": "2.0.0",
    "manufacturer": "VoyantTeams",
    "device": "StatusIndicator",
    "app": "VoyantTeams",
    "app-version": "0.1.0",
}


def port_ouvert(hote: str, port: int) -> bool:
    try:
        with socket.create_connection((hote, port), timeout=2):
            return True
    except OSError:
        return False


def diagnostic_api(secondes: int, appairer: bool) -> None:
    section("5. API locale de Teams (WebSocket)")
    print("  Activation dans Teams : Paramètres > Confidentialité > API d'applications tierces")
    print("  (« Gérer l'API »). Peut être bloquée par une stratégie de l'IT.")

    if not port_ouvert(HOTE, PORT):
        print(f"\n  Port {HOTE}:{PORT} FERMÉ : l'API n'écoute pas.")
        print("  -> Teams lancé ? API activée dans les paramètres ? Bloquée par l'IT ?")
        return
    print(f"\n  Port {HOTE}:{PORT} ouvert.")

    try:
        from websockets.exceptions import ConnectionClosed, InvalidStatus
        from websockets.sync.client import connect
    except ImportError:
        print("  Module websockets absent : pip install -r requirements.txt")
        return

    token = lire_config().get("teams_api", {}).get("token", "")
    print(f"  Token enregistré : {'oui' if token else 'non (premier appairage)'}")
    params = {"token": token, **IDENTITE}
    url = f"ws://{HOTE}:{PORT}?{urllib.parse.urlencode(params)}"
    print(f"  Connexion : ws://{HOTE}:{PORT}?token={'***' if token else ''}&protocol-version=…")

    try:
        ws = connect(url, open_timeout=5, max_size=2**20)
    except InvalidStatus as erreur:
        print(f"  Connexion refusée par Teams : HTTP {erreur.response.status_code}")
        return
    except Exception as erreur:  # noqa: BLE001
        print(f"  Échec de connexion : {type(erreur).__name__}: {erreur}")
        return

    print(f"  Connecté. Écoute pendant {secondes} s : messages bruts ci-dessous.")
    if appairer:
        print("  Appairage : rejoignez une réunion (ex. « Réunion instantanée » seul).")
        print("  Dès que Teams l'autorise (canPair), une demande sera envoyée :")
        print("  ACCEPTEZ la fenêtre « Nouvelle connexion d'appareil » dans Teams.")
    else:
        print("  (option --pair absente : aucune commande envoyée à Teams)")

    with ws:  # ferme proprement la connexion en sortie
        demande_envoyee = False
        identifiant = 0
        fin = time.monotonic() + secondes
        try:
            while time.monotonic() < fin:
                try:
                    brut = ws.recv(timeout=1)
                except TimeoutError:
                    continue
                print(f"  {horodatage()} <- {brut}")
                try:
                    message = json.loads(brut)
                except ValueError:
                    continue

                nouveau_token = message.get("tokenRefresh")
                if nouveau_token:
                    chemin = enregistrer_token(nouveau_token)
                    print(f"  ** Token reçu et enregistré dans {chemin}")

                update = message.get("meetingUpdate") or {}
                etat = update.get("meetingState") or {}
                permissions = update.get("meetingPermissions") or {}
                if "isInMeeting" in etat:
                    print(f"           => en réunion : {etat['isInMeeting']}")

                if appairer and not demande_envoyee and permissions.get("canPair"):
                    identifiant += 1
                    commande = {"action": "pair", "parameters": {}, "requestId": identifiant}
                    ws.send(json.dumps(commande))
                    demande_envoyee = True
                    print(f"  {horodatage()} -> {json.dumps(commande)}  (acceptez dans Teams)")
        except ConnectionClosed as erreur:
            print(f"  Connexion fermée par Teams : code={erreur.rcvd.code if erreur.rcvd else '?'} "
                  f"raison={erreur.rcvd.reason if erreur.rcvd else ''!r}")
        except KeyboardInterrupt:
            print("  (arrêt)")
    if not demande_envoyee and appairer:
        print("  Aucune demande d'appairage envoyée (canPair jamais vrai : pas en réunion ?).")


# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnostic des sources de présence Teams")
    parser.add_argument("--process", action="store_true", help="tester la présence du processus")
    parser.add_argument("--registry", action="store_true", help="tester le registre micro/caméra")
    parser.add_argument("--audio", action="store_true", help="tester les sessions audio micro")
    parser.add_argument("--logs", action="store_true", help="tester les journaux de Teams")
    parser.add_argument("--teams-api", action="store_true", help="tester l'API locale Teams")
    parser.add_argument("--watch", type=int, default=0,
                        help="scruter registre / audio / journaux pendant N secondes")
    parser.add_argument("--seconds", type=int, default=30, help="durée d'écoute de l'API (s)")
    parser.add_argument("--pair", action="store_true",
                        help="demander l'appairage à Teams (à lancer pendant une réunion)")
    args = parser.parse_args()

    tout = not (args.process or args.registry or args.audio or args.logs or args.teams_api)
    print(f"Python {sys.version.split()[0]} — {platform.platform()} — {horodatage()}")
    if tout or args.process:
        diagnostic_processus()
    if tout or args.registry:
        diagnostic_registre(args.watch)
    if tout or args.audio:
        diagnostic_audio(args.watch)
    if tout or args.logs:
        diagnostic_logs(args.watch)
    if tout or args.teams_api:
        diagnostic_api(args.seconds, args.pair)
    return 0


if __name__ == "__main__":
    sys.exit(main())
