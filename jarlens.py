#!/usr/bin/env python3
"""JarLens — read any GitHub repository in one command.

Fetches a repository's metadata, its full file tree and every text file, and
renders the whole thing into a single Markdown report (or JSON) — perfect for
offline reading, review preparation, or dropping an entire codebase into an
LLM's context window. Python 3.9+, standard library only.
"""

import argparse
import base64
import fnmatch
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

API_ROOT = "https://api.github.com"
USER_AGENT = "jarlens/1.0 (+https://github.com/Daronely/JarLens)"
DEFAULT_MAX_BYTES = 256 * 1024

LANG_BY_EXT = {
    ".py": "python", ".js": "javascript", ".mjs": "javascript",
    ".ts": "typescript", ".kt": "kotlin", ".kts": "kotlin", ".java": "java",
    ".rs": "rust", ".go": "go", ".rb": "ruby", ".php": "php", ".cs": "csharp",
    ".c": "c", ".h": "c", ".cpp": "cpp", ".hpp": "cpp", ".swift": "swift",
    ".md": "markdown", ".json": "json", ".yml": "yaml", ".yaml": "yaml",
    ".toml": "toml", ".ini": "ini", ".cfg": "ini", ".html": "html",
    ".htm": "html", ".css": "css", ".scss": "scss", ".sh": "bash",
    ".bash": "bash", ".zsh": "bash", ".sql": "sql", ".xml": "xml",
    ".gradle": "groovy", ".svg": "xml", ".dockerfile": "dockerfile",
    "Dockerfile": "dockerfile", "Makefile": "makefile", ".lock": "",
}

REPO_KEYS = ("full_name", "description", "default_branch", "created_at",
             "pushed_at", "stargazers_count", "forks_count", "open_issues_count",
             "size", "language", "license", "archived", "topics")


# --------------------------------------------------------------------------
# GitHub REST helper
# --------------------------------------------------------------------------

class ApiError(RuntimeError):
    def __init__(self, method, url, status, detail=""):
        super().__init__(f"{method} {url} -> HTTP {status}{': ' + detail if detail else ''}")
        self.status = status


class Api:
    def __init__(self, token=None, root=API_ROOT, max_attempts=3):
        self.token = token
        self.root = root.rstrip("/")
        self.max_attempts = max_attempts

    def _open(self, method, path, data=None, headers=None):
        url = path if path.startswith("http") else self.root + path
        headers = dict(headers or {})
        headers["User-Agent"] = USER_AGENT
        headers["Accept"] = headers.get("Accept", "application/vnd.github+json")
        headers["X-GitHub-Api-Version"] = "2022-11-28"
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        for attempt in range(self.max_attempts):
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req) as resp:
                    return resp.read()
            except urllib.error.HTTPError as err:
                if err.code == 404:
                    raise ApiError(method, url, 404, "not found") from err
                if err.code in (403, 429) and attempt + 1 < self.max_attempts:
                    wait = _retry_seconds(err)
                    if wait is not None:
                        time.sleep(wait)
                        continue
                detail = ""
                try:
                    detail = str(json.loads(err.read() or b"{}").get("message", ""))
                except Exception:
                    pass
                raise ApiError(method, url, err.code, detail) from err
            except urllib.error.URLError as err:
                if attempt + 1 < self.max_attempts:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise ApiError(method, url, 0, str(err.reason)) from err
        raise ApiError(method, url, 0, "retries exhausted")

    def get_json(self, path):
        return json.loads(self._open("GET", path)
                         .decode("utf-8", "replace") or "{}")


def _retry_seconds(err):
    header = err.headers.get("Retry-After") if err.headers else None
    if header is not None:
        try:
            return min(int(header), 30)
        except ValueError:
            pass
    if (err.headers or {}).get("X-RateLimit-Remaining") == "0":
        try:
            reset = int(err.headers.get("X-RateLimit-Reset", "0"))
        except ValueError:
            reset = 0
        if reset:
            return max(0.0, min(reset - time.time() + 1, 60))
    return None


# --------------------------------------------------------------------------
# Fetching
# --------------------------------------------------------------------------

def fetch_repo(api, repo):
    return api.get_json(f"/repos/{repo}")


def fetch_tree(api, repo, ref):
    data = api.get_json(f"/repos/{repo}/git/trees/{ref}?recursive=1")
    return data.get("tree", []), bool(data.get("truncated"))


def fetch_blob(api, repo, sha):
    blob = api.get_json(f"/repos/{repo}/git/blobs/{sha}")
    if blob.get("encoding") == "base64":
        return base64.b64decode(blob.get("content", "") or b"")
    return (blob.get("content", "") or "").encode("utf-8")


def decode_text(data):
    """Return (text, binary). Never raises: undecodable bytes fall back to
    latin-1, and NUL bytes mark the file as binary."""
    if b"\x00" in data[:8192]:
        return "", True
    try:
        return data.decode("utf-8"), False
    except UnicodeDecodeError:
        return data.decode("latin-1"), False


# --------------------------------------------------------------------------
# Filtering and rendering
# --------------------------------------------------------------------------

def split_globs(raw):
    out = []
    for item in raw or []:
        out.extend(g.strip() for g in re.split(r"[,\s]+", item) if g.strip())
    return out


def path_matches(path, patterns):
    """fnmatch over the whole path; an empty pattern list matches everything."""
    if not patterns:
        return True
    return any(fnmatch.fnmatch(path, p) for p in patterns)


def fence_for(path):
    name = os.path.basename(path)
    if name in LANG_BY_EXT:
        return LANG_BY_EXT[name]
    return LANG_BY_EXT.get(os.path.splitext(path)[1].lower(), "")


def _human(n):
    value = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def render_markdown(repo, ref, entries, files, truncated):
    lines = [f"# {repo.get('full_name', '?')}", ""]
    if repo.get("description"):
        lines += [repo["description"], ""]
    meta = [f"default branch: {repo.get('default_branch', '?')}",
            f"ref: {ref}",
            f"stars: {repo.get('stargazers_count', 0)}",
            f"pushed: {repo.get('pushed_at', '?')}",
            f"license: {(repo.get('license') or {}).get('spdx_id', 'none')}"]
    lines.append("- " + " | ".join(meta))
    if repo.get("archived"):
        lines.append("- **archived repository**")
    lines.append(f"- {len(files)} of {len(entries)} entries shown as files"
                 + (" — **tree truncated by GitHub**" if truncated else ""))
    lines += ["", "## Tree", "", "```"]
    for e in entries:
        kind = {"blob": "f", "tree": "d", "commit": "s"}.get(e.get("type"), "?")
        size = f" {_human(e['size'])}" if e.get("size") is not None else ""
        lines.append(f"{kind} {e.get('path', '?')}{size}")
    lines += ["```"]
    if files:
        lines += ["", "## Files", ""]
        for f in files:
            lines.append(f"### `{f['path']}` ({_human(f['size'])})")
            lines.append("")
            if f["binary"]:
                lines.append(f"```text\n[binary file — {f['size']} bytes, content skipped]\n```")
            else:
                fence = fence_for(f["path"]) or "text"
                lines.append(f"```{fence}")
                lines.append(f["content"].rstrip("\n"))
                if f["truncated"]:
                    lines.append(f"[... truncated at {f['truncated_at']} bytes ...]")
                lines.append("```")
            lines.append("")
    lines.append("---")
    lines.append(f"*Generated by [JarLens](https://github.com/Daronely/JarLens)*")
    return "\n".join(lines)


def render_json(repo, ref, entries, files, truncated):
    return json.dumps({
        "repo": {k: repo.get(k) for k in REPO_KEYS},
        "ref": ref,
        "truncated": truncated,
        "tree": entries,
        "files": files,
    }, ensure_ascii=False, indent=2)


# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------

def collect(api, repo, ref, include=None, exclude=None, max_bytes=DEFAULT_MAX_BYTES,
            with_files=True, log=None):
    repo_data = fetch_repo(api, repo)
    entries, truncated = fetch_tree(api, repo, ref)
    blobs = [e for e in entries if e.get("type") == "blob"]

    picked = []
    for e in blobs:
        path = e.get("path", "")
        if include and not path_matches(path, include):
            continue
        if exclude and path_matches(path, exclude):
            continue
        picked.append(e)

    files = []
    if with_files:
        for i, e in enumerate(picked, 1):
            data = fetch_blob(api, repo, e["sha"])
            text, binary = decode_text(data)
            truncated_file = not binary and len(text.encode("utf-8")) > max_bytes
            if truncated_file:
                raw = text.encode("utf-8")[:max_bytes]
                text = raw.decode("utf-8", "ignore")
            files.append({"path": e["path"], "size": e.get("size", len(data)),
                          "binary": binary, "truncated": truncated_file,
                          "truncated_at": max_bytes,
                          "content": text})
            if log:
                state = "binary" if binary else "ok" + (" (truncated)" if truncated_file else "")
                log(f"blob [{i}/{len(picked)}] {e['path']} — {state}")
    return repo_data, entries, picked, files, truncated


def main(argv=None, api=None):
    p = argparse.ArgumentParser(
        prog="jarlens",
        description="Read any GitHub repository in one command — metadata, tree "
                    "and every text file as one Markdown (or JSON) report.")
    p.add_argument("repo", help="repository to read, as owner/name")
    p.add_argument("--ref", default="HEAD",
                   help="branch, tag or commit to read (default: HEAD)")
    p.add_argument("--out", default=None,
                   help="write the report to this file instead of stdout")
    p.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    p.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES,
                   help="truncate files larger than this (default: 262144)")
    p.add_argument("--include", action="append", default=[],
                   help="only read files matching these globs (repeatable)")
    p.add_argument("--exclude", action="append", default=[],
                   help="skip files matching these globs (repeatable)")
    p.add_argument("--no-files", action="store_true",
                   help="metadata and tree only — fetch no file contents")
    p.add_argument("--quiet", action="store_true", help="suppress progress output")
    args = p.parse_args(argv)

    log = (lambda *a: None) if args.quiet else (lambda *a: print(*a, file=sys.stderr))
    if api is None:
        api = Api(os.environ.get("GITHUB_TOKEN", "").strip() or None)
    include, exclude = split_globs(args.include), split_globs(args.exclude)

    try:
        repo_data, entries, picked, files, truncated = collect(
            api, args.repo, args.ref, include, exclude,
            max_bytes=args.max_bytes, with_files=not args.no_files, log=log)
    except ApiError as err:
        print(f"jarlens: {err}", file=sys.stderr)
        return 1
    log(f"repo {repo_data['full_name']}: {len(entries)} tree entries, "
        f"{len(picked)} files read")
    if truncated:
        log("warning: GitHub truncated this tree — some paths are missing")

    report = (render_json if args.json else render_markdown)(
        repo_data, args.ref, entries, files, truncated)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(report)
        log(f"wrote {args.out}")
    else:
        print(report)
    return 0


def main_cli():
    sys.exit(main(sys.argv[1:]))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
