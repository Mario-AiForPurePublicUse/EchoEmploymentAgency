"""A read-only reader for a product's GitHub repository, through GitHub's own REST API (https://docs.github.com/rest). It can read and nothing else: there is no function here that
writes, creates, comments, merges, tags, pushes or deletes, and every request it makes is a GET.

Nothing is contacted unless a person presses Refresh for a product that has a repository registered, and no credential is used or needed to build, test or run Echo. To use it
for real the owner creates a fine-grained personal access token limited to the one repository, with these read-only permissions and no others:
  Metadata: read, Contents: read (the five documents), Checks: read, Commit statuses: read (the CI result).
and sets it as ECHO_GITHUB_TOKEN. A public repository can be read without a token, within GitHub's low limit for anonymous requests.

What it does about the ways GitHub can fail, each reported with its stage, its code and GitHub's own words, never as a generic error:
- Rate limits: the headers (X-RateLimit-Remaining/-Reset, Retry-After) are read; an exhausted limit becomes a GitHubError with the time it ends, and the caller does not call again until then.
- A repository that does not exist or that the token cannot see answers 404 either way; the message says both.
- A file larger than 1 MB, or one that is not a plain file, is refused.
- A network failure keeps the operating system's own error.
The transport is injectable so every one of these is tested without a network.
"""
import base64
import json
import os
import re
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
REPO = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/(?!\.{1,2}$)[A-Za-z0-9_.-]{1,100}$")      # a GitHub owner is letters, digits and hyphens; a repository is not "." or ".."
PATHS = ("release/releases.json", "CHANGELOG.md", "docs/audit.md", "docs/roadmap.md", "docs/testing.md")       # the only files it will fetch
MAX_FILE = 1_000_000


class GitHubError(Exception):
    def __init__(self, stage: str, code: str, detail: str, status: int | None = None, retry_at: float | None = None):
        super().__init__(f"[{stage}/{code}] {detail}")
        self.stage, self.code, self.detail, self.status, self.retry_at = stage, code, detail, status, retry_at


def _urllib(method: str, url: str, headers: dict) -> tuple[int, dict, bytes]:
    if method != "GET":
        raise GitHubError("request", "read_only", f"{method} is not allowed: this reader only reads.")
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=10) as reply:
            return reply.status, {k.lower(): v for k, v in reply.headers.items()}, reply.read(MAX_FILE * 2)
    except urllib.error.HTTPError as err:
        return err.code, {k.lower(): v for k, v in err.headers.items()}, err.read(65536)
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise GitHubError("network", "unreachable", f"{type(err).__name__}: {err}") from err


class Reader:
    def __init__(self, token: str | None = None, transport=None, clock=time.time):
        self.token = os.environ.get("ECHO_GITHUB_TOKEN", "") if token is None else token
        self.transport, self.clock = transport or _urllib, clock
        self.rate = {"remaining": None, "reset": None}

    def _get(self, path: str, accept: str = "application/vnd.github+json") -> tuple[int, dict, bytes]:
        headers = {"Accept": accept, "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "echo-employment-agency-readonly"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        status, h, body = self.transport("GET", API + path, headers)
        if "x-ratelimit-remaining" in h:
            self.rate = {"remaining": int(h["x-ratelimit-remaining"]), "reset": int(h.get("x-ratelimit-reset", 0))}
        if status in (403, 429) and (h.get("x-ratelimit-remaining") == "0" or "retry-after" in h or b"rate limit" in body.lower()):
            at = float(h["x-ratelimit-reset"]) if "x-ratelimit-reset" in h else self.clock() + float(h.get("retry-after", 60))
            raise GitHubError("rate_limit", "exhausted", f"GitHub's request limit is used up until {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(at))}.", status, at)
        if status == 401:
            raise GitHubError("auth", "bad_credentials", "GitHub refused the token (expired, revoked or wrong).", 401)
        if status == 404:
            raise GitHubError("lookup", "not_found", "GitHub says it does not exist, or the token cannot see it (GitHub answers 404 for both).", 404)
        if status >= 400:
            raise GitHubError("api", f"http_{status}", f"GitHub answered {status}: {body[:200].decode('utf-8', 'replace')}", status)
        return status, h, body

    @staticmethod
    def _repo(owner_repo: str) -> str:
        if not REPO.match(owner_repo or ""):
            raise GitHubError("request", "bad_repository", "A repository is written owner/name.")
        return owner_repo

    def head(self, owner_repo: str, branch: str) -> str:
        """The commit a branch points at now: its full 40-character sha, as GitHub reports it."""
        if not re.match(r"^[A-Za-z0-9_./-]{1,200}$", branch or ""):
            raise GitHubError("request", "bad_branch", "That is not a branch name.")
        _, _, body = self._get(f"/repos/{self._repo(owner_repo)}/commits/{branch}", "application/vnd.github.sha")
        sha = body.decode("ascii", "replace").strip()
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise GitHubError("api", "unexpected_answer", f"GitHub did not answer with a commit identifier: {sha[:80]!r}.")
        return sha

    def file(self, owner_repo: str, path: str, sha: str) -> dict | None:
        """One of the five documents as it was at this exact commit, or None if the repository does not have it."""
        if path not in PATHS:
            raise GitHubError("request", "path_not_allowed", f"Only these files are read: {', '.join(PATHS)}.")
        try:
            _, _, body = self._get(f"/repos/{self._repo(owner_repo)}/contents/{path}?ref={sha}")
        except GitHubError as err:
            if err.code == "not_found" and err.stage == "lookup":
                return None
            raise
        doc = json.loads(body)
        if not isinstance(doc, dict) or doc.get("type") != "file" or doc.get("encoding") != "base64":
            raise GitHubError("api", "not_a_file", f"{path} is not a plain file at that commit.")
        if int(doc.get("size", 0)) > MAX_FILE:
            raise GitHubError("api", "too_large", f"{path} is {doc.get('size')} bytes; the limit is {MAX_FILE}.")
        try:
            text = base64.b64decode(doc["content"]).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as err:
            raise GitHubError("api", "not_text", f"{path} is not UTF-8 text ({type(err).__name__}).") from err
        return {"text": text, "blob_sha": doc.get("sha", ""), "size": len(text.encode())}

    def checks(self, owner_repo: str, sha: str) -> list[dict]:
        """The CI check runs GitHub holds for this commit: name, state, conclusion and when it finished."""
        _, _, body = self._get(f"/repos/{self._repo(owner_repo)}/commits/{sha}/check-runs?per_page=100")
        runs = json.loads(body).get("check_runs", [])
        return [{"name": str(r.get("name", ""))[:100], "status": r.get("status", ""), "conclusion": r.get("conclusion") or "", "completed_at": r.get("completed_at") or ""} for r in runs]
