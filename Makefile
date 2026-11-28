.PHONY: check test evals validate all index

PYTHON ?= python3

all: check test

check:
	$(PYTHON) tools/validate.py
	$(PYTHON) tools/rule_index.py --check

index:
	$(PYTHON) tools/rule_index.py

test:
	$(PYTHON) -m unittest discover -s tests/hooks -t tests/hooks

validate:
	claude plugin validate .

evals:
	claude plugin eval . --runs 3 --concurrency 4
