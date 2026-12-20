# -*- coding: utf-8 -*-

"""Archive the iterations of finished jobs' loops, one zip per loop folder.

A loop leaves one folder per iteration, and a long loop leaves hundreds of thousands
of small files. Once a job has finished, the iterations of each loop that succeeded
are packed into ``<loop folder>/seamm_iterations.zip`` and their folders deleted.
The members are paths relative to the loop folder, and every SEAMM reader
(``seamm_util.job_files``) shows them as if they were still in that folder.

The rules (see the design in job-archive-plan.md):

* A loop's iterations are found from what the Loop step writes, never from their
  names: an iteration folder holds ``iteration.out``, and a failed one also
  ``stderr.out``.
* The zip is made at the outermost loop: a successful iteration goes into it
  whole, with the iterations of any loop inside it.
* A failed iteration stays a folder, and the loops inside it are archived the
  same way.
* A zip never holds another: an inner ``seamm_iterations.zip`` found in an
  iteration being packed has its members copied in, under its folder.
* Each path is in one place: a real folder, or the zip of the nearest real folder
  above it. Nothing is deleted until the new zip has been checked against the
  files it replaces.
"""

import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import time
import zipfile

from seamm_util.job_files import ARCHIVE_NAME

from . import my

PARTIAL = ARCHIVE_NAME + ".partial"
ITERATION_MARKER = "iteration.out"
FAILED_MARKER = "stderr.out"
#: The states of jobs that are archived; jobs that may be resumed (error, killed)
#: wait until a resume can unpack them.
ARCHIVE_STATES = ("finished",)
#: A rough compression ratio for the estimate in a dry run (Hydrocarbons: 3.0)
ESTIMATED_RATIO = 3.0


class ArchiveError(Exception):
    """A loop folder could not be archived; nothing in it was changed."""


# ----------------------------------------------------------------------------
# Command-line interface
# ----------------------------------------------------------------------------


def setup(parser):
    """Define the archive-jobs and unarchive-job commands."""
    tmp = parser.add_parser(
        "archive-jobs",
        help=(
            "Pack the successful iterations of finished jobs' loops into one zip "
            "per loop folder, and delete their folders once the zip is checked."
        ),
    )
    tmp.set_defaults(func=archive_jobs_cli)
    tmp.add_argument(
        "--project",
        action="append",
        default=[],
        help="Only the jobs in this project (may be given more than once).",
    )
    tmp.add_argument(
        "--jobs",
        default=None,
        help="Only these job ids, e.g. 335-1220,1300.",
    )
    tmp.add_argument(
        "--exclude",
        default=None,
        help="Leave out these job ids, e.g. 6208-6230,6214.",
    )
    tmp.add_argument(
        "--dry-run",
        action="store_true",
        help="Report what would be archived, and change nothing.",
    )

    tmp = parser.add_parser(
        "unarchive-job",
        help="Restore the folders of a job's archived loop iterations.",
    )
    tmp.set_defaults(func=unarchive_job_cli)
    tmp.add_argument("job_ids", nargs="+", help="The ids of the jobs, e.g. 1164.")


def parse_ids(text):
    """The set of job ids in text such as '335-1220,1300'."""
    result = set()
    if not text:
        return result
    for part in re.split(r"[,\s]+", text.strip()):
        if not part:
            continue
        if "-" in part:
            first, last = part.split("-", 1)
            result.update(range(int(first), int(last) + 1))
        else:
            result.add(int(part))
    return result


def _jobs_root():
    return my.root / "Jobs"


def archive_jobs_cli():
    options = my.options
    jobs = parse_ids(options.jobs) or None
    exclude = parse_ids(options.exclude)
    with _lock(_jobs_root()):
        return archive_jobs(
            _jobs_root(),
            projects=options.project or None,
            jobs=jobs,
            exclude=exclude,
            dry_run=options.dry_run,
            report=print,
        )


def unarchive_job_cli():
    root = _jobs_root()
    status = 0
    with _lock(root):
        for text in my.options.job_ids:
            job_id = int(text)
            directories = find_job_directories(root, jobs={job_id})
            if not directories:
                print(f"Job {job_id}: there is no job directory for it in {root}")
                status = 1
                continue
            for directory in directories.values():
                n = unarchive_job(directory, report=print)
                print(f"Job {job_id}: restored {n} files in {directory}")
    return status


class _lock:
    """Only one archive-jobs or unarchive-job at a time in an installation."""

    def __init__(self, jobs_root):
        self.path = Path(jobs_root) / ".archive-jobs.lock"

    def __enter__(self):
        if not self.path.parent.is_dir():
            raise SystemExit(f"There are no jobs in {self.path.parent}.")
        self.fd = open(self.path, "w")
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.fd.close()
            raise SystemExit(
                f"Another archive-jobs or unarchive-job is running ({self.path})."
            )
        return self

    def __exit__(self, *args):
        fcntl.flock(self.fd, fcntl.LOCK_UN)
        self.fd.close()


# ----------------------------------------------------------------------------
# Choosing the jobs
# ----------------------------------------------------------------------------


def find_job_directories(jobs_root, projects=None, jobs=None):
    """``{job id: directory}`` of the job directories under ``<Jobs>/projects``."""
    result = {}
    base = Path(jobs_root) / "projects"
    if not base.is_dir():
        return result
    for project in sorted(base.iterdir()):
        if projects is not None and project.name not in projects:
            continue
        if not project.is_dir():
            continue
        for entry in os.scandir(project):
            match = re.fullmatch(r"Job_(\d+)", entry.name)
            if match is None or not entry.is_dir(follow_symlinks=False):
                continue
            job_id = int(match.group(1))
            if jobs is not None and job_id not in jobs:
                continue
            result[job_id] = Path(entry.path)
    return dict(sorted(result.items()))


def read_job_data(directory):
    """A job's job_data.json, or None."""
    path = Path(directory) / "job_data.json"
    try:
        text = path.read_text()
    except OSError:
        return None
    if text.startswith("!"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
    try:
        return json.loads(text)
    except ValueError:
        return None


def datastore_states(jobs_root):
    """``{job id: status}`` from the datastore, read only; {} if there is none."""
    path = Path(jobs_root) / "seamm.db"
    if not path.exists():
        return {}
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
        try:
            return dict(db.execute("SELECT id, status FROM jobs"))
        finally:
            db.close()
    except sqlite3.Error as e:
        raise SystemExit(f"Could not read the datastore {path}: {e}")


def why_not_archived(job_id, directory, states):
    """Why a job is left alone, or None if it can be archived."""
    data = read_job_data(directory)
    if data is None:
        return "no readable job_data.json"
    state = data.get("state")
    if state not in ARCHIVE_STATES:
        return f"its state is '{state}'"
    if states and states.get(job_id) not in ARCHIVE_STATES:
        return f"the datastore says '{states.get(job_id)}'"
    return None


def archive_jobs(
    jobs_root, projects=None, jobs=None, exclude=(), dry_run=False, report=print
):
    """Archive the loops of the finished jobs chosen. Returns 0, or 1 on errors."""
    jobs_root = Path(jobs_root)
    directories = find_job_directories(jobs_root, projects=projects, jobs=jobs)
    states = datastore_states(jobs_root)
    status = 0
    totals = Totals()
    for job_id, directory in directories.items():
        if job_id in exclude:
            continue
        reason = why_not_archived(job_id, directory, states)
        if reason is not None:
            if jobs is not None:
                report(f"Job {job_id}: skipped, {reason}")
            continue
        t0 = time.monotonic()
        try:
            result = archive_job(directory, dry_run=dry_run, report=report)
        except Exception as e:
            report(f"Job {job_id}: ERROR {e}")
            status = 1
            continue
        if result.n_loops == 0:
            continue
        totals.add(result)
        report(
            f"Job {job_id}: {result.describe(dry_run)} ({time.monotonic() - t0:.0f} s)"
        )
    if totals.n_loops > 0:
        report(f"All: {totals.describe(dry_run)}")
    else:
        report("No finished job had loop iterations to archive.")
    return status


class Totals:
    """What was, or would be, archived."""

    def __init__(self):
        self.n_loops = 0
        self.n_iterations = 0
        self.n_files = 0
        self.n_entries = 0
        self.n_bytes = 0
        self.zip_bytes = 0
        self.n_failed = 0

    def add(self, other):
        for key, value in vars(other).items():
            setattr(self, key, getattr(self, key) + value)

    def describe(self, dry_run):
        if dry_run:
            return (
                f"{self.n_loops} loops, {self.n_iterations} iterations to archive "
                f"({self.n_failed} failed stay), {self.n_entries} entries, "
                f"{_size(self.n_bytes)} -> ~{_size(self.n_bytes / ESTIMATED_RATIO)}"
            )
        return (
            f"{self.n_loops} loops, {self.n_iterations} iterations archived "
            f"({self.n_failed} failed kept), {self.n_entries} entries removed, "
            f"{_size(self.n_bytes)} in {_size(self.zip_bytes)} of zips"
        )


def _size(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.2f} {unit}"
        n /= 1000


# ----------------------------------------------------------------------------
# One job
# ----------------------------------------------------------------------------


def is_iteration(path):
    """Whether a folder is a loop iteration: the Loop step writes iteration.out."""
    return (Path(path) / ITERATION_MARKER).is_file()


def is_failed(path):
    """Whether a loop iteration failed: the Loop step writes its error to stderr.out"""
    return (Path(path) / FAILED_MARKER).exists()


def find_loop_folders(directory):
    """The outermost loop folders under a job directory, as ``(folder, iterations,
    failed)``, and those inside failed iterations, outermost first.

    A loop folder is one with iteration folders in it. Successful iterations are
    not looked into: they go into the zip whole.
    """
    result = []

    def visit(folder):
        subfolders = []
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    subfolders.append(Path(entry.path))
        iterations = sorted(p for p in subfolders if is_iteration(p))
        failed = [p for p in iterations if is_failed(p)]
        succeeded = [p for p in iterations if p not in failed]
        if iterations or (Path(folder) / ARCHIVE_NAME).exists():
            result.append((Path(folder), succeeded, failed))
        for sub in sorted(subfolders):
            if sub in succeeded:
                continue
            visit(sub)

    visit(directory)
    return result


def _members_of(folder, base):
    """``[(path, arcname, is_dir)]`` of a folder's contents, relative to ``base``,
    with the inner zips as ``(zip path, folder arcname, None)``.

    Raises ArchiveError for anything but files and folders (links, sockets, ...).
    """
    result = []
    stack = [Path(folder)]
    while stack:
        current = stack.pop()
        arcdir = current.relative_to(base).as_posix()
        with os.scandir(current) as it:
            entries = sorted(it, key=lambda e: e.name)
        if not entries:
            result.append((current, arcdir, True))  # an empty folder
        for entry in entries:
            path = Path(entry.path)
            mode = entry.stat(follow_symlinks=False).st_mode
            if stat.S_ISLNK(mode):
                raise ArchiveError(f"{path} is a link; links are not archived")
            if stat.S_ISDIR(mode):
                stack.append(path)
            elif stat.S_ISREG(mode):
                if entry.name == ARCHIVE_NAME:
                    result.append((path, arcdir, None))
                elif entry.name == PARTIAL:
                    continue  # left by an interrupted run inside; never trusted
                else:
                    result.append((path, f"{arcdir}/{entry.name}", False))
            else:
                raise ArchiveError(f"{path} is not a file or folder")
    return result


class LoopResult(Totals):
    pass


def archive_job(directory, dry_run=False, report=print):
    """Archive every loop of one job. Returns the totals."""
    totals = LoopResult()
    for folder, succeeded, failed in find_loop_folders(directory):
        totals.n_failed += len(failed)
        if not succeeded:
            continue
        totals.n_loops += 1
        result = archive_loop(folder, succeeded, dry_run=dry_run)
        totals.add(result)
    return totals


def archive_loop(folder, iterations, dry_run=False):
    """Pack the given iteration folders of one loop folder into its zip, check
    the zip, then delete the folders.

    An existing zip (from an interrupted run, or one made at the end of the loop)
    is copied and added to. An iteration that is both a folder and in the zip is
    checked against the zip and, if it matches, only deleted.
    """
    folder = Path(folder)
    zip_path = folder / ARCHIVE_NAME
    partial = folder / PARTIAL
    result = LoopResult()

    existing = {}
    if zip_path.exists():
        with zipfile.ZipFile(zip_path) as zf:
            for info in zf.infolist():
                existing[info.filename] = info

    in_existing = {name.split("/", 1)[0] for name in existing}
    plan = []  # (iteration, members, already in the zip)
    for iteration in iterations:
        members = _members_of(iteration, folder)
        in_zip = iteration.name in in_existing
        plan.append((iteration, members, in_zip))
        result.n_iterations += 1
        for path, arcname, kind in members:
            if kind is None:
                with zipfile.ZipFile(path) as inner:
                    infos = [i for i in inner.infolist() if not i.is_dir()]
                result.n_files += len(infos)
                result.n_bytes += sum(i.file_size for i in infos)
                result.n_entries += 1
            elif kind:
                pass  # an empty folder, counted with the folders below
            else:
                result.n_files += 1
                result.n_entries += 1
                result.n_bytes += path.stat().st_size
        result.n_entries += _count_folders(iteration)

    if dry_run:
        return result

    partial.unlink(missing_ok=True)  # never trusted
    if zip_path.exists():
        shutil.copyfile(zip_path, partial)
        mode = "a"
    else:
        mode = "w"
    expected = {}  # arcname -> (size, crc or None)
    try:
        with zipfile.ZipFile(
            partial, mode, compression=zipfile.ZIP_DEFLATED, allowZip64=True
        ) as zf:
            for iteration, members, in_zip in plan:
                if in_zip:
                    _check_against_zip(iteration, members, existing)
                    continue
                names = {arcname for _, arcname, kind in members if kind is not None}
                for path, arcname, kind in members:
                    if kind is None:
                        _copy_inner_zip(zf, path, arcname, names, expected)
                    elif kind:
                        zf.write(path, arcname)  # stored as "arcname/"
                        expected[arcname + "/"] = (0, None)
                    else:
                        zf.write(path, arcname)
                        expected[arcname] = (path.stat().st_size, None)
        _check_zip(partial, expected)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    _fsync(partial)
    os.replace(partial, zip_path)
    _fsync(folder)
    for iteration, _, _ in plan:
        shutil.rmtree(iteration)
    _fsync(folder)
    result.zip_bytes = zip_path.stat().st_size
    return result


def _count_folders(path):
    n = 0
    for _, dirnames, _ in os.walk(path):
        n += len(dirnames)
    return n + 1


def _copy_inner_zip(zf, path, arcdir, names, expected):
    """Copy the members of an inner zip into ``zf`` under ``arcdir``. Real files
    win over members of the same name."""
    with zipfile.ZipFile(path) as inner:
        for info in inner.infolist():
            member = info.filename
            if not _safe(member):
                raise ArchiveError(f"{path} has an unsafe member '{member}'")
            arcname = f"{arcdir}/{member}"
            if arcname.rstrip("/") in names:
                continue
            new = zipfile.ZipInfo(arcname, date_time=info.date_time)
            new.external_attr = info.external_attr
            new.compress_type = zipfile.ZIP_DEFLATED
            if info.is_dir():
                zf.writestr(new, b"")
                expected[arcname] = (0, None)
            else:
                with inner.open(info) as source, zf.open(
                    new, "w", force_zip64=True
                ) as out:
                    shutil.copyfileobj(source, out, 1 << 20)
                expected[arcname] = (info.file_size, info.CRC)


def _safe(member):
    parts = member.rstrip("/").split("/")
    return not member.startswith("/") and ".." not in parts and "" not in parts


def _check_against_zip(iteration, members, existing):
    """An iteration both on disk and in the zip must match it to be deleted."""
    for path, arcname, kind in members:
        if kind is None:
            raise ArchiveError(
                f"{iteration} is already in the zip but holds {path}; not changed"
            )
        info = existing.get(arcname + "/" if kind else arcname)
        if info is None:
            raise ArchiveError(
                f"{iteration} is already in the zip, but {arcname} is not; not changed"
            )
        if not kind and info.file_size != path.stat().st_size:
            raise ArchiveError(
                f"{iteration} is already in the zip, but {arcname} differs; not changed"
            )


def _check_zip(path, expected):
    """Every expected member is in the zip with its size (and CRC), and every
    member's data is intact."""
    with zipfile.ZipFile(path) as zf:
        infos = zf.NameToInfo
        for name, (size, crc) in expected.items():
            info = infos.get(name)
            if info is None:
                raise ArchiveError(f"{name} is missing from {path}")
            if info.file_size != size:
                raise ArchiveError(f"{name} has the wrong size in {path}")
            if crc is not None and info.CRC != crc:
                raise ArchiveError(f"{name} has the wrong checksum in {path}")
        bad = zf.testzip()
        if bad is not None:
            raise ArchiveError(f"{bad} is corrupt in {path}")


def _fsync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


# ----------------------------------------------------------------------------
# Restoring
# ----------------------------------------------------------------------------


def unarchive_job(directory, report=print):
    """Restore the folders of every zip in a job, check them, then delete the
    zips. Returns the number of files restored."""
    directory = Path(directory)
    n = 0
    zips = sorted(directory.rglob(ARCHIVE_NAME), key=lambda p: len(p.parts))
    for zip_path in zips:
        n += unarchive_loop(zip_path.parent)
    return n


def unarchive_loop(folder):
    """Extract a loop folder's zip, keeping any real file of the same name."""
    folder = Path(folder)
    zip_path = folder / ARCHIVE_NAME
    n = 0
    with zipfile.ZipFile(zip_path) as zf:
        infos = zf.infolist()
        for info in infos:
            if not _safe(info.filename):
                raise ArchiveError(f"{zip_path} has an unsafe member '{info.filename}'")
        for info in infos:
            target = folder / info.filename
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if target.exists():
                continue  # a real file wins
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".unarchiving")
            with zf.open(info) as source, open(tmp, "wb") as out:
                shutil.copyfileobj(source, out, 1 << 20)
            mode = (info.external_attr >> 16) & 0o7777
            if mode:
                os.chmod(tmp, mode)
            when = datetime.datetime(*info.date_time).timestamp()
            os.utime(tmp, (when, when))
            if tmp.stat().st_size != info.file_size:
                raise ArchiveError(f"{target} was not restored whole")
            os.replace(tmp, target)
            n += 1
        # Folders' times, deepest first, after their contents
        for info in sorted(
            (i for i in infos if i.is_dir()), key=lambda i: -i.filename.count("/")
        ):
            when = datetime.datetime(*info.date_time).timestamp()
            os.utime(folder / info.filename, (when, when))
    _fsync(folder)
    zip_path.unlink()
    return n
