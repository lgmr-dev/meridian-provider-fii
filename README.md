# meridian-provider-fii

`meridian-provider-fii` is the FII market-data plug-in of Meridian. It
reads the public fund page of a Brazilian real-estate fund (FII) and gives the
fields to the Meridian host. Meridian Stock Selection uses these fields, for
example the book value per share for P/VP.

The design is in Meridian issue #147, part (b).

## Data source

The plug-in reads the public fund pages of Funds Explorer
(`fundsexplorer.com.br`). This project has no affiliation with that site. The
data belongs to the site, and its terms of use apply to each user of the
plug-in. The plug-in keeps the values only in a local cache and uses an entry
for 24 hours at most. This repository ships no data from the site. The tests use synthetic pages
only and make no network call.

## Source of the code

Two files are copies of Meridian
`ad62666e831c7dbf907a88bd5d5393108ea9a908`, with no Meridian history:

| Path                        | Content                         |
| --------------------------- | ------------------------------- |
| `server/fii_scraper.py`     | The scraper and its raw cache   |
| `tests/test_fii_scraper.py` | The tests of the scraper        |

The two files stay byte-identical to that commit.
`tests/test_source_pin.py` fails when one of them changes. A change to the
copied code changes the FII path that the plug-in must keep equal to Meridian.
Such a change needs an owner decision.

`server/stock_selection_contract.py` holds only the display-text rule that the
scraper imports. It is a verbatim copy of lines 40 and 554-558 of the Meridian
file at the same commit. Its lines are the same as at
`aa5d0cbc4d0baef662e91cc087d8a15e97a76e3e`, the commit of the first copy.
Meridian `ad62666` changed only the test fixture and three docstrings of the
scraper to synthetic tickers and figures.

## How the plug-in works

The Meridian host starts the plug-in as a separate process, as the
`plugin-runtime/v1` contract says. The plug-in implements one operation of the
`market-data/v1` contract: `fund_fundamentals`.

| Step         | What happens                                                                  |
| ------------ | ----------------------------------------------------------------------------- |
| Handshake    | The host writes one JSON line to stdin. The plug-in accepts only the `plugin_cache` grant and no secret. |
| Lock         | The plug-in takes an exclusive lock on `lock_path`. If another process holds it, the ready line is `{"error": "lock_held"}` and the plug-in exits. |
| Ready line   | The plug-in binds `127.0.0.1` on a free port and writes `{"port": N}`. Stdout carries no other byte. Logs go to stderr. |
| Requests     | Each request needs the bearer token of the handshake, no `Origin` header and a loopback `Host`. |
| Stop         | The plug-in stops when stdin reaches end of file.                             |

`meridian_provider_fii/fund_fundamentals.py` calls the copied
`scrape_fii(ticker, data_dir=<plugin_cache>)`. The raw cache is
`<plugin_cache>/cache/fii/<TICKER>.json`, with the 24-hour limit of the copied
code. The response has these rules:

- A decimal is `format(Decimal(repr(x)), "f")` of the float of the scraper.
  `None` and a value that is not finite become `null`.
- A timestamp of the scraper (`+00:00`) becomes the same time with `Z`.
- A failure of the fund page (HTTP status, page identity, missing book value,
  network, parse) is a `200` response with `error` and `attempted_at`. The
  contract lets this operation use the `error` field.
- A scraped value that the cache guard rejects gives the problem
  `source_invalid`. A ticker that the cache path rejects gives
  `invalid_ticker`. The wrapper checks the cache path before the scrape, so
  the two cases stay apart.
- The plug-in runs at most 8 scrapes at the same time, as its manifest says.
- `observations` is empty. `provenance.sha256` is the hash of the canonical
  JSON of the 14 data fields.

The Meridian host keeps the expected URL, the validity rule and the
observation hash of the FII row (Meridian issue #147, part (b)).

## Parity with Meridian

`tests/test_parity.py` calls the copied `scrape_fii` directly. It also calls
the plug-in over loopback HTTP. Both calls get the same synthetic page, the
same fake transport and the same frozen clock. `tests/support/host_model.py`
is a model of the Meridian screening caller. It turns each result into the
values that the FII row stores: the status, `attempted_at`,
`source_fetched_at`, the observation hash and each field. The test compares these values, each decimal string, the
cache files and the number of fetches.

The fund pages are synthetic (`tests/support/pages.py`). An autouse guard
(`tests/support/network_guard.py`) refuses each connection and each name
lookup that is not loopback. The plug-in process of `tests/test_runtime.py`
installs the same guard.

The test compares the observation hash only for an observed result, because
Meridian computes it only then. The host fallback `attempted_at` is a fixed
time that differs from the scraper clock, so the test shows which
`attempted_at` the row keeps.

Four cases differ from the copied code on purpose. Each one fails closed and
has a test:

- A number in a raw cache entry that is not a float gives `source_invalid`.
  Its decimal string decodes to a float, so the observation hash would change.
- A timestamp in a raw cache entry that is not in the form
  `YYYY-MM-DDTHH:MM:SS+00:00` gives `source_invalid`. The `Z` form cannot keep
  the original text, so the observation hash would change.
- A number that is not finite becomes `null`. This occurs only together with
  `error`, so the row is unavailable in both cases.
- A ticker that does not fully match the contract `Ticker` pattern, for
  example `synt11.sa`, gives `invalid_request`. The copied code accepts a
  lower-case ticker. The Meridian host sends only upper-case tickers.

The scraper writes only floats and timestamps in that form, and only the
plug-in writes its cache. So, on one Python, exact parity covers each cache
entry that the scraper writes and each ticker that the host sends.

The plug-in runs on Python 3.12.16, and Meridian pins Python 3.12.11. The
owner chose the newer patch. The scraper reads the page with the `html.parser`
of the standard library, and the two patches parse some broken pages
differently. An example is a value box inside an `iframe` or `textarea`. The
tests run both paths in one interpreter, so they cannot find this difference.

## Contract pin

`contracts/` holds the frozen `plugin-runtime/v1` and `market-data/v1` files
of Meridian `4f9ed1ec745915b5534d3520ab84931256dda505`.
`tests/test_contract.py` checks that the revision in
`meridian_provider_fii/identity.py` is the hash of that text. The host accepts
the plug-in on the minimum minor version of the contract only when the
revisions are equal. To follow a new contract text, replace the files and the
constant in one pull request, then make a new release.

## Set up a checkout

You need uv 0.13.7 and Node 22. CI uses the same uv version. Another uv
version can install another python-build-standalone build of the same Python
version. Then `make build-archive` stops, because `notices/` has no folder for
that build.

```sh
make install
```

`make install` creates `.venv` with Python 3.12.16 (`.python-version`). `uv`
downloads that Python when it is missing. Then the command installs
`requirements-dev.lock` with `--require-hashes`.

## Run the checks

| Command           | Result                                                         |
| ----------------- | -------------------------------------------------------------- |
| `make hooks`      | Uses the Git hooks of `tools/hooks` in this clone.             |
| `make lint`       | Runs the privacy check, Ruff lint and the Ruff format check.   |
| `make test`       | Runs pytest.                                                   |
| `make deps-check` | Runs the feature map check. Add `BASE=<commit>` for a PR.      |
| `make security`   | Runs gitleaks, osv-scanner and zizmor at pinned checksums.     |

CI (`.github/workflows/ci.yml`) runs the same checks on GitHub-hosted
`ubuntu-26.04`.

## Change the dependencies

The `.in` files list the version pins. `requirements-dev.in` names only the
direct dev tools. The `.lock` files pin each package with hashes. To change a pin, edit the `.in` file and compile the lock
again:

```sh
uv pip compile requirements.in --universal --python-version 3.12 \
  --generate-hashes --no-python-downloads --no-header -o requirements.lock
```

Use the same command for `requirements-dev.in`. The runtime packages are part
of the FII path, so `requirements.in` pins each of them, also the indirect
ones. Their versions equal the Meridian lock at the source commit. A change to
one of them needs an owner decision.

## Build an archive

```sh
make build-archive smoke-archive
```

`make build-archive` installs `requirements-build.lock` into `.venv-build`,
runs PyInstaller in one-folder mode and writes
`dist/meridian-provider-fii-<version>-<target>.tar.gz`. The targets are
`x86_64-unknown-linux-gnu` and `aarch64-apple-darwin`. PyInstaller cannot
build for another platform, so each target needs its own machine.

The archive holds `plugin.json`, the payload in `bin/meridian-provider-fii/`,
the two contract files with `contracts/LICENSE`, and `SHA256SUMS`, as
`contracts/README.md` says. It also holds the license of the plug-in
(`LICENSE`). `licenses/` holds the license files of each
component that the payload bundles:

- each Python distribution that the PyInstaller analysis lists
  (`build/work/meridian-provider-fii/PYZ-00.toc` and `COLLECT-00.toc`), and
  PyInstaller for its bootloader
- the notices of the uv Python and its statically linked C libraries (for
  example OpenSSL), from `notices/python-build-standalone/<build>-<target>/`.

The build fails when a notice is missing. Each target needs its own notices
folder. `notices/python-build-standalone/` holds the folders of
`x86_64-unknown-linux-gnu` and `aarch64-apple-darwin`. The build leaves out
`setuptools` and `packaging`, which only an optional import of `urllib3` would
pull in. The smoke checks the notices and fails when the payload holds
`setuptools`.

`make smoke-archive` extracts the archive and starts the frozen plug-in with a
handshake. Then it checks these items:

- the inventory before the start and after the exit
- the ready line, the manifest and health
- a wrong token and an invalid ticker
- one call that a seeded synthetic cache entry answers
- `lock_held` for a second process, and the exit at end of file

The plug-in environment points each request at a loopback port that the smoke
holds with no listener. A deliberate cache miss must stop there, so no request
leaves the machine. On Linux, the smoke also fails when a file needs a glibc
above 2.39.

CI builds the Linux archive on Ubuntu 26.04 in each pull request. It runs the
smoke on Ubuntu 26.04 and on Ubuntu 24.04, the Linux target of the Meridian
desktop app.

The GitHub-hosted `macos-15` runner builds and smokes the macOS archive. Only
`.github/workflows/release.yml` has a macOS job. The job runs on a tag. It also
runs on a pull request that changes an input of the archive build: the
workflow, `.python-version`, `LICENSE`, `Makefile`, `notices/`,
`requirements.in`, `requirements.lock`, `requirements-build.lock`,
`tools/build_archive.py`, `tools/install-uv.sh`, `tools/seed_cache.py` or
`tools/smoke_archive.py`. On such a pull request, the release workflow builds
only the macOS archive, because `ci.yml` builds the Linux archive.

Each job that builds, tests or smokes the plug-in installs uv 0.13.7 with
`tools/install-uv.sh`, which checks the SHA-256 of the download. The macOS job
does not use the Python of the runner. The uv Python needs macOS 11 or later.
The archive gives no owner name to its files.

## Make a release

1. Set `VERSION` in `meridian_provider_fii/identity.py` in a pull request.
   Use a new version for each new draft revision of the market-data contract,
   because the Meridian installer refuses an installed version.
2. After the merge, push the tag `v<version>` on the merge commit.
   `.github/workflows/release.yml` builds and smokes the Linux archive, smokes
   it again on Ubuntu 24.04, and builds and smokes the macOS archive on
   GitHub-hosted macOS. Then it makes a draft release with the two archives
   and their SHA-256 digests.
3. Download each archive of the draft. Run the host proof on a machine of the
   archive target, with a Meridian checkout at `4f9ed1e` or at a later commit
   that accepts the contract revision of the archive:

   ```sh
   python tools/host_proof.py --meridian <Meridian checkout> \
     --python <Meridian venv>/bin/python --archive <archive> \
     --sha256 <digest in the release notes>
   ```

   The proof installs the archive with the Meridian CLI in a temporary plug-in
   home and calls `fund_fundamentals` through `PluginHost`. It compares each
   field of the response with the seeded entry. It prints a summary with no
   local path.
4. If each step passes, publish the draft. If a step fails, delete the draft
   and the tag, and fix the cause with the next patch version.

## Install a release

Quit Meridian. Then download the archive of your platform. The targets are
`aarch64-apple-darwin` and `x86_64-unknown-linux-gnu`:

```sh
gh release download v<version> -R lgmr-dev/meridian-provider-fii \
  -p 'meridian-provider-fii-<version>-<target>.tar.gz'
```

Check the digest. The release notes give the SHA-256 digest of each archive.
The API gives the digest that GitHub calculated at the upload, as
`sha256:<hex>`. The two values and the `shasum` value must be equal. Remove
the `sha256:` part before you compare the values or give one to `--sha256`:

```sh
gh release view v<version> -R lgmr-dev/meridian-provider-fii
gh api repos/lgmr-dev/meridian-provider-fii/releases/tags/v<version> \
  --jq '.assets[] | .name + " " + .uploader.login + " " + .digest'
shasum -a 256 meridian-provider-fii-<version>-<target>.tar.gz
```

Check the provenance. The release workflow makes no artifact attestation. Run
these checks:

```sh
gh api repos/lgmr-dev/meridian-provider-fii/commits/v<version> --jq .sha
gh api repos/lgmr-dev/meridian-provider-fii/compare/main...v<version> --jq .status
gh run list -R lgmr-dev/meridian-provider-fii --workflow release.yml \
  --branch v<version> --json databaseId,event,conclusion,headSha
gh run view <databaseId> -R lgmr-dev/meridian-provider-fii --log | grep <digest>
```

- The uploader of each asset is `github-actions[bot]`.
- The compare status is `identical` or `behind`, so the tag commit is on
  `main`.
- One run has the event `push`, the conclusion `success` and the tag commit as
  `headSha`.
- The log of that run prints the digest of your archive.

These checks show that a `release` run built an archive with this digest from
a commit on `main`. They do not prove which job uploaded the asset. Another
workflow with write permission also uploads as `github-actions[bot]`, and a
user with write access can replace an asset. GitHub keeps the run logs for 90
days. After that time, the log check is not possible, but the other checks
still apply.

Install the archive with the Meridian backend. The command shows the registry
entry and asks you to type `yes` on a terminal. On macOS:

```sh
/Applications/Meridian.app/Contents/MacOS/meridian-backend plugin install \
  meridian-provider-fii-<version>-aarch64-apple-darwin.tar.gz --sha256 <digest>
```

On Linux:

```sh
/usr/bin/meridian-backend plugin install \
  meridian-provider-fii-<version>-x86_64-unknown-linux-gnu.tar.gz --sha256 <digest>
```

In a Meridian checkout, use `python -m server.plugins install <file> --sha256
<digest>`.

## License

Copyright (c) Luis Ribeiro.

This plug-in is under the GNU Affero General Public License, version 3 only
(`LICENSE`). The files in `contracts/` are copies of the Meridian plug-in
contracts and are under the Apache License, version 2.0
(`contracts/LICENSE`).
