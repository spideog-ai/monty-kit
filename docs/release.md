# Cutting a release

Pushing a `v*` tag runs `.github/workflows/release.yml`. It checks the tag, runs lint, types and tests, builds the assets, attests them, publishes the GitHub release, then downloads it again and verifies the checksums and attestations. A tag with `-rc` makes a pre-release.

The tag has to match `version` in `pyproject.toml`: `v0.1.0-rc1` is `0.1.0rc1`, and `v0.1.0` is `0.1.0`. The tagged commit has to be on `main`.

1. Change `version` in `pyproject.toml`, run `uv lock`, and merge that to `main`.
2. Make a lightweight tag, which stores no tagger name or local time, and push it:

```sh
git fetch origin
git tag --no-sign v0.1.0-rc1 origin/main
git push origin v0.1.0-rc1
```

Push as the project account, because the release run records who pushed the tag.

3. Watch the run. A green `verify` job shows that the published assets download and verify.

If `build` fails, nothing was published: fix it on `main`, then delete the tag and make it again. If `publish` or `verify` fails, check the releases page before retrying.
