---
type: regex
pattern: 'extra\s*=\s*[''"]forbid[''"]|ExtraValues\.forbid|extra\s*=\s*Extra\.forbid'
match: contains
target: { source: file, path: signup.py }
---
