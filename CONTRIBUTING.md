# Contributing

## Changes

1. Make a branch from `main` and open a pull request.
2. Give the pull request a [Conventional Commits](https://www.conventionalcommits.org) title. It becomes the commit on `main` and a line in the changelog.
3. When CI passes, squash and merge.

Versions follow [Semantic Versioning](https://semver.org). The title decides the next one:

| Title | Next version after 1.2.3 |
|---|---|
| `fix: ...`, `perf: ...`, `docs: ...` | 1.2.4 |
| `feat: ...` | 1.3.0 |
| `feat!: ...`, or any type with `!` | 2.0.0 |
| `test:`, `refactor:`, `build:`, `ci:`, `chore:`, `style:` | no release, and not in the changelog |

What counts as breaking: removing or renaming a tool, an input, a field of an answer or a command-line option, or changing what one of them means.

## Releases

Do not edit the version in `pyproject.toml` or the file `CHANGELOG.md` by hand. [release-please](https://github.com/googleapis/release-please) keeps a release pull request open with both. To release, merge it. That makes the tag and the GitHub release, runs the tests again and publishes to [PyPI](https://pypi.org/project/chess-analysis-mcp/).

GitHub does not start CI by itself on the release pull request. To run it there, choose the CI workflow under Actions, then "Run workflow" and the release branch.

If publishing fails, correct the cause and choose "Re-run failed jobs" on that run. A version that is on PyPI can never be uploaded again; release a new one.

## Setup, once

1. On PyPI, under [Publishing](https://pypi.org/manage/account/publishing/), add a pending GitHub publisher: project `chess-analysis-mcp`, owner `sudeepgupta90`, repository `chess-analysis-mcp`, workflow `release.yml`, environment `pypi`.
2. On GitHub, under Settings > Environments, make the environment `pypi`. Allow only the branch `main`. Add yourself as a required reviewer if you want to approve each upload.
3. Under Settings > Actions > General, allow GitHub Actions to create and approve pull requests.
4. Under Settings > General > Pull Requests, allow only squash merging, with the pull request title as the commit message.
