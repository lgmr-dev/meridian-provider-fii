# meridian-provider-fii

This Meridian plug-in gives the data of Brazilian real-estate funds (FII) to
Meridian Stock Selection, for example the book value per share for P/VP. The
design is in Meridian issue #147, part (b).

## Data source

The plug-in reads the public fund pages of Funds Explorer
(`fundsexplorer.com.br`). This project has no affiliation with that site. The
data belongs to the site, and its terms of use apply to each user of the
plug-in. The plug-in keeps the values only in a local cache and uses an entry
for 24 hours at most. This repository ships no data from the site.

## Install a release

CI tests the Linux archive on Ubuntu 24.04, the Linux target of the Meridian
desktop app. The smoke fails when the archive needs a glibc above 2.39.

Quit Meridian. Download the archive for your target, `aarch64-apple-darwin`
or `x86_64-unknown-linux-gnu`:

```sh
gh release download v<version> -R lgmr-dev/meridian-provider-fii \
  -p 'meridian-provider-fii-<version>-<target>.tar.gz'
```

### Check the digest

Three digests must be equal: the digest in the release notes, the digest that
GitHub calculated at the upload, and the digest of your file. GitHub shows its
digest as `sha256:<hex>`. Remove `sha256:` before you compare it or give it to
`--sha256`.

```sh
gh release view v<version> -R lgmr-dev/meridian-provider-fii
gh api repos/lgmr-dev/meridian-provider-fii/releases/tags/v<version> \
  --jq '.assets[] | .name + " " + .uploader.login + " " + .digest'
shasum -a 256 meridian-provider-fii-<version>-<target>.tar.gz
```

### Check the provenance

Read the tag commit and compare it with `main`:

```sh
gh api repos/lgmr-dev/meridian-provider-fii/commits/v<version> --jq .sha
gh api repos/lgmr-dev/meridian-provider-fii/compare/main...v<version> --jq .status
```

A release from the current `release.yml` has a GitHub artifact attestation.
Verify it with the tag commit from the first command:

```sh
gh attestation verify meridian-provider-fii-<version>-<target>.tar.gz \
  -R lgmr-dev/meridian-provider-fii \
  --signer-workflow lgmr-dev/meridian-provider-fii/.github/workflows/release.yml \
  --source-ref refs/tags/v<version> --source-digest <tag commit> \
  --deny-self-hosted-runners
```

Releases up to v0.2.0 have no attestation, so the command fails for them. For
such a release, also run these commands:

```sh
gh run list -R lgmr-dev/meridian-provider-fii --workflow release.yml \
  --branch v<version> --json databaseId,event,conclusion,headSha
gh run view <databaseId> -R lgmr-dev/meridian-provider-fii --log | grep <digest>
```

The checks pass when all of these are true:

- The uploader of each asset is `github-actions[bot]`.
- The compare status is `identical` or `behind`, so the tag commit is on
  `main`.
- The attestation command passes. For a release up to v0.2.0: one run has the
  event `push`, the conclusion `success` and the tag commit as `headSha`, and
  the log of that run prints the digest of your archive.

These checks show that a `release` run built an archive with this digest from
a commit on `main`. They do not prove which job uploaded the asset. Another
workflow with write permission also uploads as `github-actions[bot]`, and a
user with write access can replace an asset. This repository keeps workflow
runs and their logs for 90 days. After that, you cannot do the two run checks,
but the digest, uploader and compare checks still apply.

### Install the archive

The Meridian backend shows the registry entry and asks you to type `yes` on a
terminal. On macOS:

```sh
/Applications/Meridian.app/Contents/MacOS/meridian-backend plugin install \
  meridian-provider-fii-<version>-aarch64-apple-darwin.tar.gz --sha256 <digest>
```

On Linux:

```sh
/usr/bin/meridian-backend plugin install \
  meridian-provider-fii-<version>-x86_64-unknown-linux-gnu.tar.gz --sha256 <digest>
```

In a Meridian checkout, use
`python -m server.plugins install <file> --sha256 <digest>`.

## Differences from Meridian

The plug-in must give the same values as the Meridian scraper that it copies.
`tests/test_parity.py` compares them for each decimal. The Meridian host, not
the plug-in, keeps the expected URL, the validity rule and the observation
hash of the FII row.

Four cases differ from the copied code on purpose. Each one fails closed:

- A number in a raw cache entry that the scraper accepts, but that is not a
  float, gives `source_invalid`. Its decimal string decodes to a float, so the
  observation hash would change.
- A timestamp in a raw cache entry that the scraper accepts, but that is not
  in the form `YYYY-MM-DDTHH:MM:SS+00:00`, gives `source_invalid`. The `Z`
  form cannot keep the original text, so the observation hash would change.
- If the scraper returns a number that is not finite, the plug-in sends
  `null` for that field. The scraper also returns `error`, so the row is
  unavailable in both cases.
- A ticker that does not fully match the contract `Ticker` pattern, for
  example `synt11.sa`, gives `invalid_request`. The copied code accepts a
  lower-case ticker. The Meridian host sends only upper-case tickers.

The scraper writes only floats and timestamps in that form, and in normal
use only the plug-in writes its cache. So, on one Python, exact parity covers
each cache entry that the scraper writes and each ticker that the host sends.

The plug-in runs on Python 3.12.16, and Meridian pins Python 3.12.11. The
owner chose the newer patch. The scraper reads the page with the `html.parser`
of the standard library. The two patches parse some broken pages
differently, for example a value box inside an `iframe` or `textarea`. The
parity test runs the copied scraper and the plug-in in one interpreter, so it
cannot find this difference.

## Develop

[AGENTS.md](AGENTS.md) has the commands and the rules.

`main` takes a change only through a pull request, with the required checks,
a linear history and no bypass. It requires 0 approvals, because this
repository has one maintainer and GitHub does not let the author of a pull
request approve it. When a second person gets write access, require 1
approval. This README does not prove the live settings.
`gh api repos/lgmr-dev/meridian-provider-fii/rules/branches/main` reads them.
`gh api repos/lgmr-dev/meridian-provider-fii/rulesets/<ruleset_id> --jq .bypass_actors` reads
the bypass list, with the `ruleset_id` that the first command returns.
GitHub returns the list only to an account that can edit the ruleset, and `[]`
shows no bypass.

## Make a release

1. In a pull request, set `VERSION` in `meridian_provider_fii/identity.py`.
   Use a new version for each new revision of the market-data contract,
   because the Meridian installer refuses an installed version.
2. After the merge, push the tag `v<version>` on the merge commit. Wait for
   the draft release.
3. Download each archive of the draft. On a machine of the archive target, run
   the host proof with a Meridian checkout at `4f9ed1e` or at a later commit
   that accepts the contract revision of the archive:

   ```sh
   python tools/host_proof.py --meridian <Meridian checkout> \
     --python <Meridian venv>/bin/python --archive <archive> \
     --sha256 <digest in the release notes>
   ```

   In the host proof and in `make smoke-archive`, a synthetic cache entry
   answers the call. A cache miss proves that no request leaves the machine.

4. Publish the draft after both host proofs pass. If the release workflow or
   a host proof fails, delete the tag and the draft, if one exists. Fix the
   cause in the next patch version.

## License

Copyright (c) Luis Ribeiro.

This plug-in is under the GNU Affero General Public License, version 3 only
([`LICENSE`](LICENSE)). The files in `contracts/` are copies of the Meridian
plug-in contracts and are under the Apache License, version 2.0
([`contracts/LICENSE`](contracts/LICENSE)).
