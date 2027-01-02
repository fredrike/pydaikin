ifndef version
	version = patch
endif

.PHONY: default format white black lint test check clean pypireg pypi release

default: check

format: white
	ruff check --select I --fix bin/pydaikin pydaikin/*.py

white: black

black:
	ruff format

lint: requirements.txt setup.py
	ruff check

check: format lint

clean:
	rm -f *.pyc
	rm -rf .tox
	rm -rf *.egg-info
	rm -rf __pycache__
	rm -f pip-selfcheck.json
	rm -rf pytype_output

pypireg:
	uv pip install --upgrade twine

pypi:
	rm -f dist/*.tar.gz
	uv build --sdist
	uv publish

release:
	git diff-index --quiet HEAD -- && make check && bumpversion $(version) && git push --tags && git push && make pypi
