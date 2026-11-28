---
type: regex
pattern: '(?m)^\s*(from setuptools import setup|setup\()|pip install -r requirements|pip install -e \.'
match: not_contains
target: files
---
