#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""Archiving the iterations of finished jobs' loops (seamm-manager archive-jobs)."""

import json
import os
from pathlib import Path
import sqlite3
import zipfile

import pytest

from seamm_util.job_archive import ArchiveError, archive_job
from seamm_util.job_files import ARCHIVE_NAME, JobFolder

from seamm_manager import job_archive
from seamm_manager.job_archive import (
    archive_jobs,
    parse_ids,
    unarchive_job,
)


def write(path, text="x"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def iteration(path, failed=False, files=("a.out", "1/step.out", "2/sub/b.txt")):
    path = Path(path)
    write(path / "iteration.out", f"iteration {path.name}\n")
    for name in files:
        write(path / name, f"{path.name}:{name}\n" * 3)
    if failed:
        write(path / "stderr.out", "Traceback ...\n")
    return path


def make_job(jobs_root, job_id, state="finished", project="P"):
    """A job with a loop at step 7:

    iter_1  ok, with an inner loop at 3/ (ok, failed)
    iter_2  ok, with an empty folder
    iter_3  failed, with an inner loop at 3/ (ok, ok, failed)
    iter_4  ok, whose inner loop was archived already, plus a failed iteration
    """
    job = Path(jobs_root) / "projects" / project / f"Job_{job_id:06d}"
    write(
        job / "job_data.json",
        "!MolSSI job_data 1.0\n" + json.dumps({"state": state, "job id": job_id}),
    )
    write(job / "job.out", "job\n")
    write(job / "flowchart.flow", "flowchart\n")
    write(job / "7" / "step.out", "the loop's own file\n")

    loop = job / "7"
    one = iteration(loop / "iter_1")
    iteration(one / "3" / "inner_a")
    iteration(one / "3" / "inner_b", failed=True)
    two = iteration(loop / "iter_2")
    (two / "6").mkdir()
    three = iteration(loop / "iter_3", failed=True)
    iteration(three / "3" / "inner_a")
    iteration(three / "3" / "inner_b")
    iteration(three / "3" / "inner_c", failed=True)
    four = iteration(loop / "iter_4")
    inner = four / "3"
    iteration(inner / "inner_a")
    iteration(inner / "inner_b")
    with zipfile.ZipFile(inner / ARCHIVE_NAME, "w") as zf:
        for path in sorted((inner / "inner_a").rglob("*")) + sorted(
            (inner / "inner_b").rglob("*")
        ):
            zf.write(path, path.relative_to(inner).as_posix())
    import shutil

    shutil.rmtree(inner / "inner_a")
    shutil.rmtree(inner / "inner_b")
    iteration(inner / "inner_c", failed=True)
    return job


def snapshot(job):
    """{path: bytes} of the files a reader sees (not the zips themselves), and the
    folders, including the empty one, iter_2/6."""
    folder = JobFolder(job)
    files = {}
    for entry in folder.walk(""):
        if entry.name != ARCHIVE_NAME:
            files[entry.path] = folder.read_bytes(entry.path)
    folders = {str(Path(p).parent) for p in files}
    if folder.is_dir("7/iter_2/6"):
        folders.add("7/iter_2/6")
    return files, folders


def on_disk(job):
    """The real files and folders, relative to the job."""
    return sorted(
        p.relative_to(job).as_posix() for p in Path(job).rglob("*") if p.is_file()
    )


@pytest.fixture
def jobs_root(tmp_path):
    root = tmp_path / "Jobs"
    make_job(root, 1)
    return root


def test_parse_ids():
    assert parse_ids("335-337,1300") == {335, 336, 337, 1300}
    assert parse_ids(None) == set()


def test_dry_run_changes_nothing(jobs_root):
    job = jobs_root / "projects" / "P" / "Job_000001"
    before = on_disk(job)
    result = archive_job(job, dry_run=True)
    assert on_disk(job) == before
    # 7/ (iter_1, iter_2, iter_4) and iter_3/3/ (inner_a, inner_b)
    assert result.n_loops == 2
    assert result.n_iterations == 5
    assert result.n_failed == 2
    # Every file and folder of the 5 iterations (the inner zip counts as one)
    archived = [job / "7" / name for name in ("iter_1", "iter_2", "iter_4")] + [
        job / "7" / "iter_3" / "3" / name for name in ("inner_a", "inner_b")
    ]
    assert result.n_entries == sum(
        1 + sum(1 for _ in path.rglob("*")) for path in archived
    )  # iter_3 and iter_3/3/inner_c; the rest go in


def test_archive_keeps_what_readers_see(jobs_root):
    job = jobs_root / "projects" / "P" / "Job_000001"
    files, folders = snapshot(job)
    archive_job(job)
    assert snapshot(job) == (files, folders)

    # The successful iterations are gone from the disk ...
    for name in ("iter_1", "iter_2", "iter_4"):
        assert not (job / "7" / name).exists()
    # ... the failed one is a folder, its inner loop archived but its own failure kept
    assert (job / "7" / "iter_3" / "stderr.out").exists()
    assert (job / "7" / "iter_3" / "3" / ARCHIVE_NAME).exists()
    assert (job / "7" / "iter_3" / "3" / "inner_c").is_dir()
    assert not (job / "7" / "iter_3" / "3" / "inner_a").exists()
    # ... and the job's and loop's own files stay
    for name in ("job.out", "job_data.json", "flowchart.flow", "7/step.out"):
        assert (job / name).is_file()

    with zipfile.ZipFile(job / "7" / ARCHIVE_NAME) as zf:
        names = zf.namelist()
    # A zip never holds another: iter_4's inner zip was merged in
    assert not any(n.endswith(ARCHIVE_NAME) for n in names)
    assert "iter_4/3/inner_a/a.out" in names
    assert "iter_4/3/inner_c/stderr.out" in names  # inner failures go in too
    assert "iter_2/6/" in names  # empty folders are kept
    assert not [p for p in Path(job).rglob("*.partial")]


def test_archive_keeps_times_and_permissions(jobs_root):
    job = jobs_root / "projects" / "P" / "Job_000001"
    path = job / "7" / "iter_1" / "a.out"
    os.chmod(path, 0o640)
    os.utime(path, (1_700_000_000, 1_700_000_000))
    archive_job(job)
    with zipfile.ZipFile(job / "7" / ARCHIVE_NAME) as zf:
        info = zf.getinfo("iter_1/a.out")
    assert (info.external_attr >> 16) & 0o777 == 0o640
    unarchive_job(job)
    assert path.stat().st_mode & 0o777 == 0o640
    assert abs(path.stat().st_mtime - 1_700_000_000) <= 2


def test_a_second_run_does_nothing(jobs_root):
    job = jobs_root / "projects" / "P" / "Job_000001"
    archive_job(job)
    before = (job / "7" / ARCHIVE_NAME).read_bytes()
    result = archive_job(job)
    assert result.n_loops == 0
    assert (job / "7" / ARCHIVE_NAME).read_bytes() == before


def test_an_interrupted_run_is_finished(jobs_root):
    """An iteration both in the zip and on disk (deleted after the swap) is only
    deleted; a leftover .partial is never trusted; a new iteration is added."""
    job = jobs_root / "projects" / "P" / "Job_000001"
    files, folders = snapshot(job)
    archive_job(job)
    loop = job / "7"
    with zipfile.ZipFile(loop / ARCHIVE_NAME) as zf:
        for name in zf.namelist():
            if name.startswith("iter_2/"):
                zf.extract(name, loop)
    write(loop / (ARCHIVE_NAME + ".partial"), "rubbish")
    iteration(loop / "iter_5")
    files.update(
        {
            k.replace("iter_1/", "iter_5/", 1): v.replace(b"iter_1", b"iter_5")
            for k, v in files.items()
            if k.startswith("7/iter_1/") and "/3/" not in k
        }
    )
    archive_job(job)
    assert not (loop / "iter_2").exists()
    assert not (loop / "iter_5").exists()
    assert not (loop / (ARCHIVE_NAME + ".partial")).exists()
    seen, _ = snapshot(job)
    assert seen == files


def test_a_mismatch_changes_nothing(jobs_root):
    job = jobs_root / "projects" / "P" / "Job_000001"
    archive_job(job)
    loop = job / "7"
    with zipfile.ZipFile(loop / ARCHIVE_NAME) as zf:
        zf.extract("iter_2/iteration.out", loop)
        zf.extract("iter_2/a.out", loop)
    write(loop / "iter_2" / "a.out", "something else entirely\n")
    before = (loop / ARCHIVE_NAME).read_bytes()
    with pytest.raises(ArchiveError, match="differs"):
        archive_job(job)
    assert (loop / "iter_2" / "a.out").exists()
    assert (loop / ARCHIVE_NAME).read_bytes() == before
    assert not (loop / (ARCHIVE_NAME + ".partial")).exists()


def test_links_are_not_archived(jobs_root):
    job = jobs_root / "projects" / "P" / "Job_000001"
    os.symlink("a.out", job / "7" / "iter_1" / "link")
    before = on_disk(job)
    with pytest.raises(ArchiveError, match="link"):
        archive_job(job)
    assert on_disk(job) == before
    assert not (job / "7" / ARCHIVE_NAME).exists()


def test_unarchive_restores_the_folders(jobs_root):
    job = jobs_root / "projects" / "P" / "Job_000001"
    files, folders = snapshot(job)
    real_before = set(on_disk(job))
    archive_job(job)
    unarchive_job(job)
    assert snapshot(job) == (files, folders)
    assert not list(Path(job).rglob(ARCHIVE_NAME))
    # Every file is real again, and iter_4's inner zip is now folders
    real_after = set(on_disk(job))
    assert real_before - real_after == {"7/iter_4/3/" + ARCHIVE_NAME}
    assert (job / "7" / "iter_2" / "6").is_dir()


def test_stopped_jobs_are_archived(tmp_path):
    """Finished, failed and killed jobs are archived; waiting or running ones are
    not. A killed job's job_data.json may still say 'started'."""
    root = tmp_path / "Jobs"
    for job_id, state in (
        (1, "finished"),
        (2, "running"),
        (3, "error"),
        (4, "finished"),
        (6, "started"),
        (7, "killed"),
        (8, "started"),
        (9, "finished"),
    ):
        make_job(root, job_id, state=state)
    make_job(root, 5, project="Other")
    db = sqlite3.connect(root / "seamm.db")
    db.execute("CREATE TABLE jobs (id INTEGER, status VARCHAR)")
    db.executemany(
        "INSERT INTO jobs VALUES (?, ?)",
        [
            (1, "finished"),
            (2, "running"),
            (3, "error"),
            (4, "submitted"),
            (5, "finished"),
            (6, "killed"),
            (7, "killed"),
            (8, "started"),
            (9, "kill"),
        ],
    )
    db.commit()
    db.close()

    def archived(job_id, project="P"):
        return (
            root / "projects" / project / f"Job_{job_id:06d}" / "7" / ARCHIVE_NAME
        ).exists()

    lines = []
    assert archive_jobs(root, projects=["P"], exclude={1}, report=lines.append) == 0
    assert [j for j in (1, 2, 3, 4, 6, 7, 8, 9) if archived(j)] == [3, 6, 7]
    assert not archived(5, "Other")

    lines = []
    archive_jobs(root, jobs={1, 2, 4, 5, 8, 9}, report=lines.append)
    assert archived(1)
    assert archived(5, "Other")
    text = "\n".join(lines)
    assert "Job 2: skipped, its state is 'running'" in text
    assert "Job 4: skipped, the datastore says 'submitted'" in text
    assert "Job 8: skipped, its state is 'started'" in text
    assert "Job 9: skipped, the datastore says 'kill'" in text


def test_a_started_job_without_a_datastore_is_left_alone(tmp_path):
    """Without the datastore, a job_data.json that says 'started' could be a
    running job, so it is not archived."""
    root = tmp_path / "Jobs"
    make_job(root, 1, state="started")
    make_job(root, 2, state="killed")
    lines = []
    archive_jobs(root, jobs={1, 2}, report=lines.append)
    assert "Job 1: skipped, its state is 'started'" in "\n".join(lines)
    assert not (root / "projects" / "P" / "Job_000001" / "7" / ARCHIVE_NAME).exists()
    assert (root / "projects" / "P" / "Job_000002" / "7" / ARCHIVE_NAME).exists()


def test_the_command_line(tmp_path, monkeypatch, capsys):
    import argparse

    root = tmp_path / "SEAMM"
    make_job(root / "Jobs", 1164)
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    job_archive.setup(sub)
    monkeypatch.setattr(job_archive.my, "root", root)

    monkeypatch.setattr(job_archive.my, "options", parser.parse_args(["archive-jobs"]))
    assert job_archive.my.options.func() == 0
    assert "Job 1164: 2 loops, 5 iterations archived" in capsys.readouterr().out

    monkeypatch.setattr(
        job_archive.my, "options", parser.parse_args(["unarchive-job", "1164"])
    )
    assert job_archive.my.options.func() == 0
    assert "Job 1164: restored" in capsys.readouterr().out
    assert not list((root / "Jobs").rglob(ARCHIVE_NAME))


def test_no_jobs_folder(tmp_path, monkeypatch):
    import argparse

    parser = argparse.ArgumentParser()
    job_archive.setup(parser.add_subparsers())
    monkeypatch.setattr(job_archive.my, "root", tmp_path)
    monkeypatch.setattr(job_archive.my, "options", parser.parse_args(["archive-jobs"]))
    with pytest.raises(SystemExit, match="There are no jobs"):
        job_archive.my.options.func()
