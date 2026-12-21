# Security policy

## Scope and support

This repository is a research project. There is no production trading service, hosted API or supported broker-execution deployment. CI and local experiments should use synthetic fixtures or lawfully held local market data.

## Reporting vulnerabilities

**Do not publish secrets or exploitable vulnerabilities in public GitHub issues.** Use GitHub's private vulnerability-reporting feature **if enabled for this repository**. If that feature is unavailable, contact the maintainer through an established private channel without posting credentials in public.

Do not assume that a GitHub issue or pull request is confidential.

## Repository safeguards

- Current tracked files are checked for restricted data extensions and paths.
- A limited selection of high-confidence AWS/GitHub token and private-key signatures is checked in tracked text files.
- CI uses read-only repository permissions and synthetic fixtures; it does not require investment brokerage tokens.
- The `data/raw`, `data/processed` and `outputs` directories are excluded from normal Git tracking.

These measures are **not** a comprehensive secrets audit. They do not scan full history, guarantee package security or prove a contributor has never exposed a key. If a secret is accidentally committed, revoke or rotate it immediately; removing the latest commit alone may not erase it from Git history.

## Dependencies

The full CI constraints are version-pinned for one reference platform but lack wheel hashes. Follow normal package-vulnerability monitoring; do not treat a successful CI run as a software supply-chain guarantee.

## Not investment safety

The repository has no live broker integration, automated trade authorization or capital-protection guarantee. Software-security and investment-risk assessments are separate.
