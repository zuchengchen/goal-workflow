#!/usr/bin/env python3
"""Install or update goal-workflow from a repository root URL.

The updater is independent of Codex's system skill-installer. It validates the
downloaded bundle without executing downloaded repository code, performs a
cross-platform staged replacement, and protects the target with a lock.
"""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import errno
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen
import zipfile


DEFAULT_URL = "https://github.com/zuchengchen/goal-workflow"
DEFAULT_REF = "master"
SKILL_NAME = "goal-workflow"
EXPECTED_BUNDLE_FILES = ("SKILL.md", "agents/openai.yaml")
STAGE_MARKER = ".goal-workflow-stage"
FULL_SHA_RE = re.compile(r"[0-9a-fA-F]{40}")
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_EXTRACTED_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 4096
DOWNLOAD_RETRIES = 3
DOWNLOAD_CHUNK_BYTES = 64 * 1024
LOCK_NAME = ".goal-workflow.update.lock"
LOCK_TIMEOUT_SECONDS = 120
LOCK_INIT_GRACE_SECONDS = 5
RETRYABLE_HTTP_CODES = {408, 425, 429, 500, 502, 503, 504}


class UpdateError(Exception):
    """An expected updater failure that should be shown without a traceback."""


def _decode_scalar(raw: str) -> str:
    """Read the same restricted YAML string subset as the repository validator."""
    value = raw.strip()
    if not value:
        raise UpdateError("empty YAML scalar")
    if value.startswith('"'):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            raise UpdateError(f"invalid quoted metadata value: {value}") from exc
        if not isinstance(parsed, str):
            raise UpdateError("metadata values must be strings")
        return parsed
    if value.startswith("'"):
        if re.fullmatch(r"'(?:[^']|'')*'", value) is None:
            raise UpdateError(f"invalid quoted metadata value: {value}")
        return value[1:-1].replace("''", "'")
    if (
        value[0] in "!&*[]{}#|>@`%"
        or re.match(r"[-?:](?:\s|$)", value) is not None
        or re.search(r":(?:\s|$)|\s#", value) is not None
        or value.lower() in {"null", "~", "true", "false", "yes", "no", "on", "off", "<<", "="}
        or re.match(r"[-+]?(?:[0-9]|\.[0-9]|\.(?:inf|nan)\b)", value, re.IGNORECASE)
        is not None
    ):
        raise UpdateError(f"unsupported plain YAML scalar; quote string values: {value}")
    return value


def _parse_frontmatter(path: Path) -> tuple[dict[str, str], str]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise UpdateError(f"could not read {path}: {exc}") from exc
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        raise UpdateError(f"{path} must start with YAML frontmatter")
    try:
        closing = lines.index("---", 1)
    except ValueError as exc:
        raise UpdateError(f"{path} has no closing YAML frontmatter delimiter") from exc

    metadata: dict[str, str] = {}
    for line in lines[1:closing]:
        if not line.strip():
            continue
        match = re.fullmatch(r"([a-z][a-z0-9_-]*): +(.+)", line)
        if not match or "\t" in line:
            raise UpdateError(f"unsupported frontmatter syntax in {path}: {line!r}")
        key, raw_value = match.groups()
        if key in metadata:
            raise UpdateError(f"duplicate frontmatter key in {path}: {key}")
        metadata[key] = _decode_scalar(raw_value)
    return metadata, "\n".join(lines[closing + 1 :])


def _parse_agent_metadata(path: Path) -> dict[str, str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise UpdateError(f"could not read {path}: {exc}") from exc
    meaningful = [line for line in lines if line.strip() and not line.lstrip().startswith("#")]
    if not meaningful or meaningful[0] != "interface:":
        raise UpdateError(f"{path} must contain a top-level interface mapping")
    values: dict[str, str] = {}
    for line in meaningful[1:]:
        if "\t" in line:
            raise UpdateError(f"tabs are not allowed in {path}")
        match = re.fullmatch(r"  ([a-z][a-z0-9_]*): +(.+)", line)
        if not match:
            raise UpdateError(f"unsupported metadata syntax in {path}: {line!r}")
        key, raw_value = match.groups()
        if key in values:
            raise UpdateError(f"duplicate metadata key in {path}: {key}")
        values[key] = _decode_scalar(raw_value)
    return values


def is_link(path: Path) -> bool:
    """Include Windows junctions, also on Python versions without Path.is_junction."""
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def validate_bundle(skill: Path, *, identity_only: bool = False) -> None:
    if (not identity_only and skill.name != SKILL_NAME) or not skill.is_dir() or is_link(skill):
        raise UpdateError(f"invalid {SKILL_NAME} skill directory: {skill}")

    # Inspect both levels explicitly. Recursive glob can silently skip unreadable entries.
    entries = {entry.name for entry in skill.iterdir()}
    if ".git" in entries or "skills" in entries:
        raise UpdateError(f"refusing to manage a source checkout as an installation: {skill}")
    skill_md = skill / "SKILL.md"
    if not skill_md.is_file() or is_link(skill_md):
        raise UpdateError(f"expected a regular metadata file: {skill_md}")
    metadata, body = _parse_frontmatter(skill_md)
    if set(metadata) != {"name", "description"}:
        raise UpdateError(f"{skill_md} frontmatter must contain only name and description")
    if metadata.get("name") != SKILL_NAME:
        raise UpdateError(f"{skill_md} frontmatter name must be {SKILL_NAME}")
    description = metadata.get("description", "")
    if not 1 <= len(description) <= 1024 or "$goal-workflow" not in description:
        raise UpdateError(f"{skill_md} has an invalid description")
    if identity_only:
        if any(is_link(entry) for entry in skill.rglob("*")):
            raise UpdateError(f"links are not allowed in the skill bundle: {skill}")
        return

    if not body.strip():
        raise UpdateError(f"{skill_md} must contain skill instructions after the frontmatter")
    agents = skill / "agents"
    agent_file = agents / "openai.yaml"
    if (
        entries != {"SKILL.md", "agents"}
        or is_link(agents) or not agents.is_dir()
        or {p.name for p in agents.iterdir()} != {"openai.yaml"}
        or is_link(agent_file) or not agent_file.is_file()
    ):
        raise UpdateError(f"expected only {EXPECTED_BUNDLE_FILES} in {skill}")
    agent_metadata = _parse_agent_metadata(agent_file)
    if set(agent_metadata) != {"display_name", "short_description", "default_prompt"}:
        raise UpdateError(f"{skill}/agents/openai.yaml has invalid interface keys")
    if not 1 <= len(agent_metadata["display_name"]) <= 64:
        raise UpdateError("agent display_name has an invalid length")
    if not 25 <= len(agent_metadata["short_description"]) <= 64:
        raise UpdateError("agent short_description has an invalid length")
    default_prompt = agent_metadata["default_prompt"]
    if not 20 <= len(default_prompt) <= 1024 or "$goal-workflow" not in default_prompt:
        raise UpdateError("agent default_prompt is invalid")


def parse_source_url(raw_url: str, ref_override: str | None) -> tuple[str, str, str]:
    parsed = urlparse(raw_url)
    if parsed.scheme != "https" or parsed.netloc != "github.com":
        raise UpdateError("source URL must be an HTTPS GitHub repository URL")

    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 2:
        raise UpdateError("source URL must include an owner and repository")
    owner, repo = parts[:2]
    if repo.endswith(".git"):
        repo = repo[:-4]

    if len(parts) == 2:
        url_ref = DEFAULT_REF
    elif len(parts) == 4 and parts[2] == "tree":
        url_ref = parts[3]
    else:
        raise UpdateError(
            "source URL must be the repository root or /tree/<ref>; "
            "do not include a nested skill path"
        )

    ref = ref_override or url_ref
    if not ref or ref in {".", ".."}:
        raise UpdateError("source ref must not be empty")
    if len(ref) == 40 and FULL_SHA_RE.fullmatch(ref) is None:
        raise UpdateError("a 40-character source ref must be a hexadecimal commit SHA")
    return owner, repo, ref


def _download_once(request: Request, archive_path: Path) -> None:
    with urlopen(request, timeout=30) as response:
        content_length = response.headers.get("Content-Length")
        if content_length:
            try:
                if int(content_length) > MAX_ARCHIVE_BYTES:
                    raise UpdateError("downloaded repository archive exceeds the size limit")
            except ValueError:
                pass
        total = 0
        with archive_path.open("wb") as output:
            while True:
                chunk = response.read(DOWNLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_ARCHIVE_BYTES:
                    raise UpdateError("downloaded repository archive exceeds the size limit")
                output.write(chunk)


def download_repository(owner: str, repo: str, ref: str, target: Path) -> Path:
    archive_url = f"https://codeload.github.com/{owner}/{repo}/zip/{quote(ref, safe='')}"
    archive_path = target / "repository.zip"
    request = Request(archive_url, headers={"User-Agent": "goal-workflow-updater"})
    last_error: Exception | None = None
    for attempt in range(DOWNLOAD_RETRIES):
        try:
            if archive_path.exists():
                archive_path.unlink()
            _download_once(request, archive_path)
            break
        except UpdateError:
            raise
        except HTTPError as exc:
            last_error = exc
            if exc.code not in RETRYABLE_HTTP_CODES:
                raise UpdateError(f"could not download {archive_url}: HTTP {exc.code}") from exc
        except (OSError, URLError, TimeoutError) as exc:
            last_error = exc
        if attempt + 1 < DOWNLOAD_RETRIES:
            time.sleep(0.5 * (2**attempt))
    else:
        raise UpdateError(
            f"could not download {archive_url} after {DOWNLOAD_RETRIES} attempts: {last_error}"
        )

    root = target / "repository"
    root.mkdir()
    try:
        with zipfile.ZipFile(archive_path) as archive:
            root_real = root.resolve()
            members = archive.infolist()
            if len(members) > MAX_ARCHIVE_MEMBERS:
                raise UpdateError("downloaded archive contains too many entries")
            if sum(member.file_size for member in members) > MAX_EXTRACTED_BYTES:
                raise UpdateError("expanded repository archive exceeds the size limit")
            for member in members:
                member_path = (root / member.filename).resolve()
                if member_path != root_real and root_real not in member_path.parents:
                    raise UpdateError("downloaded archive contains an unsafe path")
            top_levels = {member.filename.split("/", 1)[0] for member in members}
            top_levels.discard("")
            if len(top_levels) != 1:
                raise UpdateError("downloaded repository archive has an unexpected layout")

            # Check metadata before creating any members, then enforce the same
            # budget on actual output instead of trusting archive declarations.
            extracted_bytes = 0
            for member in members:
                member_path = root / member.filename
                if member.is_dir():
                    member_path.mkdir(parents=True, exist_ok=True)
                    continue
                member_path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, member_path.open("wb") as output:
                    while True:
                        chunk = source.read(DOWNLOAD_CHUNK_BYTES)
                        if not chunk:
                            break
                        extracted_bytes += len(chunk)
                        if extracted_bytes > MAX_EXTRACTED_BYTES:
                            raise UpdateError("expanded repository archive exceeds the size limit")
                        output.write(chunk)
    except (zipfile.BadZipFile, OSError) as exc:
        raise UpdateError(f"downloaded repository archive is invalid: {exc}") from exc

    return root / next(iter(top_levels))


def resolve_destination(raw_dest: str | None) -> Path:
    if raw_dest is not None:
        if not raw_dest.strip():
            raise UpdateError("--dest requires a non-empty path")
        candidate = Path(raw_dest).expanduser()
    else:
        codex_home = os.environ.get("CODEX_HOME")
        base = Path(codex_home).expanduser() if codex_home else Path.home() / ".codex"
        candidate = base / "skills" / SKILL_NAME

    if candidate.name != SKILL_NAME:
        raise UpdateError(f"destination must be named {SKILL_NAME}: {candidate}")
    if path_exists(candidate) and is_link(candidate):
        raise UpdateError(f"refusing to update a symbolic-link destination: {candidate}")
    try:
        parent = candidate.parent.resolve()
    except OSError as exc:
        raise UpdateError(f"could not resolve destination parent: {exc}") from exc
    if parent.name != "skills" or parent == parent.parent:
        raise UpdateError(f"destination must be directly inside a skills directory: {candidate}")
    if parent != Path(os.path.abspath(candidate.parent)):
        raise UpdateError(f"refusing a destination through a directory alias: {candidate}")
    return parent / SKILL_NAME


def candidate_duplicate_paths(destination: Path) -> list[Path]:
    candidates = [destination, Path.home() / ".agents" / "skills" / SKILL_NAME]
    current = Path.cwd().resolve()
    for directory in (current, *current.parents):
        candidates.append(directory / ".agents" / "skills" / SKILL_NAME)

    unique: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        normalized = candidate.absolute()
        if normalized not in seen:
            seen.add(normalized)
            unique.append(normalized)
    return unique


def path_exists(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def is_goal_skill(path: Path) -> bool:
    try:
        if path.is_symlink():
            path = path.resolve(strict=True)
        validate_bundle(path, identity_only=True)
        return True
    except (OSError, UpdateError):
        return False


# Record the actual entries before publication. An installation recreated under
# the same name during this update is no longer the candidate we inspected.
Fingerprint = tuple[tuple[int, int, int, int, int], ...]


def duplicate_fingerprint(path: Path, destination: Path, source: Path) -> Fingerprint:
    if path.parent.resolve(strict=True) != path.parent.absolute():
        raise UpdateError("parent directory is an alias")
    if path.name != SKILL_NAME or path.parent.name != "skills":
        raise UpdateError("unexpected installation path")
    if source.is_relative_to(path) or destination.is_relative_to(path):
        raise UpdateError("contains source or destination")

    if path.is_symlink():
        # Only unlink a separate, direct alias of our own destination.
        if path.resolve(strict=True) != destination:
            raise UpdateError("link to a different target")
        validate_bundle(destination)
        entries = [path]
    else:
        if is_link(path) or os.path.ismount(path):
            raise UpdateError("linked or mounted directory")
        real = path.resolve(strict=True)
        if real.is_relative_to(source / "skills") or real.samefile(source / "skills" / SKILL_NAME):
            raise UpdateError("source directory")
        if destination.exists() and real.samefile(destination):
            raise UpdateError("destination alias")
        validate_bundle(path)
        entries = [path, path / "agents", *(path / name for name in EXPECTED_BUNDLE_FILES)]

    return tuple(
        (entry.st_dev, entry.st_ino, entry.st_ctime_ns, entry.st_mtime_ns, entry.st_size)
        for entry in (item.lstat() for item in entries)
    )


def duplicate_installations(destination: Path, source: Path) -> dict[Path, Fingerprint]:
    candidates = {}
    for path in candidate_duplicate_paths(destination):
        if path == destination or not path_exists(path):
            continue
        try:
            candidates[path] = duplicate_fingerprint(path, destination, source)
        except (OSError, RuntimeError, UpdateError) as exc:
            print(f"Keeping possible duplicate {path}: {exc}", file=sys.stderr)
    return candidates


def prune_duplicates(
    candidates: dict[Path, Fingerprint], destination: Path, source: Path
) -> int:
    removed = 0
    for path, original in candidates.items():
        removing = False
        try:
            if not path_exists(path):
                continue
            if path.parent.resolve(strict=True) != path.parent.absolute():
                raise UpdateError("parent directory changed")
            # We hold the destination lock. Never wait for a second lock:
            # two concurrent updaters may each be the other's candidate.
            with UpdateLock(path.parent, wait=False):
                if duplicate_fingerprint(path, destination, source) != original:
                    raise UpdateError("installation changed during update")
                removing = True
                remove_path(path)
                removed += 1
        except (OSError, RuntimeError, UpdateError) as exc:
            if removing:
                raise UpdateError(f"could not clean up duplicate installation {path}: {exc}") from exc
            print(f"Keeping possible duplicate {path}: {exc}", file=sys.stderr)
    return removed


def windows_pid_alive(pid: int) -> bool:
    # os.kill(pid, 0) terminates processes on Windows. A zero-time handle wait
    # only observes whether the process has exited, including exit code 259.
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    synchronize = 0x00100000
    error_invalid_parameter = 87
    wait_object_0 = 0
    handle = kernel32.OpenProcess(synchronize, False, pid)
    if not handle:
        # Access denied or an indeterminate error is not evidence of death.
        return ctypes.get_last_error() != error_invalid_parameter
    try:
        return kernel32.WaitForSingleObject(handle, 0) != wait_object_0
    finally:
        kernel32.CloseHandle(handle)


class UpdateLock:
    def __init__(self, parent: Path, *, wait: bool = True) -> None:
        self.wait = wait
        self.parent = parent
        self.path = parent / LOCK_NAME
        self.owner_path = self.path / "owner.json"
        # Never unlink this file: waiters must keep locking the same inode.
        self.guard_path = parent / ".goal-workflow.update.guard"
        self.guard_fd: int | None = None
        self.token = f"{os.getpid()}-{time.time_ns()}"
        self.acquired = False

    def _acquire_guard(self, deadline: float) -> None:
        try:
            if self.guard_path.is_symlink():
                raise UpdateError(f"update guard path is a symbolic link: {self.guard_path}")
            flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
            self.guard_fd = os.open(self.guard_path, flags, 0o600)
            if not stat.S_ISREG(os.fstat(self.guard_fd).st_mode):
                raise UpdateError(f"update guard is not a regular file: {self.guard_path}")
            while True:
                try:
                    if sys.platform == "win32":
                        import msvcrt

                        os.lseek(self.guard_fd, 0, os.SEEK_SET)
                        msvcrt.locking(self.guard_fd, msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(self.guard_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    if os.fstat(self.guard_fd).st_size == 0:
                        os.write(self.guard_fd, b"\0")
                    return
                except OSError as exc:
                    if exc.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                        raise
                    if time.monotonic() >= deadline:
                        raise UpdateError(
                            f"another goal-workflow update is in progress: {self.path}"
                        ) from exc
                    time.sleep(0.25)
        except OSError as exc:
            raise UpdateError(f"could not acquire update guard: {exc}") from exc

    def _release_guard(self) -> None:
        if self.guard_fd is not None:
            descriptor, self.guard_fd = self.guard_fd, None
            # Closing releases both POSIX flock and Windows byte-range locks,
            # including when a process exits without running this cleanup.
            os.close(descriptor)

    def _pid_alive(self, pid: int) -> bool:
        if pid <= 0:
            return False
        if sys.platform == "win32":
            return windows_pid_alive(pid)
        try:
            os.kill(pid, 0)
        except PermissionError:
            return True
        except ProcessLookupError:
            return False
        except (OSError, OverflowError):
            return True
        return True

    def _is_stale(self) -> bool:
        try:
            if self.path.is_symlink():
                return False
            age = time.time() - self.path.stat().st_mtime
            if not self.path.is_dir():
                return age >= LOCK_INIT_GRACE_SECONDS
            try:
                owner = json.loads(self.owner_path.read_text(encoding="utf-8"))
            except (FileNotFoundError, UnicodeDecodeError, ValueError):
                return age >= LOCK_INIT_GRACE_SECONDS
            if (
                not isinstance(owner, dict)
                or type(owner.get("pid")) is not int
                or not 0 < owner["pid"] <= 0xFFFFFFFF
                or not isinstance(owner.get("token"), str)
                or not owner["token"]
            ):
                return age >= LOCK_INIT_GRACE_SECONDS
            # A complete owner record can be checked immediately. Only a lock
            # whose initialization is incomplete needs an age-based grace.
            return not self._pid_alive(owner["pid"])
        except OSError:
            # Missing or unreadable state is not proof that the owner died.
            return False

    def __enter__(self) -> "UpdateLock":
        try:
            if self.wait:
                self.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise UpdateError(f"could not create lock parent: {exc}") from exc
        deadline = time.monotonic() + (LOCK_TIMEOUT_SECONDS if self.wait else 0)
        try:
            self._acquire_guard(deadline)
            return self._acquire_owner(deadline)
        except BaseException:
            self._release_guard()
            raise

    def _acquire_owner(self, deadline: float) -> "UpdateLock":
        # Serialize stale-owner eviction as well as the protected transaction.
        # The directory record is retained to respect locks from older clients.
        while True:
            try:
                self.path.mkdir()
                try:
                    self.owner_path.write_text(
                        json.dumps({"pid": os.getpid(), "token": self.token}),
                        encoding="utf-8",
                    )
                except OSError as exc:
                    try:
                        shutil.rmtree(self.path)
                    except OSError:
                        pass
                    raise UpdateError(f"could not initialize update lock: {exc}") from exc
                self.acquired = True
                return self
            except FileExistsError:
                if self.path.is_symlink():
                    raise UpdateError(f"update lock path is a symbolic link: {self.path}")
                if self.wait and self._is_stale():
                    try:
                        if self.path.is_dir():
                            shutil.rmtree(self.path)
                        else:
                            self.path.unlink()
                    except OSError as exc:
                        raise UpdateError(f"could not remove stale update lock: {exc}") from exc
                    continue
                if time.monotonic() >= deadline:
                    raise UpdateError(
                        f"another goal-workflow update is in progress: {self.path}"
                    )
                time.sleep(0.25)
            except OSError as exc:
                raise UpdateError(f"could not acquire update lock: {exc}") from exc

    def __exit__(self, _exc_type: object, _exc: object, _traceback: object) -> None:
        try:
            if self.acquired:
                try:
                    owner = json.loads(self.owner_path.read_text(encoding="utf-8"))
                    if isinstance(owner, dict) and owner.get("token") == self.token:
                        shutil.rmtree(self.path)
                except (OSError, ValueError, TypeError):
                    pass
        finally:
            self.acquired = False
            self._release_guard()


def create_stage(parent: Path) -> Path:
    stage = Path(tempfile.mkdtemp(prefix=".goal-workflow.install.", dir=parent))
    try:
        (stage / STAGE_MARKER).write_text(stage.name, encoding="utf-8")
    except OSError:
        shutil.rmtree(stage)
        raise
    return stage


def verify_stage(stage: Path) -> None:
    marker = stage / STAGE_MARKER
    if (
        is_link(stage) or not stage.is_dir()
        or not marker.is_file() or is_link(marker)
        or marker.stat().st_size != len(stage.name.encode("utf-8"))
        or marker.read_bytes() != stage.name.encode("utf-8")
        or any(child.name not in {SKILL_NAME, STAGE_MARKER} for child in stage.iterdir())
    ):
        raise UpdateError(f"unrecognized staging residue requires review: {stage}")
    # A crash may have left only a subset of the two expected files.
    skill = stage / SKILL_NAME
    for directory in (skill, skill / "agents"):
        if not path_exists(directory):
            continue
        if is_link(directory) or not directory.is_dir():
            raise UpdateError(f"unexpected staging entry: {directory}")
        for entry in directory.iterdir():
            if entry == skill / "agents":
                continue
            if (entry.relative_to(skill).as_posix() not in EXPECTED_BUNDLE_FILES
                    or is_link(entry) or not entry.is_file()):
                raise UpdateError(f"unexpected staging entry: {entry}")


def recover_interrupted_update(destination: Path) -> list[str]:
    parent = destination.parent
    if not parent.exists():
        return []
    install_paths = sorted(parent.glob(".goal-workflow.install.*"))
    replace_paths = sorted(parent.glob(".goal-workflow.replace.*"))
    messages: list[str] = []
    for stage in install_paths:
        verify_stage(stage)

    if not path_exists(destination):
        valid_replacements = [
            path
            for path in replace_paths
            if path.is_dir() and not path.is_symlink() and is_goal_skill(path)
        ]
        if len(valid_replacements) > 1:
            raise UpdateError(
                "multiple recoverable interrupted installations found; inspect "
                + ", ".join(str(path) for path in valid_replacements)
            )
        if valid_replacements:
            try:
                os.rename(valid_replacements[0], destination)
            except OSError as exc:
                raise UpdateError(
                    f"could not recover interrupted installation {valid_replacements[0]}: {exc}"
                ) from exc
            replace_paths.remove(valid_replacements[0])
            messages.append(f"Recovered interrupted installation at {destination}")

    for path in replace_paths:
        if not path_exists(path):
            continue
        if not is_goal_skill(path):
            raise UpdateError(f"unrecognized replacement residue requires review: {path}")
        try:
            remove_path(path)
        except OSError as exc:
            raise UpdateError(f"could not remove replacement residue {path}: {exc}") from exc
        messages.append(f"Removed interrupted replacement residue: {path}")
    for path in install_paths:
        if path_exists(path):
            try:
                remove_path(path)
            except OSError as exc:
                raise UpdateError(f"could not remove staging residue {path}: {exc}") from exc
            messages.append(f"Removed interrupted staging residue: {path}")
    return messages


def install_bundle(source: Path, destination: Path) -> None:
    source_skill = source / "skills" / SKILL_NAME
    validate_bundle(source_skill)
    destination_parent = destination.parent
    try:
        destination_parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise UpdateError(f"could not create destination directory: {exc}") from exc
    if path_exists(destination) and is_link(destination):
        raise UpdateError(f"refusing to update a symbolic-link destination: {destination}")
    if path_exists(destination):
        if not destination.is_dir():
            raise UpdateError(f"destination exists but is not a directory: {destination}")
        validate_bundle(destination, identity_only=True)

    try:
        stage_root = create_stage(destination_parent)
    except OSError as exc:
        raise UpdateError(f"could not create staging directory: {exc}") from exc
    staged_skill = stage_root / SKILL_NAME
    old_path = destination_parent / f".goal-workflow.replace.{os.getpid()}"
    suffix = 0
    while path_exists(old_path):
        suffix += 1
        old_path = destination_parent / f".goal-workflow.replace.{os.getpid()}.{suffix}"

    old_moved = False
    try:
        shutil.copytree(source_skill, staged_skill)
        validate_bundle(staged_skill)
        if path_exists(destination):
            os.rename(destination, old_path)
            old_moved = True
        os.rename(staged_skill, destination)
    except (OSError, UpdateError) as exc:
        if old_moved:
            try:
                if path_exists(destination):
                    remove_path(destination)
                os.rename(old_path, destination)
                old_moved = False
            except OSError as rollback_exc:
                raise UpdateError(
                    f"skill replacement failed and rollback failed; previous installation "
                    f"is at {old_path}: {rollback_exc}"
                ) from rollback_exc
        if isinstance(exc, UpdateError):
            raise
        raise UpdateError(f"skill replacement failed: {exc}") from exc
    else:
        # Replacement is committed. Cleanup can partially delete the old
        # installation, so it must never trigger rollback to that directory.
        if old_moved:
            try:
                remove_path(old_path)
            except OSError as exc:
                raise UpdateError(
                    f"new installation retained at {destination}, but could not remove "
                    f"old installation residue at {old_path}: {exc}"
                ) from exc
    finally:
        error_pending = sys.exc_info()[0] is not None
        if path_exists(stage_root):
            try:
                remove_path(stage_root)
            except OSError as cleanup_exc:
                if not error_pending:
                    raise UpdateError(
                        f"could not remove staging directory {stage_root}: {cleanup_exc}"
                    ) from cleanup_exc


def resolve_source(
    source_dir: str | None, url: str, ref: str | None, temp_dir: Path
) -> tuple[Path, str | None]:
    if source_dir is not None:
        if not source_dir.strip():
            raise UpdateError("--source-dir requires a non-empty path")
        try:
            source = Path(source_dir).expanduser().resolve()
        except OSError as exc:
            raise UpdateError(f"could not resolve source directory: {exc}") from exc
        if not source.is_dir():
            raise UpdateError(f"source directory does not exist: {source}")
        return source, None

    owner, repo, source_ref = parse_source_url(url, ref)
    return download_repository(owner, repo, source_ref, temp_dir), source_ref


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Install or update goal-workflow from its GitHub repository root."
    )
    parser.add_argument("--url", default=DEFAULT_URL, help="repository root URL")
    parser.add_argument("--ref", help="branch, tag, or commit; defaults to master")
    parser.add_argument(
        "--require-immutable-ref",
        action="store_true",
        help="require --ref or the URL ref to be a full 40-character commit SHA",
    )
    parser.add_argument(
        "--source-dir",
        help="use an existing repository checkout instead of downloading the URL",
    )
    parser.add_argument("--dest", help="single user skill destination")
    parser.add_argument(
        "--no-replace",
        action="store_true",
        help="install only if no existing installation is present",
    )
    duplicate_group = parser.add_mutually_exclusive_group()
    duplicate_group.add_argument(
        "--prune-duplicates",
        action="store_true",
        help="explicitly request the default duplicate cleanup behavior",
    )
    duplicate_group.add_argument(
        "--keep-duplicates",
        action="store_true",
        help="keep validated duplicate installations and report them",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        destination = resolve_destination(args.dest)
        if args.require_immutable_ref:
            if args.source_dir is not None:
                raise UpdateError("--require-immutable-ref requires a GitHub URL, not --source-dir")
            if not FULL_SHA_RE.fullmatch(parse_source_url(args.url, args.ref)[2]):
                raise UpdateError("--require-immutable-ref requires a full commit SHA")
        with tempfile.TemporaryDirectory(prefix="goal-workflow-update-") as temp_dir:
            source, source_ref = resolve_source(args.source_dir, args.url, args.ref, Path(temp_dir))
            source = source.resolve()
            canonical = (source / "skills" / SKILL_NAME).resolve()
            if canonical.is_relative_to(destination) or destination.is_relative_to(canonical):
                raise UpdateError(f"source and destination overlap: {destination}")
            with UpdateLock(destination.parent):
                recovery_messages = recover_interrupted_update(destination)
                if args.no_replace and path_exists(destination):
                    raise UpdateError(
                        f"destination already exists; rerun the local installer with --replace: {destination}"
                    )
                duplicates = duplicate_installations(destination, source)
                if duplicates and args.keep_duplicates:
                    print(
                        "Keeping validated duplicate installations:\n"
                        + "\n".join(f"- {path}" for path in duplicates),
                        file=sys.stderr,
                    )
                install_bundle(source, destination)
                if duplicates and not args.keep_duplicates:
                    removed = prune_duplicates(duplicates, destination, source)
                    print(f"Removed {removed} duplicate installation(s).")
                for message in recovery_messages:
                    print(message)
                ref_message = f" at ref {source_ref}" if source_ref else ""
                print(f"Updated {SKILL_NAME} at {destination}{ref_message}")
        return 0
    except (OSError, RuntimeError, UpdateError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
