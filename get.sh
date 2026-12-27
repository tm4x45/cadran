#!/bin/bash
# Installe ou met à jour le cadran :
#   curl -fsSL https://raw.githubusercontent.com/tm4x45/cadran/main/get.sh | sudo bash
set -euo pipefail

# Tout est dans une fonction : un téléchargement coupé en route n'exécute rien.
principal() {
  [ "$(id -u)" = 0 ] || { echo "Ajoutez sudo devant bash."; exit 1; }
  { : </dev/tty; } 2>/dev/null || { echo "À lancer dans un terminal : l'installation pose des questions."; exit 1; }
  local dossier
  dossier=$(mktemp -d)
  trap "rm -rf '$dossier'" EXIT
  echo "Téléchargement du cadran"
  curl -fsSL https://github.com/tm4x45/cadran/archive/refs/heads/main.tar.gz | tar xz -C "$dossier" --strip-components=1
  # Les réponses viennent du clavier, pas de ce script reçu par curl.
  bash "$dossier/installer.sh" </dev/tty
}
principal
