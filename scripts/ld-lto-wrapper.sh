#!/bin/bash
# XNU RELEASE-LTO reference linker wrapper for Linux.
#
# The CLT's classic ld64 is built without LTO support.  The source-built XNU
# bitcode needs LLVM 24's ld64.lld; LLVM 21's lld cannot read LLVM 24 bitcode.
# ld64.lld does not implement -r, so the intermediate whole-program link is
# run as a throwaway executable with export_dynamic; its -object_path_lto
# directory is the object the final classic-ld link consumes.  lld aborts
# after emitting that object on arm64e authenticated-pointer relocations,
# which the final classic ld handles.
set -u

real="${CXX:-/opt/unixnu-linux/CommandLineTools/usr/bin/clang++}"
lld="${UNIXNU_LTO_LLD:-/home/icecat/llvm24-lld/bin/ld64.lld}"

is_r=0
objpath=""
args=("$@")
i=0
while [ $i -lt ${#args[@]} ]; do
  a="${args[$i]}"
  case "$a" in
    -r) is_r=1 ;;
    -object_path_lto)
      i=$((i + 1))
      objpath="${args[$i]:-}"
      ;;
    -object_path_lto=*) objpath="${a#-object_path_lto=}" ;;
    -Wl,-object_path_lto,*) objpath="${a#-Wl,-object_path_lto,}" ;;
  esac
  i=$((i + 1))
done

if [ "$is_r" = 1 ] && [ -n "$objpath" ]; then
  rm -rf "$objpath"
  log=$(mktemp /tmp/xnu-lto-link.XXXXXX.log)
  PATH="$(dirname "$lld"):$PATH" "$real" -nostdlib "$@" \
    -fuse-ld=lld -Wl,-e,__start -Wl,-undefined,dynamic_lookup \
    -Wl,-export_dynamic >"$log" 2>&1 &
  child=$!
  status=0
  wait "$child" || status=$?
  if [ -d "$objpath" ] && find "$objpath" -maxdepth 1 -type f -name '*.o' -size +0c | grep -q .; then
    rm -f "$log"
    exit 0
  fi
  echo "lto wrapper: lld exit $status, no LTO objects in $objpath" >&2
  tail -40 "$log" >&2
  rm -f "$log"
  exit "$status"
else
  exec "$real" -nostdlib "$@"
fi
