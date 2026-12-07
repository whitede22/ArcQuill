<p align="center">
  <a href="https://github.com/whitede22/ArcQuill/releases/tag/v2.0.0"><img src="docs/showcase/v2/release-banner.png" width="100%" alt="ArcQuill V2.0.0 — Keep the words you find"></a>
</p>

<p align="center">
  <a href="https://github.com/whitede22/ArcQuill/releases/tag/v2.0.0"><img alt="Version 2.0.0" src="https://img.shields.io/badge/version-2.0.0-4A6FA5?style=flat-square"></a>
  <img alt="Windows x64" src="https://img.shields.io/badge/platform-Windows_x64-6A83A5?style=flat-square">
  <a href="https://github.com/whitede22/ArcQuill/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/whitede22/ArcQuill/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="License MIT" src="https://img.shields.io/badge/license-MIT-6B8B7D?style=flat-square"></a>
</p>

<p align="center"><b>A vocabulary notebook for the words you want to keep.</b><br>Keep the words you find</p>
<p align="center"><a href="README.zh-CN.md">简体中文</a> · English · <a href="https://github.com/whitede22/ArcQuill/releases/latest">Latest release</a> · <a href="CHANGELOG.md">Changelog</a></p>

ArcQuill is a Windows vocabulary notebook with an offline dictionary, personal notes, phrase collections and spaced repetition. Connect your own OpenAI-compatible service for additional explanations, examples and distinctions between similar words. Your vocabulary stays in a local database.

## Download

| Package | Download | Use |
| --- | --- | --- |
| **Installer** | [ArcQuill-v2.0.0-setup.exe](https://github.com/whitede22/ArcQuill/releases/download/v2.0.0/ArcQuill-v2.0.0-setup.exe) | Choose an installation folder and launch from a shortcut |
| **Portable** | [ArcQuill-v2.0.0-win64.zip](https://github.com/whitede22/ArcQuill/releases/download/v2.0.0/ArcQuill-v2.0.0-win64.zip) | Extract the complete folder and run `ArcQuill.exe` |
| Checksums | [SHA-256](https://github.com/whitede22/ArcQuill/releases/download/v2.0.0/ArcQuill-v2.0.0-SHA256SUMS.txt) | Verify either package |

For Windows x64. The offline dictionary is included and basic lookup needs no API key. To upgrade from 1.x, download either package above. Starting with 2.0, the update center can check, download, verify and restart to update. Existing vocabulary, notes and settings are retained.

## A calmer workspace for your vocabulary

<img src="docs/showcase/v2/lookup.png" width="100%" alt="ArcQuill 2.0 vocabulary workspace with exam badges and examples">

| Your workflow | What is included |
| --- | --- |
| **Look up and keep** | Offline lookup, optional model explanations, contextual examples, synonyms, collocations, notes and tags |
| **Remember at your pace** | Spaced repetition, focused cards, Space to reveal, 1 / 2 / 3 to grade, separate archive action |
| **Study exam vocabulary** | Searchable CET-4, CET-6 and postgraduate exam wordbooks, with membership badges in lookup details |
| **Make it comfortable** | Six themes, installed English font choices, backgrounds, reading mode and compact navigation |
| **Take your words with you** | Plain text, word lists, Markdown, PDF, CSV, Anki and JSON exports, plus backup and restore |
| **Stay up to date** | Startup checks, an update center, verified downloads, restart-to-update, installer and portable packages |

### Exam wordbooks

<img src="docs/showcase/v2/wordbooks.png" width="640" alt="Searchable exam wordbooks">

CET-4: **3,849** entries. CET-6: **5,407**. Postgraduate exam: **4,801**. Open a word from a book to look it up and save it. Exam badges are separate from personal tags and support recorded dictionary inflections.

The lists are derived from the exam tags in [ECDICT 1.0.28](https://github.com/skywind3000/ECDICT), with its MIT notice included. They are study references; absence from a list does not establish exclusion from an official exam syllabus. See [data and font notes](docs/STUDY_FEATURES.md).

### Focus on remembering

<img src="docs/showcase/v2/review.png" width="100%" alt="Focused review card with keyboard controls">

Recall first, reveal the definition, then grade your memory. Archive words that no longer need review and bring them back when needed.

### The same feather, a new welcome

<img src="docs/showcase/v2/welcome.png" width="760" alt="ArcQuill welcome screen with its original feather wordmark">

Choose an installed English font in Settings → Appearance. Preview immediately, save across restarts, or cancel to restore the previous choice. The original image wordmark stays intact. The welcome screen appears on first use or a tutorial update; normal launches go straight to the workspace.

<details>
<summary>English font settings and dark appearance</summary>

<img src="docs/showcase/v2/appearance.png" width="760" alt="English font preference and live preview">
<img src="docs/showcase/v2/welcome-dark.png" width="760" alt="Dark welcome screen">

</details>

## Getting started

1. Install or extract the complete package and launch ArcQuill.
2. Enter an English word and press Enter. Results are saved to your vocabulary.
3. Add your own notes and tags, or collect a useful collocation.
4. Open the review page and use Space and 1 / 2 / 3 to complete a session.

For model-assisted explanations, configure an OpenAI-compatible endpoint, model and your own API key in Settings. Your chosen service may charge for API use. This step is optional for offline lookup.

## Data and privacy

- The default data folder is `~/.arcquill`. Upgrades reuse it; `ARCQUILL_HOME` can select another location.
- Offline lookup stays local. Model mode sends the query and context you provide to your selected service.
- Update checks read public GitHub release information. Local usage statistics are optional and are not uploaded automatically.
- Backup, restore and export run when you request them. See [distribution notes](docs/DISTRIBUTION.md).

## Run from source

```powershell
py -3.13 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.lock
.venv/Scripts/python.exe scripts/fetch_dict.py
.venv/Scripts/python.exe run.py
```

[CI](https://github.com/whitede22/ArcQuill/actions/workflows/ci.yml) runs nine suites covering core behavior, the GUI, native navigation, study features, HTTP, locking, migration, updates and packaging. See [building and distribution](docs/DISTRIBUTION.md).

## Contributing

[Open an issue](https://github.com/whitede22/ArcQuill/issues) with your version and reproduction steps. See [CONTRIBUTING.md](CONTRIBUTING.md) for the repository layout, checks and commit conventions.

---

[MIT License](LICENSE) · made by **whitede22** · [Report an issue](https://github.com/whitede22/ArcQuill/issues)
