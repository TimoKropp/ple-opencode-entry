#!/bin/bash
# Build step: the pinned OpenCode binary (npm package opencode-linux-x64, checked by its
# sha512 from the npm registry) and the Python venv for serve.py and task_mcp.py.
set -euo pipefail
OC_VERSION=1.19.6
OC_URL=https://registry.npmjs.org/opencode-linux-x64/-/opencode-linux-x64-${OC_VERSION}.tgz
OC_SHA512=494412d36deee3afb6fb03147a3d429bc5521691d477673a70ee26dabeecb9168282b7488d1d625ebede6e5df5c5bfe01f36984bae719e3d5fc51a87a73854d4
curl -fsSL "$OC_URL" -o /tmp/opencode.tgz
echo "$OC_SHA512  /tmp/opencode.tgz" | sha512sum -c -
mkdir -p /opt/harness/bin /tmp/opencode
tar -xzf /tmp/opencode.tgz -C /tmp/opencode package/bin/opencode
mv /tmp/opencode/package/bin/opencode /opt/harness/bin/opencode
chmod 755 /opt/harness/bin/opencode
rm -rf /tmp/opencode.tgz /tmp/opencode
# sympy + mpmath (pure-Python wheels) for the symbolic-check skill; serve.py copies the
# skills into the task container, where symcheck.py imports them from the wheel files
VENDOR="$(dirname "$0")/skills/symbolic-check/vendor"
mkdir -p "$VENDOR"
fetch() {  # url sha256
  local f="$VENDOR/$(basename "$1")"
  curl -fsSL "$1" -o "$f"
  echo "$2  $f" | sha256sum -c -
}
fetch https://files.pythonhosted.org/packages/a2/09/77d55d46fd61b4a135c444fc97158ef34a095e5681d0a6c10b75bf356191/sympy-1.14.0-py3-none-any.whl e091cc3e99d2141a0ba2847328f5479b05d94a6635cb96148ccb3f34671bd8f5
fetch https://files.pythonhosted.org/packages/43/e3/7d92a15f894aa0c9c4b49b8ee9ac9850d6e63b03c9c32c0367a13ae62209/mpmath-1.3.0-py3-none-any.whl a0b2b9fe80bbcd81a6647ff13108738cfb482d481d826cc0e02f5b35e5c88d2c
# wheels for the task container (task_requirements.txt: `name @ url#sha256=hash`)
WHEELS="$(dirname "$0")/task_wheels"
mkdir -p "$WHEELS"
grep -v '^\s*#' "$(dirname "$0")/task_requirements.txt" | grep '@' | while read -r _ _ ref; do
  url="${ref%%#sha256=*}"; sha="${ref##*#sha256=}"
  curl -fsSL "$url" -o "$WHEELS/$(basename "$url")"
  echo "$sha  $WHEELS/$(basename "$url")" | sha256sum -c -
done
uv venv --python 3.12 /opt/harness/venv
uv pip install --python /opt/harness/venv/bin/python -r "$(dirname "$0")/requirements.txt"
