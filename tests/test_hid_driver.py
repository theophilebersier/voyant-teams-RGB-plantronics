"""Tests du pilote corrigé du Status Indicator (sans matériel)."""

from __future__ import annotations

import pytest
from busylight_core import LightUnavailableError

from voyant_teams.hid_driver import StatusIndicatorCorrige


class FausseHandle:
    """Imite hid.device : enregistre les paquets et renvoie un nombre d'octets."""

    def __init__(self, retour: int | None = None) -> None:
        self.paquets: list[bytes] = []
        self.retour = retour

    def write(self, paquet: bytes) -> int:
        self.paquets.append(bytes(paquet))
        return len(paquet) if self.retour is None else self.retour


class FauxMateriel:
    def __init__(self, handle: FausseHandle) -> None:
        self.handle = handle
        self.path = b"faux"

    def acquire(self) -> None: ...

    def release(self) -> None: ...


def fabriquer(plateforme: str, retour: int | None = None) -> tuple[StatusIndicatorCorrige, FausseHandle]:
    handle = FausseHandle(retour)
    voyant = StatusIndicatorCorrige.__new__(StatusIndicatorCorrige)
    voyant.hardware = FauxMateriel(handle)
    voyant._exclusive = True
    voyant._reset = False
    voyant.__dict__["platform"] = plateforme  # remplace la propriété mise en cache
    return voyant, handle


@pytest.mark.parametrize("plateforme", ["Windows", "Linux", "Darwin"])
def test_paquet_de_9_octets_sur_toutes_les_plateformes(plateforme: str) -> None:
    voyant, handle = fabriquer(plateforme)
    voyant.on((0, 255, 0))
    # Identifiant de rapport 0, puis rouge, BLEU, vert, 3 octets d'options, FF 22.
    assert handle.paquets[-1] == bytes([0x00, 0x00, 0x00, 0xFF, 0x00, 0x00, 0x00, 0xFF, 0x22])


def test_ordre_rouge_bleu_vert() -> None:
    voyant, handle = fabriquer("Windows")
    voyant.on((0x11, 0x22, 0x33))
    assert handle.paquets[-1][1:4] == bytes([0x11, 0x33, 0x22])


def test_extinction() -> None:
    voyant, handle = fabriquer("Windows")
    voyant.off()
    assert handle.paquets[-1] == bytes([0x00, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0xFF, 0x22])


@pytest.mark.parametrize("retour", [-1, 0, 5])
def test_ecriture_incomplete_leve_une_erreur(retour: int) -> None:
    voyant, _ = fabriquer("Windows", retour=retour)
    with pytest.raises(LightUnavailableError):
        voyant.on((255, 0, 0))
