# forge

The forge builds this profile. `build.py` reads `identity.yml`, asks the GitHub API for contributions
and public repositories, and writes every image in `assets/` plus the top-level `README.md`.

| File | Purpose |
|---|---|
| `identity.yml` | All the profile content. The only file meant to be edited. |
| `build.py` | Renders the SVGs (text converted to vector paths) and the README. |
| `data/github.json` | The last GitHub sync, written by the workflow. |
| `fonts/` | Cinzel, JetBrains Mono and Noto Serif JP — SIL Open Font License 1.1. |

It runs every day, on every change inside `forge/`, and on demand (Actions → forge → Run workflow)
through `.github/workflows/forge.yml`.

OPERA shows up to four public repositories — pinned ones first, then the most recently pushed — and
the Archive lists the rest. Both stay hidden until there is at least one public repository.
Forks, archived repositories and the profile repository itself are never shown.

Local build:

```bash
pip install -r forge/requirements.txt
python forge/build.py            # uses the last sync in forge/data/github.json
python forge/build.py --sample   # labelled sample contributions, for previews only
```
