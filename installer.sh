#!/bin/bash
# Installe le cadran sur un Raspberry Pi Zero W (Raspberry Pi OS Lite 32 bits).
# Lancé par get.sh. Peut être relancé sans risque : les réglages et la session sont gardés.
set -euo pipefail
cd "$(dirname "$0")"
[ "$(id -u)" = 0 ] || { echo "Lancez : sudo bash installer.sh"; exit 1; }

BOOT=/boot/firmware
[ -f "$BOOT/config.txt" ] || BOOT=/boot
[ -f "$BOOT/config.txt" ] || { echo "config.txt introuvable : est-ce bien un Raspberry Pi ?"; exit 1; }

echo "1/4  Paquets"
apt-get update -qq
apt-get install -y -qq python3 python3-pil ca-certificates tzdata >/dev/null
timedatectl set-timezone America/Toronto

echo "2/4  Programme"
id cadran >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin cadran
usermod -aG video cadran
install -d /opt/cadran /etc/cadran
install -d -o cadran -g cadran -m 700 /var/lib/cadran
cp -r cadran.py phrases.txt assets polices /opt/cadran/
chown -R root:root /opt/cadran
chmod -R u=rwX,go=rX /opt/cadran
if [ ! -f /etc/cadran/reglages.ini ]; then
  ADRESSE=
  while [ -z "$ADRESSE" ]; do read -rp "     Adresse locale du Kanban (ex. 192.168.1.20:8085) : " ADRESSE; done
  case "$ADRESSE" in http://*|https://*) ;; *) ADRESSE="http://$ADRESSE" ;; esac
  python3 - "$ADRESSE" <<'PY'
import sys
s = open('reglages.ini', encoding='utf-8').read().replace('ADRESSE_DU_KANBAN', sys.argv[1])
open('/etc/cadran/reglages.ini', 'w', encoding='utf-8').write(s)
PY
  chmod 644 /etc/cadran/reglages.ini
fi
# Réglages d'avant la luminosité réduite : l'ancien écran noir par défaut lui laisse la place.
if ! grep -q '^luminosite' /etc/cadran/reglages.ini; then
  sed -i -e 's/^noir = 23:00-06:00$/noir =/' -e '/^soir = /a attenue = 00:00-07:00\nluminosite = 50' /etc/cadran/reglages.ini
fi
cat > /usr/local/bin/cadran-connexion <<'SH'
#!/bin/sh
sudo -u cadran python3 /opt/cadran/cadran.py --connexion && sudo systemctl try-restart cadran
SH
chmod 755 /usr/local/bin/cadran-connexion
install -m 644 cadran.service /etc/systemd/system/cadran.service

echo "3/4  Écran"
AVANT=$(cat "$BOOT/config.txt" "$BOOT/cmdline.txt" | sha256sum)
for f in config.txt cmdline.txt; do [ -f "$BOOT/$f.avant-cadran" ] || cp "$BOOT/$f" "$BOOT/$f.avant-cadran"; done
if ! grep -q '^# --- cadran ---' "$BOOT/config.txt"; then
  # L'affichage classique du Zero accepte le mode 480 x 320 demandé par cet écran.
  sed -i -E 's/^(dtoverlay=vc4-f?kms-v3d.*)$/#\1/' "$BOOT/config.txt"
  cat >> "$BOOT/config.txt" <<'CFG'

[all]
# --- cadran ---
hdmi_force_hotplug=1
hdmi_drive=2
hdmi_group=2
hdmi_mode=87
hdmi_cvt=480 320 60 6 0 0 0
framebuffer_width=480
framebuffer_height=320
framebuffer_depth=32
framebuffer_ignore_alpha=1
disable_overscan=1
CFG
fi
# Tout doit rester sur une seule ligne dans cmdline.txt.
for mot in quiet loglevel=3 logo.nologo consoleblank=0 vt.global_cursor_default=0; do
  grep -qwF -- "$mot" "$BOOT/cmdline.txt" || sed -i "1 s/[[:space:]]*$/ $mot/" "$BOOT/cmdline.txt"
done
systemctl daemon-reload
systemctl disable -q getty@tty1.service || true
systemctl enable -q cadran.service

echo "4/4  Connexion au Kanban"
if [ -s /var/lib/cadran/session ]; then echo "     Session déjà en place."
else sudo -u cadran python3 /opt/cadran/cadran.py --connexion || echo "     À refaire plus tard avec : cadran-connexion"; fi

echo
if [ "$AVANT" = "$(cat "$BOOT/config.txt" "$BOOT/cmdline.txt" | sha256sum)" ]; then
  systemctl restart cadran.service
  echo "C'est à jour."
else
  echo "C'est installé. Redémarrez avec : sudo reboot"
fi
