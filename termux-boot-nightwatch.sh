#!/data/data/com.termux/files/usr/bin/bash
# Install in ~/.termux/boot/ after editing NIGHTWATCH_DIR and Debian invocation.
set -eu
NIGHTWATCH_DIR="/root/nightwatch"
termux-wake-lock
while true; do
  proot-distro login debian -- bash -lc "cd '$NIGHTWATCH_DIR' && python3 main.py" >> "$HOME/nightwatch-boot.log" 2>&1 || true
  sleep 30
done
