---
id: run-locally
title: Run everything locally
sidebar_position: 1
---

import Tabs from '@theme/Tabs';
import TabItem from '@theme/TabItem';

# Run everything locally

This setup runs the Python app and PostgreSQL on your computer. OCR and translation can use local providers; the sample config uses Ollama models for its OCR and translation defaults. If you use a hosted model, follow [Using external LLMs](external-llms.md).

Choose Windows, Linux, or macOS in the command tabs. Your selection carries across the command examples.

## 1. Start the database

Make sure `.env` has local database settings, then start PostgreSQL:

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

Check that the container is healthy:

<Tabs groupId="operating-system" defaultValue="windows">
  <TabItem value="windows" label="Windows">

```powershell
docker compose ps
```

  </TabItem>
  <TabItem value="linux" label="Linux">

```bash
docker compose ps
```

  </TabItem>
  <TabItem value="macos" label="macOS">

```bash
docker compose ps
```

  </TabItem>
</Tabs>

## 2. Install and prepare the app

From the repository root:

<Tabs groupId="operating-system" defaultValue="windows">
  <TabItem value="windows" label="Windows">

```powershell
uv sync
New-Item -ItemType Directory -Force assets/input, assets/output
```

  </TabItem>
  <TabItem value="linux" label="Linux">

```bash
uv sync
mkdir -p assets/input assets/output
```

  </TabItem>
  <TabItem value="macos" label="macOS">

```bash
uv sync
mkdir -p assets/input assets/output
```

  </TabItem>
</Tabs>

Copy a PDF into `assets/input/`. With the example config, name it `MULTIPLE_PAGE_SCANNED.pdf`. Set `document.name` in `app-config.yml` if you want to use a different filename.

## 3. Configure local model services

The example config uses `ollama_chat/gemma4:12b` for optional LLM OCR and `ollama_chat/translategemma:12b` for translation. Make sure the selected models are available from your local Ollama server. The default endpoint is `http://localhost:11434`; otherwise set `api_base` to the address of your model service and choose model names supported by that service.

The example `text2pdf.llm` is a hosted DeepSeek model. To keep lettering decisions local too, change its model to a local model, for example:

```yaml
text2pdf:
  llm:
    model: ollama_chat/gemma4:12b
    API_KEY_LLM: null
    api_base: http://localhost:11434
```

For `comic`, `manga`, or `manhwa`, choose a local model that supports image input.

The default OCR provider is `rapidocr`, which uses local OCR rather than an LLM. Set `ocr.provider: llm_ocr` to have a vision model read rendered page images. Visual document types also need image-capable model support for lettering.

## 4. Run and review the PDF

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

Open the PDF generated in `assets/output/` and review pages with small text, complex layouts, or visual lettering. Processing data and reusable PDF data are stored in PostgreSQL; files in the output directory are exports for use outside the app.

To force every step to run instead of reusing cache entries, set `no_cache: true` in `app-config.yml` and run the command again.

## Stop PostgreSQL

<Tabs groupId="operating-system" defaultValue="windows">
  <TabItem value="windows" label="Windows">

```powershell
docker compose down
```

  </TabItem>
  <TabItem value="linux" label="Linux">

```bash
docker compose down
```

  </TabItem>
  <TabItem value="macos" label="macOS">

```bash
docker compose down
```

  </TabItem>
</Tabs>

This stops the container. Database files remain in the folder configured by `POSTGRES_DATA_DIR` (by default, `data/db-data`).
