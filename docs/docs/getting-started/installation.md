---
id: installation
title: Installation
sidebar_position: 1
---

import Tabs from '@theme/Tabs';
import TabItem from '@theme/TabItem';

# Installation

The app requires Python 3.14 and PostgreSQL. The repository uses [uv](https://docs.astral.sh/uv/) to create the Python environment from `pyproject.toml` and `uv.lock`. Docker Compose is the easiest way to start PostgreSQL for local use.

Choose Windows, Linux, or macOS in the command tabs. Your selection carries across the command examples.

## 1. Clone the repository

Clone the [Translate PDF repository](https://github.com/jnunez2301/translate_pdf) and enter the checkout directory:

<Tabs groupId="operating-system" defaultValue="windows">
  <TabItem value="windows" label="Windows">

```powershell
git clone https://github.com/jnunez2301/translate_pdf.git
Set-Location translate_pdf
```

  </TabItem>
  <TabItem value="linux" label="Linux">

```bash
git clone https://github.com/jnunez2301/translate_pdf.git
cd translate_pdf
```

  </TabItem>
  <TabItem value="macos" label="macOS">

```bash
git clone https://github.com/jnunez2301/translate_pdf.git
cd translate_pdf
```

  </TabItem>
</Tabs>

The following commands assume you are at the repository root.

## 2. Prepare environment files

From the repository root, copy the example files:

<Tabs groupId="operating-system" defaultValue="windows">
  <TabItem value="windows" label="Windows">

```powershell
Copy-Item .env.example .env
Copy-Item app-config.example.yml app-config.yml
```

  </TabItem>
  <TabItem value="linux" label="Linux">

```bash
cp .env.example .env
cp app-config.example.yml app-config.yml
```

  </TabItem>
  <TabItem value="macos" label="macOS">

```bash
cp .env.example .env
cp app-config.example.yml app-config.yml
```

  </TabItem>
</Tabs>

Edit `.env` and replace the example database passwords. Keep `.env` private; it is ignored by Git. The app connects with `APP_USER` and `APP_PASSWORD`. `POSTGRES_ROOT_PASSWORD` is used only to initialize the database container.

The database settings are:

| Variable | Purpose |
| --- | --- |
| `POSTGRES_ROOT_PASSWORD` | Password for the PostgreSQL administrator account in the container; required by Compose. |
| `POSTGRES_DB` | Database name; defaults to `translate_pdf`. |
| `APP_USER`, `APP_PASSWORD` | Application account created for the Python app; both are required by Compose. |
| `DB_HOST`, `DB_PORT` | Address used by the Python app. Defaults are `localhost` and `5432`. |
| `POSTGRES_DATA_DIR` | Host folder for database files; defaults to `./data/db-data`. |
| `DEV_MODE` | Defaults to `False` in Compose. Set to `True` in `.env` to enable [end-to-end benchmarks](../guides/end-to-end.md) and create their tables during database initialization. |

## 3. Start PostgreSQL

<Tabs groupId="operating-system" defaultValue="windows">
  <TabItem value="windows" label="Windows">

```powershell
docker compose up -d postgres
```

  </TabItem>
  <TabItem value="linux" label="Linux">

```bash
docker compose up -d postgres
```

  </TabItem>
  <TabItem value="macos" label="macOS">

```bash
docker compose up -d postgres
```

  </TabItem>
</Tabs>

On first startup with an empty data directory, Compose initializes the database using the SQL files in `database/`. The default `.env.example` settings expose PostgreSQL on `localhost:5432` and store its data under `data/db-data`.

## 4. Install Python dependencies

Install Python 3.14, then from the repository root run:

<Tabs groupId="operating-system" defaultValue="windows">
  <TabItem value="windows" label="Windows">

```powershell
uv sync
```

  </TabItem>
  <TabItem value="linux" label="Linux">

```bash
uv sync
```

  </TabItem>
  <TabItem value="macos" label="macOS">

```bash
uv sync
```

  </TabItem>
</Tabs>

This creates the project environment and installs the application and its locked dependencies.

## 5. Add a PDF

By default, the app looks for `assets/input/MULTIPLE_PAGE_SCANNED.pdf`. Create the folder if needed and place a PDF there:

<Tabs groupId="operating-system" defaultValue="windows">
  <TabItem value="windows" label="Windows">

```powershell
New-Item -ItemType Directory -Force assets/input, assets/output
```

  </TabItem>
  <TabItem value="linux" label="Linux">

```bash
mkdir -p assets/input assets/output
```

  </TabItem>
  <TabItem value="macos" label="macOS">

```bash
mkdir -p assets/input assets/output
```

  </TabItem>
</Tabs>

To choose a different filename or folder, see [Configuration](../configuration.md).

Inputs must have a `.pdf` extension, a PDF header, and a final `%%EOF` marker. PyMuPDF checks the detected format, format metadata, and page structure before cache lookup or OCR. The app rejects empty files, PDFs that require a password, and PDFs that the parser has to repair. Title and author metadata are optional.

## 6. Run the app

<Tabs groupId="operating-system" defaultValue="windows">
  <TabItem value="windows" label="Windows">

```powershell
uv run translate-pdf
```

  </TabItem>
  <TabItem value="linux" label="Linux">

```bash
uv run translate-pdf
```

  </TabItem>
  <TabItem value="macos" label="macOS">

```bash
uv run translate-pdf
```

  </TabItem>
</Tabs>

The translated PDF is written to `assets/output`. If the config names a different document, the input file must be named `<global.document.name>.pdf` in `global.paths.input`.

## Docusaurus documentation site

The documentation site itself requires Node.js 20 or newer. From the repository root, install its packages and start the preview server:

<Tabs groupId="operating-system" defaultValue="windows">
  <TabItem value="windows" label="Windows">

```powershell
Set-Location docs
npm install
npm run start
```

  </TabItem>
  <TabItem value="linux" label="Linux">

```bash
cd docs
npm install
npm run start
```

  </TabItem>
  <TabItem value="macos" label="macOS">

```bash
cd docs
npm install
npm run start
```

  </TabItem>
</Tabs>

The site opens at `http://localhost:3000`. Build a static copy with the command for your operating system; Docusaurus writes it to `docs/build/`.

<Tabs groupId="operating-system" defaultValue="windows">
  <TabItem value="windows" label="Windows">

```powershell
Set-Location docs
npm run build
```

  </TabItem>
  <TabItem value="linux" label="Linux">

```bash
cd docs
npm run build
```

  </TabItem>
  <TabItem value="macos" label="macOS">

```bash
cd docs
npm run build
```

  </TabItem>
</Tabs>

See the [Docusaurus installation guide](https://docusaurus.io/docs/installation) for other package managers and hosting options.
