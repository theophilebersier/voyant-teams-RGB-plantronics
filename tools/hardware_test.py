"""Étape 1 — Test matériel minimal du Plantronics Status Indicator.

Ce script :
1. vérifie si l'application officielle Plantronics/Poly tourne (conflit possible) ;
2. liste les périphériques HID Plantronics (VID 0x047F) vus par Windows ;
3. ouvre le voyant (format busylight-core, écriture corrigée) et le passe en rouge, vert, bleu,
   teste l'atténuation (dim), puis l'éteint.

Lancement (depuis la racine du projet, venv activé) :
    python tools/hardware_test.py

Copiez toute la sortie de la console et renvoyez-la.
"""

from __future__ import annotations

import platform
import subprocess
import sys
import time
from pathlib import Path

# Permet d'importer le paquet du projet (src/voyant_teams) sans installation.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

VID_PLANTRONICS = 0x047F
PID_STATUS_INDICATOR = 0xD005

# Mots-clés pour repérer l'application compagnon officielle dans la liste des
# processus. Le nom exact de l'exécutable n'est pas connu : on affiche tout ce
# qui ressemble, pour l'identifier précisément.
MOTS_CLES_APPLI = ("plantronics", "poly", "statusindicator", "blync", "embrava")


def section(titre: str) -> None:
    print()
    print("=" * 60)
    print(titre)
    print("=" * 60)


def verifier_processus() -> None:
    """Affiche les processus dont le nom évoque Plantronics/Poly/Blynclight."""
    section("1. Processus en conflit potentiel")
    if platform.system() != "Windows":
        print("(non Windows : vérification ignorée)")
        return
    try:
        sortie = subprocess.run(
            ["tasklist", "/fo", "csv", "/nh"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as erreur:
        print(f"Impossible de lister les processus : {erreur}")
        return

    trouves = set()
    for ligne in sortie.splitlines():
        nom = ligne.split(",")[0].strip('"')
        if any(mot in nom.lower() for mot in MOTS_CLES_APPLI):
            trouves.add(nom)

    if trouves:
        print("ATTENTION : processus suspects détectés :")
        for nom in sorted(trouves):
            print(f"  - {nom}")
        print("Si c'est l'application Plantronics Status Indicator, fermez-la")
        print("(y compris dans la zone de notification) puis relancez ce test.")
    else:
        print("Aucun processus Plantronics/Poly/Blynclight détecté.")


def lister_hid() -> bool:
    """Liste les périphériques HID Plantronics. Retourne True si le D005 est vu."""
    section("2. Périphériques HID Plantronics (VID 0x047F)")
    try:
        import hid  # fourni par le paquet hidapi (dépendance de busylight-core)
    except ImportError as erreur:
        print(f"Module hid introuvable : {erreur}")
        print("Installez les dépendances : pip install -r requirements.txt")
        return False

    peripheriques = hid.enumerate(VID_PLANTRONICS, 0)
    if not peripheriques:
        print("Aucun périphérique Plantronics détecté.")
        print("-> Vérifiez le branchement (essayez un autre port USB, sans hub).")
        return False

    d005_vu = False
    for p in peripheriques:
        pid = p.get("product_id", 0)
        d005_vu |= pid == PID_STATUS_INDICATOR
        print(
            f"  VID={p.get('vendor_id', 0):04X} PID={pid:04X} "
            f"produit={p.get('product_string')!r} "
            f"fabricant={p.get('manufacturer_string')!r} "
            f"usage_page=0x{p.get('usage_page', 0):04X} usage=0x{p.get('usage', 0):04X}"
        )
        print(f"    chemin={p.get('path')!r}")

    if d005_vu:
        print("OK : Status Indicator (PID D005) détecté.")
    else:
        print("Le PID D005 n'apparaît pas : notez le PID affiché ci-dessus et renvoyez-le.")
    return d005_vu


def tester_voyant() -> bool:
    """Ouvre le voyant via busylight-core et fait défiler quelques couleurs."""
    section("3. Pilotage du voyant via busylight-core")
    try:
        import busylight_core
        from busylight_core import NoLightsFoundError

        # Pilote corrigé : busylight-core envoie 10 octets sous Windows au lieu de 9.
        from voyant_teams.hid_driver import StatusIndicatorCorrige as StatusIndicator
    except ImportError as erreur:
        print(f"busylight-core introuvable : {erreur}")
        return False

    from importlib.metadata import version

    print(f"busylight-core version {version('busylight-core')} ({busylight_core.__file__})")

    try:
        voyant = StatusIndicator.first_light()
    except NoLightsFoundError:
        print("ÉCHEC : busylight-core ne trouve aucun Status Indicator.")
        return False
    except Exception as erreur:  # noqa: BLE001 - on veut tout afficher ici
        print(f"ÉCHEC à l'ouverture : {type(erreur).__name__}: {erreur}")
        print("-> Cause fréquente : une autre application (Plantronics) tient le périphérique.")
        return False

    print(f"Voyant ouvert : {voyant.name} — chemin {voyant.path}")

    etapes: list[tuple[str, tuple[int, int, int]]] = [
        ("ROUGE", (255, 0, 0)),
        ("VERT", (0, 255, 0)),
        ("BLEU", (0, 0, 255)),
        ("JAUNE (rouge + vert)", (255, 255, 0)),
        ("VIOLET (rouge + bleu)", (255, 0, 255)),
        ("BLANC", (255, 255, 255)),
    ]
    try:
        for nom, couleur in etapes:
            print(f"  -> {nom} {couleur} (2 s)")
            voyant.on(couleur)
            time.sleep(2)

        print("  -> BLANC atténué (dim) (2 s)")
        voyant.dim()
        time.sleep(2)
        voyant.bright()

        print("  -> ÉTEINT")
        voyant.off()
    except Exception as erreur:  # noqa: BLE001
        print(f"ÉCHEC pendant l'écriture : {type(erreur).__name__}: {erreur}")
        return False
    finally:
        try:
            voyant.release()
        except Exception:  # noqa: BLE001
            pass

    print("Séquence envoyée. Indiquez si les couleurs vues correspondaient bien.")
    return True


def main() -> int:
    print(f"Python {sys.version.split()[0]} — {platform.platform()}")
    verifier_processus()
    hid_ok = lister_hid()
    voyant_ok = tester_voyant()

    section("Résumé")
    print(f"HID D005 détecté : {'oui' if hid_ok else 'non'}")
    print(f"Pilotage busylight-core : {'oui' if voyant_ok else 'non'}")
    return 0 if voyant_ok else 1


if __name__ == "__main__":
    sys.exit(main())
