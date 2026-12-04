#!/bin/sh
# Plexarm — starts a hook with the Python 3 installed on this machine.
#
# The hooks call it with their own path. It looks in the usual install locations
# for the system it runs on.
PATH=/usr/bin:/bin; export PATH
unset BASH_ENV ENV CDPATH LD_PRELOAD LD_LIBRARY_PATH LD_AUDIT
unset OPENSSL_CONF OPENSSL_MODULES OPENSSL_ENGINES
unset LOCPATH GCONV_PATH __PYVENV_LAUNCHER__
IFS=' 	
'

try() {
  python=$1
  shift
  if /usr/bin/env test -x "$python"; then exec "$python" -I "$@"; fi
}

case "$(/usr/bin/env uname -s)" in
  Darwin)
    try /opt/homebrew/bin/python3 "$@"
    try /usr/local/bin/python3 "$@"
    try /Library/Frameworks/Python.framework/Versions/Current/bin/python3 "$@"
    try /Library/Developer/CommandLineTools/usr/bin/python3 "$@"
    try /Applications/Xcode.app/Contents/Developer/usr/bin/python3 "$@" ;;
  MINGW*|MSYS*|CYGWIN*)
    apps=$(/usr/bin/cygpath -u -F 28)
    for found in "/c/Program Files/Python3"*/python.exe \
                 "$apps/Programs/Python/Python3"*/python.exe \
                 "$apps/Microsoft/WindowsApps/python3.exe"; do
      try "$found" "$@"
    done ;;
  *)
    try /usr/bin/python3 "$@"
    try /usr/local/bin/python3 "$@"
    try /run/current-system/sw/bin/python3 "$@" ;;
esac

exec /usr/bin/env cat >/dev/null
