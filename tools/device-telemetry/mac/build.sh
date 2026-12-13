#!/bin/sh
# Builds the AppleSMC reader next to this script. Needs the Command Line Tools only.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
clang -O2 -Wno-deprecated-declarations -framework IOKit -framework CoreFoundation \
  -o "$here/smc" "$here/smc.c"
echo "built $here/smc"
