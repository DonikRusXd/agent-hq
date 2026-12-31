# Third-party materials and provenance

The scope of this inventory is the **standalone task-board distribution**, not other software with a similar name. Its core runs with Python's standard library (including the `sqlite3` interface). The local dashboard is served as HTML, CSS and JavaScript. There is no required npm install, downloaded model, remote font or cloud account in the documented workflow.

Python, its standard library, SQLite and the user's browser are provided by the environment. This repository does not distribute their installers. The dashboard is not the native WebView2 desktop shell from the larger project. Do not attribute unrelated desktop packages to this distribution or assume their license covers the board itself.

## Adding an outside dependency or asset

1. Identify the exact material that will ship, including copied snippets, fonts, icons, examples, bundled binaries and generated build artifacts.
2. Record its component name, version or commit, source URL, affected paths, copyright notice, license identifier and required notices. If an individual file has different terms, list that file separately.
3. Check whether you have permission to redistribute it and whether modifications, attribution or license copies must be noted. Keep the upstream text where its terms require it. A link or an entry in a dependency manifest is not a substitute.
4. If the origin or rights are unclear, leave the material out until the maintainer can verify them. Do not submit third-party logos, screenshots of private chats or copied real data as demo content.

Use this template for new additions:

| Component / version | Files in this repository | Source and revision | Terms / notices | Changes made |
| --- | --- | --- | --- | --- |
| _Fill in for each external component_ | | | | |

The standalone project is licensed under the [ISC License](../LICENSE), copyright (c) 2026 DonikRusXd. This license does not override separately applicable third-party terms. Preserve all upstream notices required for any future external components and update this inventory accordingly.
