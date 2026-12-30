# -*- coding: utf-8 -*-

"""Archive the iterations of stopped jobs' loops, one zip per loop folder.

A loop leaves one folder per iteration, and a long loop leaves hundreds of thousands
of small files. Once a job has stopped (finished, failed or killed), the iterations of
each loop that succeeded are packed into ``<loop folder>/seamm_iterations.zip`` and
their folders deleted. The members are paths relative to the loop folder, and every
SEAMM reader (``seamm_util.job_files``) shows them as if they were still in that
folder.

The packing itself, and its rules, are in ``seamm_util.job_archive``, which jobs also
use to archive their own loops when they end. Here are the choice of the jobs and the
commands. A job that failed or was killed can still be resumed: resuming restores its
archived iterations first (seamm-exec 2026.12.20 and later).
"""

import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from seamm_util.job_archive import Totals, archive_job
from seamm_util.job_files import unarchive

from . import my

#: The states of jobs that are archived. Resuming a job that failed or was killed
#: restores its archived iterations first (seamm-exec 2026.12.20 and later).
ARCHIVE_STATES = ("finished", "error", "killed")
#: The states job_data.json of a killed job may still have: the job was stopped
#: before it could record its end, so only the datastore knows it was killed.
KILLED_JOB_DATA_STATES = ("submitted", "started", "running")


# ----------------------------------------------------------------------------
# Command-line interface
# ----------------------------------------------------------------------------


def setup(parser):
    """Define the archive-jobs and unarchive-job commands."""
    tmp = parser.add_parser(
        "archive-jobs",
        help=(
            "Pack the successful iterations of the loops of stopped (finished, "
            "failed or killed) jobs into one zip "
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
    """Why a job is left alone, or None if it can be archived.

    A job is archived when it has stopped: finished, failed (error) or killed, both
    in its job_data.json and in the datastore. A killed job's job_data.json may
    still say it is running, since the job was stopped before it could record its
    end; the datastore's 'killed' is enough for it.
    """
    data = read_job_data(directory)
    if data is None:
        return "no readable job_data.json"
    state = data.get("state")
    stored = states.get(job_id) if states else None
    if stored == "killed" and state in KILLED_JOB_DATA_STATES:
        return None
    if state not in ARCHIVE_STATES:
        return f"its state is '{state}'"
    if states and stored not in ARCHIVE_STATES:
        return f"the datastore says '{stored}'"
    return None


def archive_jobs(
    jobs_root, projects=None, jobs=None, exclude=(), dry_run=False, report=print
):
    """Archive the loops of the stopped jobs chosen. Returns 0, or 1 on errors."""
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
        report("No stopped job had loop iterations to archive.")
    return status


# ----------------------------------------------------------------------------
# Restoring
# ----------------------------------------------------------------------------


def unarchive_job(directory, report=print):
    """Restore the folders of every zip in a job, then delete the zips. Returns the
    number of files restored. The same as resuming a job does
    (``seamm_util.job_files.unarchive``)."""
    return unarchive(directory)
