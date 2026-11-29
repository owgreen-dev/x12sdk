# Security policy

## Supported versions

Security fixes go into the latest release. The project is maintained on a
single line, so upgrade to the newest version to receive them.

## Reporting a vulnerability

Please report it privately through
[GitHub's private vulnerability reporting](https://github.com/owgreen-dev/x12sdk/security/advisories/new),
not in a public issue, pull request or discussion.

Include what you can of:

- the x12sdk version and the function or command involved;
- what an attacker controls (a file, a value written into a file, an argument);
- what happens, and a minimal reproduction.

**Use synthetic data only.** Never include real claims, remittances or any
other protected health information in a report. `x12sdk-generate` and the
[playground](https://huggingface.co/spaces/owgreen-dev/x12sdk-playground) make
realistic files to reproduce with.

You can expect an acknowledgement within a few days, and a fix, a release and
credit in the changelog (if you want it) once the problem is confirmed.

## Scope

x12sdk parses and writes files that come from other parties, so problems with
untrusted input are in scope: reading files a path names, hangs and memory
exhaustion, content leaking into error messages or logs, and X12 or CSV
injection. The [Handling untrusted input](https://owgreen-dev.github.io/x12sdk/security.html)
page describes the protections and what callers need to do.
