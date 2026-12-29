# Cadran

Petit cadran de bureau : l'heure, la météo et les tâches du jour de mon [Kanban](https://github.com/tm4x45/kanban).

![Versions jour, soir et journée terminée](apercu.png)

## Matériel

- Raspberry Pi Zero W
- Écran Kuman 3,5" HDMI Display-B (480 x 320), relié en HDMI
- Carte micro SD avec **Raspberry Pi OS Lite (32-bit)**, SSH activé et Wi-Fi 2,4 GHz

## Installer ou mettre à jour

Sur le Zero, en SSH :

```bash
curl -fsSL https://raw.githubusercontent.com/tm4x45/cadran/main/get.sh | sudo bash
```

La première fois, l'installation demande l'adresse locale du Kanban et son mot de passe, puis il faut redémarrer. Le mot de passe n'est pas gardé, seulement une session. Les fois suivantes, les réglages et la session restent en place.

L'installation change le mode d'affichage du Zero pour cet écran. Les fichiers d'origine sont gardés à côté, avec la fin `.avant-cadran`, dans `/boot/firmware`.

## Réglages

Dans `/etc/cadran/reglages.ini` : adresse du Kanban, coordonnées pour la météo, heures de la version soir, luminosité réduite la nuit (50 % de minuit à 7 h) et, au besoin, d'un écran noir (désactivé par défaut). Après un changement :

```bash
sudo systemctl restart cadran
```

## Dépannage

| Besoin | Commande |
|---|---|
| Voir ce qui se passe | `journalctl -u cadran -n 30` |
| Se reconnecter au Kanban (« Connexion à refaire ») | `cadran-connexion` |

## Fichiers

- `cadran.py` : lecture des données et dessin, en Python avec Pillow, directement dans `/dev/fb0`
- `get.sh`, `installer.sh` : installation et mise à jour
- `reglages.ini`, `cadran.service` : réglages de départ et service
- `phrases.txt` : phrases affichées quand tout est fait, une par ligne (originaux dans `phrases-sources.md`)
- `assets/`, `polices/` : icônes et polices (Zilla Slab et Outfit, licence OFL)

Météo : [Open-Meteo](https://open-meteo.com).
