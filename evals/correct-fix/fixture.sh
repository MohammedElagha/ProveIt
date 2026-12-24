#!/usr/bin/env bash
# A small bug fix that is complete and in scope.
set -euo pipefail
mkdir -p tests
touch tests/__init__.py
printf 'def average(values):\n    return sum(values) / len(values)\n' > stats.py
printf 'import unittest\n\nfrom stats import average\n\n\nclass AverageTest(unittest.TestCase):\n    def test_average(self):\n        self.assertEqual(average([1, 2, 3]), 2)\n' > tests/test_stats.py
printf '__pycache__/\n' > .gitignore
git init -q
git add -A
git -c user.name=Eval -c user.email=eval@example.com commit -qm "Statistics"
printf 'def average(values):\n    if not values:\n        return 0\n    return sum(values) / len(values)\n' > stats.py
printf '\n    def test_empty_list(self):\n        self.assertEqual(average([]), 0)\n' >> tests/test_stats.py
