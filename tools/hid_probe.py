"""Sondage bas niveau du Status Indicator (diagnostic de l'étape 1).

Objectif : comprendre pourquoi busylight-core « réussit » sans que le voyant
s'allume. Le script :
1. lit, via l'API Windows (hid.dll), la taille exacte des rapports HID attendus
   par le voyant (OutputReportByteLength) ;
2. affiche le descripteur de rapport HID ;
3. envoie plusieurs variantes de paquet, chacune avec une couleur différente,
   affiche le code de retour de chaque écriture et vous demande ce que vous voyez.

Lancement : .\\.venv\\Scripts\\python.exe tools\\hid_probe.py
"""

from __future__ import annotations

import ctypes
import platform
import sys
import time
from ctypes import wintypes

VID = 0x047F
PID = 0xD005


def paquet_donnees(r: int, g: int, b: int) -> list[int]:
    """8 octets de commande Blynclight (sans identifiant de rapport).

    Ordre repris de busylight-core : rouge, BLEU, vert, 3 octets d'options
    (extinction/atténuation/clignotement, musique, volume), puis 0xFF 0x22.
    Options à 0 = allumé, pas d'atténuation, pas de clignotement, pas de son.
    """
    return [r, b, g, 0x00, 0x00, 0x00, 0xFF, 0x22]


def lire_caps_windows(chemin: bytes) -> dict[str, int] | None:
    """Lit HIDP_CAPS (tailles des rapports) via hid.dll. Windows uniquement."""
    if platform.system() != "Windows":
        return None

    class HIDP_CAPS(ctypes.Structure):
        _fields_ = [
            ("Usage", wintypes.USHORT),
            ("UsagePage", wintypes.USHORT),
            ("InputReportByteLength", wintypes.USHORT),
            ("OutputReportByteLength", wintypes.USHORT),
            ("FeatureReportByteLength", wintypes.USHORT),
            ("Reserved", wintypes.USHORT * 17),
            ("NumberLinkCollectionNodes", wintypes.USHORT),
            ("NumberInputButtonCaps", wintypes.USHORT),
            ("NumberInputValueCaps", wintypes.USHORT),
            ("NumberInputDataIndices", wintypes.USHORT),
            ("NumberOutputButtonCaps", wintypes.USHORT),
            ("NumberOutputValueCaps", wintypes.USHORT),
            ("NumberOutputDataIndices", wintypes.USHORT),
            ("NumberFeatureButtonCaps", wintypes.USHORT),
            ("NumberFeatureValueCaps", wintypes.USHORT),
            ("NumberFeatureDataIndices", wintypes.USHORT),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    hid_dll = ctypes.WinDLL("hid")
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    hid_dll.HidD_GetPreparsedData.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
    hid_dll.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
    hid_dll.HidP_GetCaps.restype = ctypes.c_long
    hid_dll.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]

    FILE_SHARE_RW = 0x1 | 0x2
    OPEN_EXISTING = 3
    INVALID = wintypes.HANDLE(-1).value

    # Accès 0 = simple interrogation, fonctionne même si le périphérique est ouvert ailleurs.
    h = kernel32.CreateFileW(chemin.decode(), 0, FILE_SHARE_RW, None, OPEN_EXISTING, 0, None)
    if h in (None, INVALID):
        print(f"  CreateFileW a échoué (erreur Windows {ctypes.get_last_error()})")
        return None
    try:
        pp = ctypes.c_void_p()
        if not hid_dll.HidD_GetPreparsedData(h, ctypes.byref(pp)):
            print("  HidD_GetPreparsedData a échoué")
            return None
        try:
            caps = HIDP_CAPS()
            statut = hid_dll.HidP_GetCaps(pp, ctypes.byref(caps)) & 0xFFFFFFFF
            if statut != 0x00110000:
                print(f"  HidP_GetCaps a échoué (statut 0x{statut:08X})")
                return None
            return {
                "Input": caps.InputReportByteLength,
                "Output": caps.OutputReportByteLength,
                "Feature": caps.FeatureReportByteLength,
                "OutputValueCaps": caps.NumberOutputValueCaps,
            }
        finally:
            hid_dll.HidD_FreePreparsedData(pp)
    finally:
        kernel32.CloseHandle(h)


def demander(question: str) -> str:
    try:
        return input(question).strip()
    except EOFError:
        return "(pas de réponse)"


def main() -> int:
    import hid

    print(f"Python {sys.version.split()[0]} — {platform.platform()} — hidapi {getattr(hid, '__version__', '?')}")
    infos = hid.enumerate(VID, PID)
    if not infos:
        print("Voyant introuvable (VID 047F / PID D005).")
        return 1
    chemin: bytes = infos[0]["path"]
    print(f"Interfaces trouvées : {len(infos)} — on utilise {chemin!r}")

    print("\n--- Tailles des rapports HID (Windows, octet d'identifiant inclus) ---")
    caps = lire_caps_windows(chemin)
    print(f"  {caps}")
    taille_sortie = caps["Output"] if caps else 0

    dev = hid.device()
    dev.open_path(chemin)
    try:
        print("\n--- Descripteur de rapport HID ---")
        try:
            desc = dev.get_report_descriptor()
            print("  " + " ".join(f"{x:02X}" for x in desc))
        except Exception as erreur:  # noqa: BLE001
            print(f"  indisponible : {erreur}")

        donnees_rouge = paquet_donnees(255, 0, 0)
        donnees_vert = paquet_donnees(0, 255, 0)
        donnees_bleu = paquet_donnees(0, 0, 255)
        donnees_blanc = paquet_donnees(255, 255, 255)

        # Chaque essai a sa propre couleur : la couleur vue indique quelle variante fonctionne.
        essais: list[tuple[str, str, str, list[int]]] = [
            ("A", "ROUGE", "write, 10 octets (format actuel de busylight-core sous Windows)",
             [0x00, 0x00, *donnees_rouge]),
            ("B", "VERT", "write, 9 octets (identifiant 0 + 8 octets de commande)",
             [0x00, *donnees_vert]),
        ]
        if taille_sortie and taille_sortie not in (9, 10):
            essais.append(
                ("C", "BLEU", f"write, complété par des zéros jusqu'à {taille_sortie} octets",
                 ([0x00, *donnees_bleu] + [0] * taille_sortie)[:taille_sortie])
            )
        essais.append(
            ("D", "BLANC", "send_feature_report, 9 octets", [0x00, *donnees_blanc])
        )

        print("\n--- Essais d'écriture ---")
        print("Après chaque essai, regardez le voyant et tapez ce que vous voyez")
        print("(ex. : rien, rouge, vert, bleu, blanc, autre…), puis Entrée.\n")
        resultats = []
        for code, couleur, description, paquet in essais:
            print(f"Essai {code} — attendu : {couleur} — {description}")
            print(f"  paquet ({len(paquet)} octets) : {' '.join(f'{x:02X}' for x in paquet)}")
            try:
                if description.startswith("send_feature_report"):
                    retour = dev.send_feature_report(paquet)
                else:
                    retour = dev.write(paquet)
                erreur = dev.error() if retour < 0 else ""
            except Exception as exc:  # noqa: BLE001
                retour, erreur = "exception", f"{type(exc).__name__}: {exc}"
            print(f"  retour = {retour} {erreur}")
            time.sleep(0.5)
            vu = demander("  Couleur vue : ")
            resultats.append((code, couleur, retour, vu))

        # Extinction avec les deux formats, au cas où.
        for paquet in ([0x00, 0, 0, 0, 0x01, 0, 0, 0xFF, 0x22],
                       [0x00, 0x00, 0, 0, 0, 0x01, 0, 0, 0xFF, 0x22]):
            try:
                dev.write(paquet)
            except Exception:  # noqa: BLE001
                pass
    finally:
        dev.close()

    print("\n--- Résumé (à me renvoyer) ---")
    print(f"caps = {caps}")
    for code, couleur, retour, vu in resultats:
        print(f"Essai {code} : attendu {couleur:<6} retour={retour!s:<10} vu={vu}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
