#!/bin/bash
set -euo pipefail
if [ "$#" != 4 ]; then
  echo 'Usage: package-creative-assets.sh BASE_SCENE_ASSETS NODE_BUILD_DIR NATURAL_EARTH_LAND OUTPUT' >&2
  exit 2
fi
base=$(realpath "$1")
node=$(realpath "$2")
land=$(realpath "$3")
assets=$(realpath -m "$4")
source_root="$PWD/upstreams"
entries="$PWD/src/video_os/render_assets"
mkdir -p "$assets"
for entry in "$base"/*; do ln -s "$entry" "$assets/"; done
export NODE_PATH="$node/node_modules"

export_files() {
  local repo=$1 revision=$2 output=$3
  shift 3
  mkdir -p "$output"
  git -C "$source_root/$repo" archive "$revision" "$@" | tar -x -C "$output"
  printf '%s\n' "$revision" > "$output/revision"
}
huashu=c781d1ab5357ff3e9031151f000c1cf9099262e1
export_files huashu-art-motion "$huashu" "$assets/huashu-art-motion" LICENSE scripts/engine/clip.html scripts/engine/clip.js scripts/engine/lib scripts/engine/clips/t2_keynote_ui.js
for path in clip.html clip.js lib clips; do ln -s "$assets/huashu-art-motion/scripts/engine/$path" "$assets/huashu-art-motion/$path"; done

drawn=198aefa9b298af3a20d3bd757c93433623d38ccd
export_files story-to-handdrawn-video "$drawn" "$assets/story-to-handdrawn-video" LICENSE src
"$node/node_modules/.bin/esbuild" "$entries/drawn-story.jsx" --bundle --jsx=automatic --minify --format=iife \
  --alias:upstream-story="$assets/story-to-handdrawn-video/src" --outfile="$assets/story-to-handdrawn-video/scene.js"

cartoon=168c53569d7c27954de164ecb1cb3d7e1672560f
export_files cartoon-shorts-kit "$cartoon" "$assets/cartoon-shorts-kit" LICENSE LICENSE-mr-omi kit
"$node/node_modules/.bin/esbuild" "$entries/cartoon-stage.ts" --bundle --minify --format=iife \
  --alias:three=three-cartoon --alias:upstream-cartoon="$assets/cartoon-shorts-kit/kit" --outfile="$assets/cartoon-shorts-kit/scene.js"

painted=0ac8bf2b31942376cb6b8c4074715595d512acd2
export_files claude-animation-base "$painted" "$assets/claude-animation-base" LICENSE src/core.js src/timeline.js
for file in "$node"/node_modules/p5/lib/p5.min.js "$node"/node_modules/p5.brush/dist/p5.brush.js; do
  test -s "$file"
  ln -s "$file" "$assets/claude-animation-base/"
done
cp "$entries/painted-stage.js" "$assets/claude-animation-base/scene-app.js"
cat > "$assets/claude-animation-base/index.html" <<'HTML'
<!doctype html><meta charset="utf-8"><style>body{margin:0}canvas{display:none}</style>
<canvas id="out" width="1920" height="1080"></canvas>
<script src="p5.min.js"></script><script src="p5.brush.js"></script>
<script>const PROJECT={duration:window.productionScene.duration,bpm:120,offset:0};</script>
<script src="src/core.js"></script><script src="src/timeline.js"></script><script src="scene-app.js"></script>
HTML

maprev=c5dcc905debbd7722a77a8212357aedde920fe6f
export_files map-shorts "$maprev" "$assets/map-shorts" LICENSE mapengine/geo.py
ln -s "$assets/map-shorts/mapengine/geo.py" "$assets/map-shorts/geo.py"
ln -s "$land" "$assets/map-shorts/natural-earth-land.geojson"
printf '%s\n' 'Natural Earth v5.1.2, 1:110m land, public domain' > "$assets/map-shorts/DATA-SOURCE"

styx=24ada8f9cbd23d0c3882da3f1ccc1987e8cecfbc
legacy=.claude/skills/claude-3d-animated-shorts
export_files 3d-stickman-animation-engine "$styx" "$assets/styx-3d-stickman" "$legacy/LICENSE" "$legacy/engine/styx" "$legacy/engine/production/workspace.cjs" animated-shorts-kit.zip
styx_root="$assets/styx-3d-stickman"
styx_engine="$styx_root/$legacy/engine"
TMPDIR="$node" node "$styx_engine/styx/setup.cjs" "$styx_root/animated-shorts-kit.zip"
mkdir "$styx_engine/node_modules"
ln -s "$node/node_modules/three-styx" "$styx_engine/node_modules/three"
"$node/node_modules/.bin/esbuild" "$entries/styx-stage.js" --bundle --minify --format=iife \
  --alias:three=three-styx --alias:upstream-styx="$styx_engine" --outfile="$styx_root/scene.js"
unlink "$styx_engine/node_modules/three"
rmdir "$styx_engine/node_modules"
