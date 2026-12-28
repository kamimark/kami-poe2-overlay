#!/bin/bash
# Clone Path of Building (PoE2) at the pinned commit and build the one native Lua module it needs.
set -e
cd "$(dirname "$0")"
[ -d pob ] || git clone https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2.git pob
git -C pob fetch --depth 50 origin && git -C pob checkout 01b8050 2>/dev/null || echo "pinned commit not fetched; using current PoB"
[ -d luautf8 ] || git clone --depth 1 https://github.com/starwing/luautf8.git
mkdir -p lualib
gcc -O2 -shared -fPIC -I/usr/include/luajit-2.1 luautf8/lutf8lib.c -o lualib/lua-utf8.so -lluajit-5.1
echo "ready: cd pob/src and run tools with luajit (see README)"
