# meridian-provider-fii

This public plug-in must give the same FII numbers as Meridian. `README.md`
has the release steps.

## Commands

- Install: `make install`. Use uv 0.13.7, the version in `tools/install-uv.sh`.
  Another uv version can install another Python build. Then
  `make build-archive` fails, because `notices/` has no folder for that build.
  For a new build, copy the `python/licenses/` folder of the matching
  python-build-standalone full archive to
  `notices/python-build-standalone/<build>-<target>/`.
- Hooks: `make hooks`, once in each new clone, before the first commit.
  The `pre-push` hook is the last privacy check before a commit is public.
- Local gate: `make lint test deps-check`. Security gates: `make security`.
- One test:
  `.venv/bin/python -m pytest tests/test_parity.py::test_a_lower_case_ticker_fails_closed`
- Archive: `make build-archive smoke-archive`.
- After you edit a `.in` file, compile its lock file again. After you edit
  `requirements.in`, compile all three lock files again. No check finds a
  stale version in a lock file.

  ```sh
  uv pip compile requirements.in --universal --python-version 3.12 \
    --generate-hashes --no-python-downloads --no-header -o requirements.lock
  ```

  For the other files, change both file names.

## Owner decisions

A change to these items can change a financial number in Meridian.
Make it only after an owner decision:

- `server/stock_selection_contract.py`, a verbatim copy of lines 40 and
  554-558 of the Meridian file at `ad62666e831c7dbf907a88bd5d5393108ea9a908`.
- A version in `requirements.in`. It pins each runtime package, also the
  indirect ones, at the Meridian lock of `ad62666`.

## Data and money

- Missing financial input is unavailable. Do not replace it with zero, a
  default or an estimate. A value that is not finite fails closed.
- Use only generated synthetic data in tests, commits, CI logs and releases.
  Do not commit screenshots or local config.

## Contracts

- The files in `contracts/` are copies from Meridian
  `4f9ed1ec745915b5534d3520ab84931256dda505`. Do not edit them. Copy each new
  contract text from Meridian.
- `meridian-provider-sharadar` uses the same market-data contract. For a
  contract or host bug, look for an open Meridian pull request or issue first.

## Security

- Bind each port to `127.0.0.1`.
- Do not send provider exception text to a client.
- Use only GitHub-hosted runners. The repository is public, so a pull request
  could run code on a self-hosted runner.

## Pull requests

- Use the PR title as the subject of the squash commit. Add a
  `Signed-off-by` line to each commit.
- The attribution rule of the base applies in this repository also when
  `sentinel.attribution` is not `off`.
