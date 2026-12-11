PYTHON ?= .venv/bin/python
UV ?= uv
BUILD_PYTHON ?= .venv-build/bin/python
FEATUREMAP := node tools/featuremap/featuremap.mjs

.PHONY: install hooks lint test deps-check security build-archive smoke-archive

install:
	$(UV) venv --allow-existing .venv
	$(UV) pip install --python $(PYTHON) --require-hashes --no-deps -r requirements-dev.lock

hooks:
	git config core.hooksPath tools/hooks
	git config sentinel.attribution off

lint:
	tools/privacy.sh index
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .

test:
	$(PYTHON) -m pytest

deps-check:
	test -f featuremap.baseline.json
	$(FEATUREMAP) check $(if $(BASE),--base $(BASE))

security:
	bash tools/security-gate.sh secrets
	bash tools/security-gate.sh vulnerabilities
	bash tools/security-gate.sh workflows

build-archive:
	$(UV) venv --allow-existing .venv-build
	$(UV) pip install --python $(BUILD_PYTHON) --require-hashes --no-deps -r requirements-build.lock
	$(BUILD_PYTHON) -m PyInstaller meridian_provider_fii/__main__.py --onedir --name meridian-provider-fii \
	  --paths . --noconfirm --clean --noupx --log-level WARN \
	  --exclude-module setuptools --exclude-module packaging --exclude-module _distutils_hack \
	  --distpath build/dist --workpath build/work --specpath build
	$(BUILD_PYTHON) tools/build_archive.py --payload build/dist/meridian-provider-fii \
	  --analysis build/work/meridian-provider-fii --out dist

smoke-archive:
	$(BUILD_PYTHON) tools/smoke_archive.py
