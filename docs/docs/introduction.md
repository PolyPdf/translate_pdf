---
id: introduction
title: Introduction
slug: /
sidebar_position: 1
---

# Translate PDF

Translate PDF turns a digital or scanned PDF into a translated PDF. It extracts text from each page, translates the text, then places the result into a new document. For visual documents such as comics and manga, it can use a vision-capable language model to help match translated lettering to the page.

The application runs three steps:

1. **OCR and extraction** reads text and page information. Digital text is extracted directly where possible; scanned pages can be read by a local OCR engine or a vision model.
2. **Translation** sends extracted text to the configured translation model.
3. **PDF rendering** places translations on the page and writes the finished PDF to the output directory.

PostgreSQL stores processing data and reusable results. The exported PDF is written to disk for you to open and share.

## Documentation map

- [Install the app and its local database](getting-started/installation.md)
- [Configure documents, OCR, translation, and rendering](configuration.md)
- [Run the full workflow locally](guides/run-locally.md)
- [Connect hosted or self-hosted LLM providers](guides/external-llms.md)
