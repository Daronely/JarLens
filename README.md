<div align="center">

# 🫙 JarLens

**Read any GitHub repository in one command — the whole repo, in one report.**

[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-0b0b0f.svg)](jarlens.py)
[![License: MIT](https://img.shields.io/badge/license-MIT-0b0b0f.svg)](LICENSE)
[![No dependencies](https://img.shields.io/badge/dependencies-0-4ade80.svg)](pyproject.toml)
[![tests](https://img.shields.io/badge/tests-unittest_16-0b0b0f.svg)](tests/test_jarlens.py)

</div>

---

## Why

Reading a repository on github.com is a hundred clicks. Cloning it is a
hundred megabytes. When what you actually want is to **read the code** —
review it, archive it, or hand it to a language model — you need it all in one
place.

JarLens turns any public (or tokened private) repository into **one Markdown
report**: metadata, the complete file tree, and every text file in fenced,
syntax-tagged code blocks. Or the same thing as JSON.

```bash
# one file, no install:
curl -fsSL https://raw.githubusercontent.com/Daronely/JarLens/main/jarlens.py -o jarlens.py

python3 jarlens.py Daronely/jar-bug-hunter              # report on stdout
python3 jarlens.py Daronely/jar-bug-hunter --out repo.md
python3 jarlens.py Daronely/jar-bug-hunter --json > repo.json
```

`GITHUB_TOKEN` in the environment is optional — it raises the rate limit from
60 to 5,000 requests/hour and unlocks private repositories.

## The report

```markdown
# Daronely/jar-bug-hunter

🫙 Jar Bug Hunter — an agent skill + toolkit that hunts real bugs...

- default branch: main | ref: HEAD | stars: 1 | pushed: 2026-12-07 | license: MIT
- 24 of 28 entries shown as files

## Tree

f .gitignore 109 B
d docs
f docs/HONORS.md 1.6 KB
...

## Files

### `jarhunt/__main__.py` (7.2 KB)

```python
...
```
```

## Options

| Option | Default | Meaning |
| --- | --- | --- |
| `repo` | *(required)* | `owner/name` to read. |
| `--ref` | `HEAD` | Branch, tag or commit to read. |
| `--out` | stdout | Write the report to a file instead. |
| `--json` | Markdown | Emit JSON (`repo`, `ref`, `truncated`, `tree`, `files`). |
| `--max-bytes` | 262144 | Truncate files larger than this (marked, never silent). |
| `--include` | everything | Only read files matching these globs (repeatable). |
| `--exclude` | nothing | Skip files matching these globs (repeatable). |
| `--no-files` | — | Metadata and tree only, fetch no file contents. |
| `--quiet` | — | No progress output on stderr. |

Globs are `fnmatch` against the whole path, and both `--include "*.py, *.md"`
(comma or space separated) and repeated flags work.

## What it is careful about

- **Binary never leaks into the report** — a NUL byte in the first 8 KiB
  marks the file as binary and it is listed but skipped.
- **Undecodable bytes never crash it** — UTF-8 first, latin-1 as a lossless
  fallback.
- **Truncation is always visible** — a cut file ends with
  `[... truncated at N bytes ...]`, and a GitHub-side tree truncation is a
  stderr warning plus a bold note in the report.
- **Rate limits are respected** — `Retry-After` and the rate-limit reset
  window are honoured (three attempts, capped at 30 s each).

## Use cases

- **Feed a repo to an LLM** — `python3 jarlens.py owner/repo --out repo.md`
  then attach the file. Agents read repositories this way instead of
  cloning.
- **Offline reading** — one Markdown file for a flight or a train.
- **Review preparation** — see the whole change surface at once, with the
  tree right above the files.
- **Snapshot archival** — `--json` gives you a structured, diffable record.

## For agents

JarLens is written to be handed to a coding agent:

```text
Read the repository first: python3 jarlens.py owner/repo --out repo.md
It is read-only, rate-limit aware, and never prints binary content.
```

The tests cover language detection, charset fallback, binary detection,
truncation, include/exclude filtering, both renderers and an end-to-end run
against a fake API — `python3 -m unittest discover -s tests -v`.

## Philosophy

- One file, standard library only, Python 3.9+.
- A report you can read in any editor, with nothing hidden.
- Read-only: JarLens never writes anywhere except `--out`.

---

## راهنمای سریع (فارسی)

**جالنز** یک ریپوی گیت‌هاب را با یک فرمان به یک گزارشِ مارک‌داون تبدیل
می‌کند: مشخصات، درخت کامل فایل‌ها و متنِ همه‌ی فایل‌ها، در یک جا.

```bash
python3 jarlens.py Daronely/jar-bug-hunter --out repo.md
python3 jarlens.py owner/repo --include "src/*" --exclude "*.md"   # فقط کدها
python3 jarlens.py owner/repo --json > repo.json                   # خروجی JSON
```

- توکن اختیاری است: با `GITHUB_TOKEN` سقف درخواست از ۶۰ به ۵٬۰۰۰ در ساعت
  می‌رسد و ریپوهای خصوصی هم خوانده می‌شوند.
- فایل‌های باینری فقط فهرست می‌شوند و محتوایشان در گزارش نمی‌آید؛ فایل‌های
  بزرگ‌تر از سقف، با ذکرِ همان نقطه، بریده می‌شوند.
