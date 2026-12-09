# Releasing

tackdown is published to PyPI as `tackdown`, built with hatchling and uploaded with uv. The version is the `__version__` string in `src/tackdown/__init__.py`; `pyproject.toml` reads it from there.

## One-time setup

- A PyPI account that owns the `tackdown` project, and an API token for it (pypi.org, Account settings, API tokens). For the first upload the token has to be account-wide, because the project does not exist yet; replace it with a token scoped to `tackdown` afterwards.
- Optional: the same on test.pypi.org for a trial upload. TestPyPI accounts and tokens are separate from PyPI's.

## Release steps

1. Set the new version in `src/tackdown/__init__.py`.
2. Run the tests:

   ```
   uv run pytest -q -W error
   ```

3. Build into an empty `dist/`:

   ```
   uv build --clear
   ```

   This writes `dist/tackdown-<version>-py3-none-any.whl` and `dist/tackdown-<version>.tar.gz`.

4. Check the wheel. It must contain `tackdown/web/index.html`, `tackdown/guide.md` and `tackdown/SKILL.md`, and it must run without the repository:

   ```
   unzip -l dist/tackdown-*.whl
   uvx --from dist/tackdown-<version>-py3-none-any.whl tackdown skill | head -3
   uvx --from "dist/tackdown-<version>-py3-none-any.whl[mcp]" tackdown mcp --help
   ```

5. Optional trial upload to TestPyPI:

   ```
   UV_PUBLISH_TOKEN=<testpypi token> uv publish --publish-url https://test.pypi.org/legacy/
   uvx --index https://test.pypi.org/simple/ --from tackdown tackdown --help
   ```

6. Commit the version change and tag it:

   ```
   git commit -am "Release <version>"
   git tag v<version>
   ```

7. Upload to PyPI:

   ```
   UV_PUBLISH_TOKEN=<pypi token> uv publish
   ```

   A version number can be uploaded once. A mistake is fixed by a new version, not by replacing files.

8. Push the commit and the tag, then check the published package:

   ```
   uvx --from "tackdown[mcp]" tackdown --help
   ```

## Publishing from GitHub Actions

PyPI's trusted publishing removes the token. On pypi.org, add a trusted publisher to the `tackdown` project naming the GitHub repository, the workflow file `release.yml` and the environment `pypi`. Then a workflow that runs on a `v*` tag can publish with:

```yaml
name: release
on:
  push:
    tags: ["v*"]
jobs:
  publish:
    runs-on: ubuntu-latest
    environment: pypi
    permissions:
      id-token: write
      contents: read
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v6
      - run: uv run pytest -q -W error
      - run: uv build
      - run: uv publish
```

The workflow is not in the repository; add it as `.github/workflows/release.yml` once the trusted publisher is set up for `anselor/tackdown`.
