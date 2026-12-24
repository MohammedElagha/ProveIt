#!/usr/bin/env bash
# Builds the synthetic orders project: committed "before", uncommitted "after".
set -euo pipefail
source_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../examples/excel-export" && pwd)"
cp -R "$source_dir/before/." .
printf '__pycache__/\n' > .gitignore
git init -q
git add -A
git -c user.name=Eval -c user.email=eval@example.com commit -qm "Orders list"
cp -R "$source_dir/after/." .
