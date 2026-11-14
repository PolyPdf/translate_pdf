---
id: cloning-repo
title: Cloning Repo
sidebar_position: 1
---

import Tabs from '@theme/Tabs';
import TabItem from '@theme/TabItem';

# Cloning Repo

The current setup runs the app from a local Git checkout. Install [Git](https://git-scm.com/downloads) and make sure you can access the public [Translate PDF repository](https://github.com/jnunez2301/translate_pdf).

To clone the repository and enter its folder, use the commands for your operating system:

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

Continue with [Installation](../installation.md) to configure the database, install Python dependencies, and run the app.
