.PHONY: check test snippets evals validate all index

PYTHON ?= python3

# `make all` also runs the snippets when uv is installed; without uv it says so and skips them.
all: check test
	@if command -v uv >/dev/null 2>&1; then $(MAKE) --no-print-directory snippets; \
	else echo "uv not found: skipped 'make snippets' (install uv to run the reference snippets)"; fi

check:
	$(PYTHON) tools/validate.py
	$(PYTHON) tools/rule_index.py --check

index:
	$(PYTHON) tools/rule_index.py

test:
	$(PYTHON) -m unittest discover -s tests/hooks -t tests/hooks

# Executes every <!-- snippet: id --> block via tests/snippets (needs uv).
snippets:
	uv run --no-project --python 3.13 --with pytest $(foreach f,$(sort $(wildcard tests/snippets/requirements*.txt)),--with-requirements $(f)) python -m pytest tests/snippets -q -o asyncio_default_fixture_loop_scope=function

validate:
	claude plugin validate .

evals:
	mkdir -p evals/results && claude plugin eval . --runs 3 --concurrency 4 --allow-tools Write Edit Bash Agent --no-publish --json evals/results/latest.json
