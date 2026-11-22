# Translate PDF

> This README goes through the translate-pdf library i highly recommend using the API* instead, this is for a more personalized run and tweaks

Translate PDF extracts text from digital and scanned PDFs, translates it with a configured LLM (Local & Paid models) and writes a translated PDF with visual lettering. OCR, translations, page layout decisions, run settings

Cache metadata are persisted in PostgreSQL so a later run can reuse completed work to reduce token usage.

## Run

From the repository root, prepare the local configuration and start the database:

```shell
cp .env.example .env
cp app-config.example.yml app-config.yml
uv sync
docker compose up -d
```

Edit `app-config.yml` for your PDF and preferred models, then run:

```shell
uv run translate-pdf
```

The app reads `app-config.yml` from the current directory. Put the input PDF in the configured input directory. The `global.document.name` value should match its filename without `.pdf`. The translated PDF and run reports are written under the configured output directory.

## Adjust the run

Edit `app-config.yml` to change the input, languages, models, or PDF appearance. See the [configuration guide](docs/docs/configuration.md) for `app-config.yml` options and the [LLM provider guide](docs/docs/guides/external-llms.md) for provider setup.

Put database settings and provider credentials in `.env`.

## Install as an SDK

From your application project's root, add the latest commit on `main` with uv:

```shell
uv add git+https://github.com/jnunez2301/translate_pdf --branch main
```

To pin a specific release, install its Git tag instead:

```shell
uv add git+https://github.com/jnunez2301/translate_pdf --tag v0.1.0
```

Replace `v0.1.0` with any tag published in the repository. The current checkout has no tags yet, so the example works after a release tag is created and pushed. Tags should match the package version in `pyproject.toml`. uv records the selected commit in `uv.lock`; to update a project already using the `main` branch, run `uv lock --upgrade-package translate-pdf`.

See the [SDK guide](docs/docs/sdk/index.md) for how to use the processing steps from Python.

## More documentation

To preview the documentation site, run `npm install` and `npm run start` from `docs/` (Node.js 20 or newer).