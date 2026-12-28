#!/bin/bash
set -euo pipefail
if [ "$#" -ne 6 ]; then
  echo 'Usage: package-scene-assets.sh STICKMAN_CLONE CHROMIUM_RUNTIME_DIRECTORY NODE_EXECUTABLE PAPER_VINYL_CLONE VOX_CLONE OUTPUT_DIRECTORY' >&2
  exit 2
fi
repo=$(realpath "$1")
browser=$(realpath "$2")
node=$(realpath "$3")
paper=$(realpath "$4")
vox=$(realpath "$5")
assets=$(realpath -m "$6")
revision=d3f9321971f81c36de1834503eb1e3c1747a61d8
paper_revision=dde15fae2e0020906c1ea0ae70e1de31609d87df
vox_revision=6a85a7c341610442a6a5b1885e6e0217ab82a11f
git -C "$repo" cat-file -e "$revision^{commit}"
git -C "$paper" cat-file -e "$paper_revision^{commit}"
git -C "$vox" cat-file -e "$vox_revision^{commit}"
mkdir -p "$assets/stickman" "$assets/paper-vinyl" "$assets/vox-director" "$assets/browser-lib"
git -C "$repo" archive "$revision" skills/stickman/engine skills/stickman/LICENSE |
  tar -x -C "$assets/stickman" --strip-components=2
printf '%s\n' "$revision" > "$assets/stickman/revision"
git -C "$paper" archive "$paper_revision" skills/paper-vinyl/assets/three-runtime |
  tar -x -C "$assets/paper-vinyl" --strip-components=4
git -C "$paper" show "$paper_revision:LICENSE" > "$assets/paper-vinyl/LICENSE"
printf '%s\n' "$paper_revision" > "$assets/paper-vinyl/revision"
git -C "$vox" show "$vox_revision:scripts/motion.py" > "$assets/vox-director/motion.py"
git -C "$vox" show "$vox_revision:LICENSE" > "$assets/vox-director/LICENSE"
printf '%s\n' "$vox_revision" > "$assets/vox-director/revision"
ln -s "$node" "$assets/node"
ln -s "$(dirname "$(dirname "$node")")/LICENSE" "$assets/NODE-LICENSE"
ln -s "$browser" "$assets/browser"
while read -r name path; do
  case "$name" in libdl.so.*|libpthread.so.*|libm.so.*|libc.so.*) continue ;; esac
  ln -s "$path" "$assets/browser-lib/$name"
done < <(ldd "$browser/chrome-headless-shell" | awk '$2=="=>" && $3 ~ /^\// {print $1,$3}')
mkdir -p "$assets/fonts"
font_file=$(fc-match -f '%{file}' 'Noto Sans')
font_package=$(rpm -qf "$font_file")
for font in "$(dirname "$font_file")"/*.ttf; do ln -s "$font" "$assets/fonts/"; done
for licence in $(rpm -ql "$font_package" | awk '/\/licenses\//'); do
  if [ -f "$licence" ]; then ln -s "$licence" "$assets/fonts/$(basename "$licence")"; fi
done
while read -r name path; do
  if [ ! -e "$assets/browser-lib/$name" ]; then ln -s "$path" "$assets/browser-lib/$name"; fi
done < <(ldconfig -p | awk '/libfontconfig.so.1|libfreetype.so.6|libGL.so.1|libGLX.so.0|libGLdispatch.so.0|libEGL.so.1|libXxf86vm.so.1|libSM.so.6|libICE.so.6|libgomp.so.1/{print $1,$NF}' | sort -u)
if [ -n "${VIDEO_OS_BLENDER_DEPS:-}" ]; then
  ln -s "$(realpath "$VIDEO_OS_BLENDER_DEPS")" "$assets/blender-deps"
fi
if [ -n "${VIDEO_OS_MANIM_RUNTIME:-}" ]; then
  ln -s "$(realpath "$VIDEO_OS_MANIM_RUNTIME")" "$assets/manim-runtime.tar.gz"
fi
cat > "$assets/fonts.conf" <<'XML'
<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig>
  <dir prefix="relative">fonts</dir>
  <cachedir prefix="xdg">fontconfig</cachedir>
  <alias><family>sans-serif</family><prefer><family>Noto Sans</family></prefer></alias>
  <alias><family>Arial</family><prefer><family>Noto Sans</family></prefer></alias>
</fontconfig>
XML
cat > "$assets/browser-launch" <<'EOF'
#!/bin/sh
set -eu
directory=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
export LD_LIBRARY_PATH="$directory/browser-lib:$directory/browser"
export FONTCONFIG_FILE="$directory/fonts.conf"
export FONTCONFIG_PATH="$directory"
exec "$directory/browser/chrome-headless-shell" "$@"
EOF
chmod 0755 "$assets/browser-launch"
