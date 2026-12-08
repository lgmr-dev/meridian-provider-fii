# meridian-provider-fii

Commands and rules for work on this repository. `README.md` has the release
steps.

## Commands

- Use uv 0.13.7, the version in `tools/install-uv.sh`. Another uv version can
  install another Python build. Then `make build-archive` fails, because
  `notices/` has no folder for that build.
- Set up: `make install`.
- Once in each new clone, before the first commit: `make hooks`.
- Before each push: `make lint test deps-check`.
- One test: `.venv/bin/python -m pytest tests/test_parity.py -k lower_case`.
- Archive: `make build-archive smoke-archive`.
- After you edit a `.in` file, compile its lock file again. After you edit
  `requirements.in`, compile all three lock files again:

  ```sh
  uv pip compile requirements.in --universal --python-version 3.12 \
    --generate-hashes --no-python-downloads --no-header -o requirements.lock
  ```

  For the other files, change both file names.

## Owner decisions

A change to these items can change a financial number in Meridian. Do not
make it without an owner decision:

- `server/fii_scraper.py` and `tests/test_fii_scraper.py`. They are copies of
  Meridian `ad62666e831c7dbf907a88bd5d5393108ea9a908`. That commit changed
  only the test data and three docstrings of the scraper. The changes use
  synthetic tickers and figures.
- `server/stock_selection_contract.py`. It is a verbatim copy of lines 40 and
  554-558 of the Meridian file at the same commit. These lines are unchanged
  since `aa5d0cbc4d0baef662e91cc087d8a15e97a76e3e`, the commit of the first
  copy.
- A version in `requirements.in`. The file pins each runtime package, also
  the indirect ones, at the version of the Meridian lock at the source commit.

## Data

- Missing financial input is unavailable. Do not replace it with zero, a
  default or an estimate. A value that is not finite fails closed.
- Do not change a number that the scraper gives.
- Use only generated synthetic data in commits, CI logs and releases. Do not
  commit statements, owner data, screenshots, local paths or local config.
- Tests use the synthetic pages of `tests/support/pages.py`. Keep the network
  guard of `tests/conftest.py`.

## Contracts

- `contracts/` is a copy of Meridian
  `4f9ed1ec745915b5534d3520ab84931256dda505`. Do not edit it. Copy each new
  contract text from Meridian.
- `meridian-provider-sharadar` uses the same market-data contract. For a
  contract or host bug, look for an open Meridian pull request or issue first.

## Security

- Keep secrets out of files, logs, commits and pull requests.
- Bind each port to `127.0.0.1`.
- Do not use `eval`, `exec` or `pickle` on untrusted data. Do not pass input
  to `shell=True`.
- Do not send provider exception text to a client.
- Use only GitHub-hosted runners. The repository is public, so a pull request
  could run code on a self-hosted runner.

## Notices

When uv gives a new Python build, copy the `python/licenses/` folder of the
matching python-build-standalone full archive to
`notices/python-build-standalone/<build>-<target>/`.

## Pull requests

- Do not use `--no-verify`.
- Each pull request is one squashed commit. The subject is the PR title. Add a
  `Signed-off-by` line. Write no LLM attribution.
- Write prose in ASD-STE100 Simplified Technical English.
