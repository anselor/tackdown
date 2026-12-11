# Releasing

tackdown is published to PyPI as `tackdown`, built with hatchling and uploaded with uv. The version is the `__version__` string in `src/tackdown/__init__.py`; `pyproject.toml` reads it from there.

## One-time setup

- A PyPI account that owns the `tackdown` project, and an API token for it (pypi.org, Account settings, API tokens). For the first upload the token has to be account-wide, because the project does not exist yet; replace it with a token scoped to `tackdown` afterwards.
- Optional: the same on test.pypi.org for a trial upload. TestPyPI accounts and tokens are separate from PyPI's.

## Release steps

1. Set the new version in `src/tackdown/__init__.py`. In `CHANGELOG.md`, change the heading `## <version> (unreleased)` to `## <version> (<release date>)`.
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

`.github/workflows/release.yml` publishes without a token, through PyPI's trusted publishing. It runs when a `v*` tag reaches GitHub: it checks that the tag matches `__version__`, runs the tests, builds, and uploads.

One-time setup on pypi.org (Account settings, Publishing): a publisher for project `tackdown`, owner `anselor`, repository `tackdown`, workflow `release.yml`, environment `pypi`. Before the first upload this is added as a pending publisher, which creates the project when it is first used.

A release is then steps 1, 2 and 6 above, followed by sending the `main` branch and the `v<version>` tag to GitHub. Steps 3 to 5 and 7 are done by the workflow.
