#!/bin/bash
set -euo pipefail
umask 077
if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
  echo 'Usage: deploy/publish-runtime.sh CPYTHON_3_11_DIRECTORY S3_BUCKET [SCENE_ASSETS_DIRECTORY]' >&2
  exit 2
fi
python_runtime=$(realpath "$1")
bucket="$2"
pkg_work=$(mktemp -d "${PWD}/var/worker-build.XXXXXXXX")
install_target='.[aws]'
if [ "$#" -eq 3 ]; then
  ln -s "$(realpath "$3")" "$pkg_work/scene-assets"
  install_target='.[aws,scene-render]'
fi
ln -s "$python_runtime" "$pkg_work/python"
"$python_runtime/bin/python3.11" --version >&2
python3.11 -m venv "$pkg_work/build"
TMPDIR="$pkg_work" "$pkg_work/build/bin/pip" --disable-pip-version-check --quiet --no-cache-dir wheel "$install_target" --wheel-dir "$pkg_work/wheels"
entries=(wheels python)
if [ "$#" -eq 3 ]; then
  entries+=(scene-assets)
fi
staging_key="runtime/staging-$(basename "$pkg_work").tar.gz"
mkfifo "$pkg_work/runtime-hash-input"
sha256sum < "$pkg_work/runtime-hash-input" > "$pkg_work/runtime-sha256" &
hash_worker=$!
tar -h -C "$pkg_work" -cf - "${entries[@]}" | nice -n 10 gzip -1 | tee "$pkg_work/runtime-hash-input" |
  aws s3 cp - "s3://$bucket/$staging_key" --expected-size 1000000000 --checksum-algorithm SHA256 --only-show-errors
wait "$hash_worker"
checksum=$(cut -d' ' -f1 "$pkg_work/runtime-sha256")
key="runtime/$checksum.tar.gz"
aws s3api copy-object --bucket "$bucket" --key "$key" --copy-source "$bucket/$staging_key" --checksum-algorithm SHA256 >/dev/null
aws s3api delete-object --bucket "$bucket" --key "$staging_key" >/dev/null
printf '%s\n' "$key"
