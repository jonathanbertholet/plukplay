#!/usr/bin/env bash
# SUDO_ASKPASS helper for launch.sh: asks for the sudo password in a desktop
# dialog when LeLab is launched without a terminal. sudo reads stdout.
exec zenity --password --title="LeLab camera setup (sudo)" 2>/dev/null
