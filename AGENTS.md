# meridian-provider-fii

This is the public FII market-data plug-in of Meridian. Read `README.md`
first. The design is in Meridian issue #147, part (b).

## Copied code

- `server/fii_scraper.py` and `tests/test_fii_scraper.py` are copies of
  Meridian `ad62666e831c7dbf907a88bd5d5393108ea9a908`. Do not change them.
  `tests/test_source_pin.py` pins their git blob ids.
- `server/stock_selection_contract.py` is a verbatim copy of the Meridian
  display-text rule. Do not change it.
- A change to the copied code can change a financial number in Meridian. It
  needs an owner decision. The same applies to a version in
  `requirements.in`, because the parser libraries are part of the FII path.

## Contracts

- `contracts/` holds copies of the Meridian plug-in contracts. Do not edit
  them. To follow a new draft, copy the Meridian files and change
  `CONTRACT_REVISION` in `meridian_provider_fii/identity.py` in the same pull
  request.
- The `meridian-provider-sharadar` repository uses the same market-data
  contract. For a contract or host bug, look for an open Meridian pull request
  or issue first.

## Money and data rules

- Missing financial input is unavailable. Do not replace it with zero, a
  default or an estimate. A value that is not finite fails closed.
- Do not change a number that the scraper gives. Prove parity with Meridian at
  the source commit, exactly for each decimal.
- The repository, tests, docs, CI logs and releases contain only generated
  synthetic data. Do not commit statements, owner data, screenshots, local
  paths or local config.
- Do not commit a symbolic link. `tools/privacy.sh` fails on a symbolic link,
  on a home folder path and on a personal email address in a file. In a
  commit, it also fails on an author, committer, tagger or trailer address
  that is not a noreply address.
- Tests make no live call to the fund site. Use synthetic pages from
  `tests/support/pages.py`. Keep the network guard of `tests/conftest.py`.

## Security

- Keep secrets out of files, logs, commits and pull requests.
- Bind each port to loopback (`127.0.0.1`). Do not bind to a LAN address.
- Do not use `eval`, `exec` or `pickle` on untrusted data. Do not pass input
  to `shell=True`.
- Do not send provider exception text to a client.

## Release

- A release needs a new version in `meridian_provider_fii/identity.py`. The
  tag is `v<version>`. Use a new version for each new draft revision of the
  market-data contract.
- Publish a draft release only after the smoke of each archive and
  `tools/host_proof.py` pass on the exact archives.
- The releases hold the Linux archive and the `aarch64-apple-darwin` archive.
  GitHub-hosted runners build both archives. Do not use a self-hosted runner:
  this repository is public, and a pull request could run code on it.
- `notices/python-build-standalone/` holds the license files of the uv Python
  build (`BUILD` in its install folder). When uv gives a new build, copy the
  `python/licenses/` folder of the matching full archive there. A new target
  needs its own folder too. The archive build fails until you do.
- The smoke and the host proof answer from a seeded synthetic cache entry and
  point the plug-in at a closed proxy. Keep both rules, so a proof never
  reaches the fund site.

## Workflow

- Use a branch and a pull request. Do not push to `main`.
- Run `make hooks` in each new clone before the first commit. Do not use
  `--no-verify`.
- Each pull request is one squashed commit. The subject is the PR title. Add a
  `Signed-off-by` line. Write no LLM attribution.
- Run `make lint test deps-check` before you push. CI also runs the three
  gates of `tools/security-gate.sh`, as `make security` does.
- Keep `featuremap.json` and `featuremap.baseline.json` in step with the code.
  The baseline only shrinks.
- Write prose in ASD-STE100 Simplified Technical English.
