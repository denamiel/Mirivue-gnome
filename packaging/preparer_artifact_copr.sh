#!/usr/bin/env bash
# Exact same builder in the disabled-by-default production job and in PR tests.
# It prepares a local SRPM and manifest only; it has no COPR submitter, webhook,
# token, or branch write. Use on a disposable GitHub runner.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${CI:-}" == true ]]
[[ "$#" == 4 ]]
src=$(realpath "$1")
out=$(realpath -m "$2")
tested="$3"; run="$4"
[[ "$tested" =~ ^[0-9a-f]{40}$ && "$run" =~ ^[1-9][0-9]*$ ]]
[[ "$(git -C "$src" rev-parse HEAD)" == "$tested" ]]
case "$out" in "$(realpath "$RUNNER_TEMP")"/*) ;; *) exit 2 ;; esac
mkdir -p "$out"
test -z "$(ls -A "$out")"
docker run --rm --volume "$src:/src:ro" --volume "$out:/out" \
    -e "TESTED_COMMIT=$tested" -e "GITHUB_RUN_ID=$run" fedora:45 \
    bash -euc 'dnf -y install rpm-build cpio git make python3 gnupg2;
      git config --global --add safe.directory /src;
      git config --global --add safe.directory /src/.git;
      git clone --no-hardlinks --no-checkout /src /tmp/checkout;
      cd /tmp/checkout;
      git checkout --detach "$TESTED_COMMIT";
      test "$(git rev-parse HEAD)" = "$TESTED_COMMIT";
      make -f .copr/Makefile srpm outdir=/out;
      python3 packaging/preparer_envoi_copr.py /out --commit "$TESTED_COMMIT" --run-id "$GITHUB_RUN_ID"'
(cd "$out" && sha256sum -c SHA256SUMS)
python3 - "$out" "$tested" "$run" <<'PY'
import hashlib,json,pathlib,sys
out=pathlib.Path(sys.argv[1])
p=json.loads((out/'publication.json').read_text())
assert p['commit']==sys.argv[2] and p['workflow_run']==int(sys.argv[3])
assert p['owner']=='pdenams' and p['project']=='applications' and p['source_verified'] is True
assert p['package'] in ('mirivue-kde','mirivue-gnome')
assert sorted(p['targets'])==['fedora-44-x86_64','fedora-45-x86_64']
assert {x.name for x in out.iterdir()}=={'SHA256SUMS','publication.json',p['srpm']}
assert p['sha256']==hashlib.sha256((out/p['srpm']).read_bytes()).hexdigest()
print('COPR_EXACT_DOCKER_ARTIFACT_OK',p['package'],p['commit'],p['sha256'])
PY
