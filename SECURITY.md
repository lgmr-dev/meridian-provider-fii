# Security

Report a security problem in private. On GitHub, open **Security**, then
**Advisories**, then **Report a vulnerability**. Do not open a public issue
that shows a secret or a local path.

The plug-in takes no secret. It binds only to `127.0.0.1` and accepts only
requests with the token of the Meridian host handshake.

CI scans the Git history for secrets with gitleaks. It also fails when the
tree holds a symbolic link or a home folder path.

Fixes go to `main` and to the next release.
