"""Pilote corrigé du Plantronics Status Indicator.

Problème constaté sur le PC cible (Windows 11, hidapi 0.16, busylight-core 2.5.0) :
``Light.update()`` ajoute un octet nul en tête du paquet sous Windows, ce qui
donne 10 octets alors que le voyant déclare ``OutputReportByteLength = 9``
(identifiant de rapport 0 + 8 octets de commande). hidapi tronque à 9 octets,
la fin du paquet (``FF 22``) est décalée et le voyant ignore la commande.
De plus, busylight-core ne vérifie pas le nombre d'octets écrits : l'échec
est silencieux.

Ce module garde le format de commande de busylight-core (couleurs, options)
mais envoie le paquet tel quel, sur toutes les plateformes, et vérifie
que l'écriture est complète.
"""

from __future__ import annotations

import logging

from busylight_core import LightUnavailableError, StatusIndicator

journal = logging.getLogger(__name__)

# Taille du rapport de sortie mesurée par HidP_GetCaps sur le voyant réel.
TAILLE_RAPPORT = 9


class StatusIndicatorCorrige(StatusIndicator):
    """Status Indicator dont l'écriture HID est correcte sous Windows."""

    def update(self) -> None:
        """Envoie l'état courant au voyant (9 octets) et vérifie l'écriture.

        :raises LightUnavailableError: si l'écriture échoue ou est incomplète
            (voyant débranché, périphérique occupé…).
        """
        paquet = bytes(self)  # 0x00 (identifiant de rapport) + 8 octets de commande
        with self.exclusive_access():
            journal.debug("Paquet envoyé : %s", paquet.hex(":"))
            try:
                ecrits = self.write_strategy(paquet)
            except Exception as erreur:  # hidapi lève OSError si le voyant a disparu
                raise LightUnavailableError(self) from erreur
        if ecrits != len(paquet):
            journal.warning("Écriture incomplète : %s octet(s) sur %d", ecrits, len(paquet))
            raise LightUnavailableError(self)
