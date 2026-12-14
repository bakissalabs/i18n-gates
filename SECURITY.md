# Security policy

## Reporting a vulnerability

Report it privately through GitHub:
[Report a vulnerability](https://github.com/bakissalabs/i18n-gates/security/advisories/new),
in the Security tab of this repository. Please do not open a public issue.

Include the version (`i18n-gates --version`), the smallest input that shows the problem and
what an attacker gains. You get an answer within 7 days. Once a fix is released, the advisory
is published with credit to you, unless you prefer otherwise.

## Supported versions

The latest release receives security fixes. Pin the GitHub Action to a full commit SHA and
update it when a release is announced.

## What counts

i18n-gates reads files that a pull request can change, so its input is untrusted. A
vulnerability is anything that lets such a file do more than produce findings, for example:

- reading or writing a file outside the repository (symbolic links that leave the root are
  refused);
- resolving XML external entities, or an entity expansion that exhausts memory;
- exhausting memory or time on a file within the size cap;
- running code, opening a network connection or starting a process.

The package has no runtime dependency, runs no subprocess and opens no network connection.
Releases are published to PyPI with trusted publishing and build attestations.
