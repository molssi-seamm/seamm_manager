=======
History
=======
2026.12.30 -- Internal: the archiving of loops moved to seamm-util
    * The packing that ``seamm-manager archive-jobs`` does is now in seamm-util, where
      jobs also use it to archive their own loops when they end. The command works as
      before.

2026.12.23 -- archive-jobs also archives failed and killed jobs
    * ``seamm-manager archive-jobs`` now archives the loops of jobs that failed
      (error) or were killed, as well as finished ones. Resuming such a job restores
      its archived iterations first (seamm-exec 2026.12.20 and later); tested with a
      job killed in a serial loop with a nested loop, and one killed in a parallel
      loop: both resumed where they stopped and gave the same results as a run that
      was not interrupted.
    * A killed job is recognized from the datastore: its job_data.json still says
      'started', since the job was stopped before it could record its end. Before,
      killed jobs were skipped silently for that reason. Without the datastore, a job
      whose job_data.json says 'started' is left alone, as it may be running.

2026.12.20.1 -- Internal: unarchive-job uses the shared code
    * ``seamm-manager unarchive-job`` now restores a job's archived iterations with
      ``seamm_util.job_files.unarchive``, the same code that resuming a job uses,
      rather than a copy of its own. Needs seamm-util 2026.12.20.

2026.12.20 -- Archive the iterations of finished jobs' loops
    * New command ``seamm-manager archive-jobs``: in each finished job, the
      iterations of each loop that succeeded are packed into one
      ``seamm_iterations.zip`` in the loop's folder, and their folders deleted once
      the zip has been checked against the files (every file a member with its size,
      every member's checksum). A loop of 2,000 iterations goes from about 350,000
      files and folders to one file. The WebUI and ``seamm-job-files`` show the
      members as if they were still in the folder.
    * Failed iterations stay folders; the loops inside them are archived the same
      way. A loop inside an archived iteration goes into the same zip, and a zip is
      never put inside another. The iterations are found from the Loop step's
      ``iteration.out`` and ``stderr.out``, not from their names.
    * Only jobs that are finished, both in ``job_data.json`` and in the datastore,
      are archived. ``--project``, ``--jobs`` and ``--exclude`` choose the jobs;
      ``--dry-run`` reports what would be archived. An interrupted run is finished
      by running it again.
    * New command ``seamm-manager unarchive-job <id>`` restores the folders, with
      their times and permissions.

2026.12.19 -- Bugfix: updates removed the archives of pinned environment versions
    * Where the SEAMM environment is stored as archives (ARC), an update keeps only the
      newest three archives, whether or not their versions are pinned. A pinned
      version is a rollback, and jobs stage its archive, not its folder, so rolling
      back to it meant rebuilding the archive first. On ARC, updates on 2026-12-18 and
      2026-12-19 removed the archives of two pinned versions. The archive of a pinned
      version is now kept as long as the version is pinned; if the pins cannot be
      read, no archive is removed.

2026.11.20 -- Updates remove old environment versions
    * Each update builds a new version of the environment beside the current one,
      and nothing removed the old ones: 47 had piled up on ARC by 2026-11-20, 2.15
      million files and most of the project's file quota. An update that switches to
      a new version now prunes the old ones, keeping the newest three, and, as
      ``environment prune`` does, any less than a day old, pinned, or in use by a
      process on this machine. ``--keep-versions N`` changes how many; ``0`` keeps
      them all.

2026.11.9 -- Updates check first and ask, and no longer stall on Claude's MCP servers
    * An update builds the new environment and then switches to it, but held back the
      switch while any program started through ~/SEAMM/venv was running. The flowchart
      MCP servers that Claude sessions start (seamm-flowchart mcp) are always running,
      so on a machine with Claude open every update quietly did nothing. They no longer
      hold back a switch: they keep what they loaded until reconnected (/mcp), and the
      manager says how many there are.
    * The check now comes first: before building anything, the manager looks for
      programs that would hold the switch back and asks whether to go ahead anyway --
      in the SEAMM-Manager app with a dialog, on a terminal with a yes/no question. If
      SEAMM itself is open (started from a terminal), it says so, so you can close it
      and update again. If you say no, nothing is built and nothing changes. Scripts
      and services are not asked and change nothing; --force goes ahead without
      asking.
    * If the new environment would move a package backwards, the manager asks too;
      if you say no, the new environment is removed again, so no unused copy is left
      on disk. The same if a program started during the build and you decline then.
    * A SEAMM window opened from the SEAMM app never holds an update back; the manager
      says that it keeps the previous version until it is closed and opened again.
    * The manager no longer counts itself among the programs holding a switch back.
    * The app now says when an update was not made, instead of finishing as if it had
      worked.

2026.11.8.2 -- The SEAMM environment can be kept as an archive, for slow shared file systems
    * New per-installation choice, seamm-environment-storage. 'seamm-manager
      environment archive' (inside a Slurm job) switches an installation to archive
      storage: it publishes the current environment as
      <root>/env-archives/seamm-venv-<version>.tar and installs
      <root>/bin/stage_seamm_venv.sh, which cluster queues source in their setup so
      that each job unpacks the environment on its own nodes and runs from there.
      The default, 'directory', is unchanged and is right for a workstation or a
      cluster such as ChemAI.
    * With archive storage, installs, updates and 'environment recreate' build the
      new version on the compute node's local disk (about a minute, instead of hours
      on ARC's /projects), check it as before, publish it as a new archive that jobs
      use at once, then unpack it into <root>/venvs/<version> with 32 tar streams in
      parallel (about a minute and a half on ARC) and switch <root>/venv to it.
    * If an archive exists but a job cannot unpack it, the job fails with a message
      starting 'stage_seamm_venv: FAILED' instead of running from another
      environment.
    * 'environment switch' and 'rollback' move the jobs' archive with the
      environment; 'environment unpack' finishes an update whose job ended after
      publishing the archive; 'environment show' says which archive jobs use.

2026.11.8.1 -- Bugfix: archive storage could replace a hand-built code environment
    * With code-environment-storage = archive, updating a plug-in's code built an
      archive from the plug-in's environment file for whatever environment the code's
      .ini file names -- even one SEAMM did not make, such as a hand-built environment
      for a particular PyTorch or code build. Every job would then have run in the
      plug-in's standard environment instead. Such environments are now left alone,
      as they already were with directory storage.

2026.11.8 -- The codes' conda environments can be kept as archives, for slow shared file systems
    * New per-installation choice, code-environment-storage, of how the codes' conda
      environments are stored ('install --code-environment-storage archive', recorded
      in <root>/installation.ini). The default, 'directory', keeps conda environments
      as before, and is right for a workstation or a cluster such as ChemAI.
    * With 'archive', installing or updating a plug-in's code builds its environment
      on the compute node's local disk, packs it with conda-pack into one file,
      <root>/env-archives/<name>-<date>T<time>.tar, and points <name>.tar at it. Jobs
      unpack it on their own node through <root>/bin/seamm-conda, a wrapper for conda
      that the cluster queues' setup exports as CONDA_EXE. On ARC this takes an
      update of Psi4's environment from hours on /projects to about five minutes, and
      a job unpacks it in about ten seconds.
    * An archive is rebuilt only when the plug-in's environment file changes, when it
      is over a week old, or with --refresh-codes. Archives are never rewritten in
      place; the newest three, and any less than a day old, are kept.
    * If an archive exists but cannot be unpacked, the command fails with a message
      starting 'seamm-conda: FAILED' instead of quietly using another environment.
      Environments without an archive, and every other conda command, pass through
      unchanged.
    * Archive builds run only inside a Slurm job (or with SEAMM_ARCHIVE_BUILD_DIR
      set), since they need fast local disk. Environments that need PyTorch are still
      kept as directories.
    * seamm-manager skips the plug-ins' installers when the copy of seamm-manager in
      the installation's environment is too old to know about archives, rather than
      let it update the environments in place.

2026.10.19 -- Bugfix: the wrong PyTorch for NVIDIA drivers of CUDA 12
    * On a machine whose NVIDIA driver supports CUDA 12 but not 13, such as one with the
      535 driver, codes that use PyTorch (xnn) got torch built for CUDA 13, which cannot
      use the GPU: the installer took torch from the cu128 index, which PyTorch stopped
      updating at torch 2.11, with PyPI as a second index, so PyPI's newer torch -- built
      for CUDA 13 -- won. CUDA 12 drivers now get the cu126 build, which has the newest
      torch, and torch itself comes from that index alone. The environment file's other
      packages are installed with torch held at that build.
    * '--torch-tag' now replaces a torch that cannot use the GPU, as it says: it did
      nothing when the environment file was unchanged, and pip took the replacement for
      the same version and kept the old build.

2026.10.11 -- Pin a version of the environment so that prune keeps it
    * ``seamm-manager environment pin <version> [--reason ...]`` and ``unpin``. Prune
      keeps a pinned version, and ``environment versions`` shows the pins. Prune sees
      only the processes on its own machine, so on a cluster it could remove a
      version that jobs on the compute nodes still use (ARC, 2026-10-10): pin such
      versions.

2026.10.7.1 -- install points at the flowchart upgrade too
    * ``seamm-manager install``, like ``update``, ends by saying so when the
      installation's jobs still have flowcharts in format 2.0, with the command
      that converts them. An installation moved from the conda-based SEAMM
      Installer is installed rather than updated, so until now nothing told it
      that its jobs needed converting.

2026.10.7 -- An example of the JobServer's queue file
    * ``seamm-manager install`` writes ``<root>/queues-example.ini`` (if missing),
      an annotated example of the JobServer's ``<root>/<name>.ini``: a local queue,
      a machine's own SLURM, a remote cluster over ssh and one that bundles a
      flowchart's calculations, every key explained, to copy and edit.
    * Requires Python 3.12.

2026.10.6.1 -- Bugfix: install and update never move a package backwards
    * Installing one package under the published lock could downgrade others already
      installed -- the nightly lock lags the day's releases -- leaving packages with
      unmet requirements (e.g. ``install mbe-step`` took seamm-exec 2026.10.6.1 back to
      2026.10.5.2). Where an installed version is newer than the lock's pin, it is now
      the floor, and the manager says which packages it kept (#34).
    * An environment left with such a conflict could not be repaired by ``update``:
      building the next version began by copying the current one exactly, which no
      resolver can satisfy. The packages being changed are now left out of the copy.
    * Before switching to a new version of the environment, the manager compares it
      with the current one. If a package would go back to an older version that was
      not asked for, would be removed, or requirements would newly be unmet, the new
      version is left built but not switched to, with what to run instead, and the
      plug-ins' installers are not run.
    * ``install``, ``update`` and ``environment recreate`` now exit with status 1 when
      the change was built but not switched to (for the reason above, or because
      processes started through ``<root>/venv`` are running), so scripts can tell that
      nothing changed.
    * ``environment recreate`` is a deliberate clean rebuild at the lock's versions and
      is not checked this way; its help and the documentation now say that it may
      move packages back, and that ``--latest`` keeps today's releases.
    * Bugfix: creating a new installation could fail with "... already exists" when
      its first two environment versions were made within the same second.
    * Removed the support for codes installed in Docker containers, which was no longer
      used or maintained.

2026.10.6 -- The format-2.0 flowchart scan runs once
    * ``update`` scanned every job's flowchart for the old format 2.0 on every run,
      which on a cluster's network file system with tens of thousands of jobs took
      about 15 minutes. Once a scan (or ``flowcharts migrate``) finds nothing old,
      that is recorded in ``<root>/installation.ini`` (``[flowcharts] format = 3.0``)
      and later updates skip the scan; ``flowcharts status`` always scans and
      refreshes the record.
2026.10.5.1 -- PyTorch chosen for the machine; hand-built environments recognised
    * A plug-in whose code needs PyTorch (``torch_managed`` in its installer:
      xnn-step first) no longer takes whatever torch PyPI serves. The installer
      reads the NVIDIA driver's CUDA ceiling from ``nvidia-smi``, installs torch
      from the matching PyTorch index (``seamm_manager.torch_support``), puts the
      rest of the environment file's pip part on that index too, leaves a torch
      that works alone, never replaces one that does not without ``--torch-tag``
      (it may have been built on purpose), and checks afterwards that torch sees
      the GPU and the code imports. A machine with no driver -- a cluster's login
      node -- is asked to decide: ``torch-build = <tag>`` in the plug-in's .ini or
      ``--torch-tag`` (#31).
    * Whether a conda environment is SEAMM's is now read from conda's own history
      (created ``--file seamm-<step>.yml``), not only from the records SEAMM
      leaves when it applies a file: an environment SEAMM once updated by mistake
      has the records but is not SEAMM's.
2026.10.5 -- Stopped services stay stopped; hand-built code environments left alone
    * A service stopped on purpose stays stopped through an environment change or an
      update, which restart only the services that were running (#26).
    * ``environment recreate --latest`` takes each package's newest release on PyPI,
      not the package list's, which lags a release by up to a day (#27).
    * A plug-in's installer leaves alone a conda environment named in its .ini file
      that SEAMM did not make, such as a hand-built MLFF environment, instead of
      applying SEAMM's environment file to it (#28). An environment SEAMM made before
      it began marking them, under a name of the user's choosing, is now treated as
      the user's too.
    * ``update`` no longer runs the installer of a package it has refused as not a
      SEAMM package (#29).
    * ``install`` writes ``<root>/taskserver.ini`` -- the TaskServer's capacity, the
      physical cores and half the memory -- if it is missing.
2026.10.2.3 -- Bugfix: a refused switch no longer changes the current environment
    * After building a new version of the environment, the manager made sure that
      version held the manager's own release. It did so against whatever environment was
      current, so when the switch to the new version was refused (processes started
      through ``<root>/venv`` still running) it changed the environment in use, which the
      versioned environments exist to prevent. The manager's release is now put into the
      new version as part of the build, and the current environment is never touched.
    * Internal: 2026.10.2.2 was not published; one of its tests passed only on a
      development build and failed on the release. The test is fixed.

2026.10.2.1 -- Updates build a new environment rather than changing the current one
    * ``<root>/venv`` is now a link to the current version of the environment, kept in
      ``<root>/venvs/<date and time>``. ``update`` and ``install`` build the next version
      from a copy of the current one plus the change, switch the link, and restart the
      services from it, so a job that is running never sees a half-updated environment.
      The first such update moves an existing ``venv`` into place itself, safely while
      jobs run. ``--in-place`` keeps the old behaviour.
    * New ``environment versions``, ``switch``, ``rollback`` and ``prune`` commands;
      ``environment recreate`` now builds a fresh version and switches to it instead of
      deleting the environment first. A switch is refused, and the new version kept
      ready, while a process started through the link is still running (``--force``
      overrides).
    * New ``compare`` command: runs a flowchart in two environments -- two versions, or
      two installations -- and compares every file the runs produce, numbers within a
      tolerance and timestamps ignored. Use it to check a new version before switching.
    * The development packages of a development installation are updated in the new
      version with everything else, not in the current environment.

2026.10.2 -- Documentation: the upgrade guide for flowchart format 3.0
    * The installation page's section on converting the flowcharts to format 3.0 now
      points to the step-by-step guide in the main SEAMM documentation, *Upgrading to
      flowchart format 3.0*, which also covers the messages you may see, undoing the
      conversion and converting your own flowcharts.

2026.10.1.1 -- Bugfix: update now updates the web interface too
    * The web interface lives in its own environment (``venv-webui``), which ``update``
      never touched: an installation kept its old web interface, and the old datastore
      inside it, until it was updated by hand. ``update --all`` (and ``update
      seamm-webui``) now updates it to the newest release on PyPI, and restarts its
      service when anything in it changed. Found updating an installation to SEAMM
      2026.10.1, whose web interface could not otherwise read flowchart format 3.0.

2026.10.1 -- Convert flowcharts to format 3.0; rebuild the jobs database
    * New ``seamm-manager flowcharts migrate`` converts an installation's job
      flowcharts and its jobs database to SEAMM's new flowchart format 3.0 in one step:
      a dry run and its summary, a confirmation, then -- with the JobServer and web
      interface stopped -- the conversion, which backs up the database and keeps each
      original flowchart beside the new one. ``flowcharts status`` says how many are
      still in format 2.0, and ``update`` ends with a short notice when there are some.
    * New ``seamm-manager datastore rebuild`` rebuilds the jobs database from the job
      directories, keeping the accounts and job owners and the old database as a dated
      backup. A missing jobs database is now built from the job directories rather than
      created empty.
    * Paths are found correctly when SEAMM's packages are installed for development
      (editable).
    * Documented in Usage and Installation.

2026.9.29.2 -- Bugfix: update no longer reinstalls the running manager needlessly
    * ``update --all`` reinstalled the manager's own uv tool every time, even when it
      was already the newest release. On a network filesystem, as on a cluster, the
      running manager's open files can stop the old tool being removed, leaving it
      half deleted: the update then failed part way ("No module named
      'seamm_manager.policy'", and every package "could not reach PyPI"), and the
      manager no longer started. It is now reinstalled only when PyPI has a newer
      release.
    * If updating the manager fails, uv's error is shown, with the command to
      reinstall it.

2026.9.29.1 -- Bugfix: works with a cluster's central conda and Python
    * The codes' conda environments were always looked for, and made, in the conda
      installation's own ``envs`` directory. With a centrally provided conda, as on
      many clusters, that directory is read-only and the environments are elsewhere
      (``envs_dirs`` in ``~/.condarc``), so no environment could be found, updated or
      created. Environments are now found wherever conda has them, and new ones go in
      the first writable directory of ``envs_dirs``, as ``conda create -n`` would put
      them.
    * Installing no longer tries to recreate a code's conda environment that already
      exists; it uses it, and ``update`` brings it up to date.
    * The environment ``<root>/venv`` and the manager itself always use a Python
      installed by uv. When a conda environment was active -- as the central conda's
      base often is on a cluster -- uv used its Python instead, and the environment
      would break whenever that installation changed.

2026.9.29 -- Licensed codes get their configuration file on install
    * Installing the plug-in for a code you install yourself -- ORCA, Gaussian, VASP,
      FHI-aims -- now writes the plug-in's commented template, e.g. ``~/SEAMM/vasp.ini``,
      and says to edit it to give the code's location. Before, it only said to give the
      location in a file that did not exist. An existing file is never changed.
    * ``update`` no longer prints "Unable to update the executables because they were
      not installed using Conda" for these codes.

2026.9.28.1 -- Bugfix: updates respect every installed package's requirements
    * ``update --latest`` and ``--no-constraints`` resolved only the packages being
      updated and their dependencies, ignoring what the other installed packages
      require: updating seamm-thermochemistry moved pint to 0.26.1, breaking mendeleev,
      which needs ``pint<0.25``. Updates without the lock now resolve the whole
      installation at once -- the packages being updated, their dependencies and the
      requirements of everything else installed -- so dependencies are still brought
      up to date as far as every package allows, and if no set of versions satisfies
      them all the update stops with uv's explanation and changes nothing. With the
      lock (the default) everything is brought to the tested set, as before.
    * After installing or updating, the manager checks the environment and warns about
      any installed package whose requirements are not met.

2026.9.28 -- Bugfixes: the right installation, a sturdier datastore, quicker updates
    * The manager run from an installation's own environment -- such as
      ``~/SEAMM_DEV/venv/bin/seamm-manager``, or the app ``SEAMM-Manager (SEAMM_DEV)``
      -- worked on ``~/SEAMM``, showing production's services and shortcuts. It now
      works on the installation it runs from (``--root``, ``--development`` and
      ``$SEAMM_ROOT`` still take precedence), and treats ``~/SEAMM_DEV`` as the
      development installation.
    * ``update --all`` no longer re-solves every code's conda environment each time:
      a plug-in's environment file is applied again only if it changed, or after a
      week. ``update --refresh-codes`` applies them all now.
    * A jobs database that was never put under version control (as older development
      databases were) is now recognised and brought up to date instead of failing
      part-way; a new database is marked with its version when created; and an empty
      ``seamm.db`` (left by a JobServer started before the datastore was installed) or
      one without user accounts is set up properly instead of being taken as ready.
    * Updating the database while the JobServer ran would have crashed, and never
      stopped the JobServer first: it looked for the services under the wrong name.
    * When Zenodo cannot be reached, the manager uses the package list and lock it
      saved last time, with a one-line note, instead of printing a traceback.
    * On macOS, an editor's backup of a service file (``...plist~``) no longer shows up
      as a service.
    * Documentation: running several installations side by side, and trying a new
      release beside production.

2026.9.27.6 -- A trial installation cannot change production's codes
    * Each installation now has a code-environment policy for the external codes'
      conda environments, kept in ``<root>/installation.ini``. ``own`` (always the case
      for ``~/SEAMM``) creates and updates them as before. ``shared``, the default for
      any other installation, uses ``~/SEAMM``'s: installing a plug-in copies its
      ``<code>.ini`` from ``~/SEAMM``, and installing, updating or uninstalling never
      touches a conda environment, only reports. ``prefixed`` gives the installation its
      own copies named ``seamm-<name>-<code>``. ``install --code-environments`` chooses
      it and ``environment show`` shows it.
    * Before, installing plug-ins in a second installation recreated the shared
      environments, which is how a test on 2026-09-27 replaced the codes' environments
      on one machine.
    * The policy is applied by the seamm-manager in the installation's own
      environment. If that copy is too old to know about it, the manager now skips the
      plug-ins' install, update and uninstall steps in a non-default installation
      instead of letting them run.

2026.9.27.5 -- Several installations side by side; update --latest fixed
    * The services, desktop apps and macOS service bundles of an installation other
      than ``~/SEAMM`` now carry its name, which is the root's directory name unless
      the new ``--name`` option gives another: ``jobserver-SEAMM_NEW``,
      ``SEAMM (SEAMM_NEW)``, ``SEAMM-JobServer-SEAMM_NEW``. Before, any root other than
      ``~/SEAMM`` and ``~/SEAMM_DEV`` used the same names as ``~/SEAMM``, so creating
      its services replaced production's. ``~/SEAMM_DEV`` now follows the same rule
      (``jobserver-SEAMM_DEV`` rather than ``dev_jobserver``).
    * ``services create`` stops and replaces any other SEAMM service of the same kind
      started with the same root, whatever its name, so two JobServers never share one
      datastore. It gives the web interface the service's existing port, or else the
      first free port from 55055, so a second installation's web interface does not
      clash with the first's.
    * ``services status --all`` and ``services show --all`` list every installation's
      services, with their roots. The manager's window shows which installation it is
      working on, and its Services tab can now create the web interface service.
    * The root defaults to ``$SEAMM_ROOT`` when set.
    * ``update --latest`` asked PyPI's JSON API, which could return a stale copy
      shortly after a release; it now asks the simple index that uv installs from.
    * Bugfix: after installing seamm-jobserver, the manager restarted a service named
      after the package, which never exists, so the JobServer was not restarted.

2026.9.27.4 -- Bugfix: plug-in installers use the installation being worked on
    * The plug-ins' installers always wrote their code's ``.ini`` file (``mopac.ini``,
      ``lammps.ini``, ...) into ``~/SEAMM``, even for ``seamm-manager --root X`` or
      ``--development``. The manager now tells them its root, so the files go into the
      installation being installed or updated.
    * An installer run by hand from an installation's environment
      (``<root>/venv/bin/<plug-in>-installer``) works on that installation. ``root`` in
      the per-user ``seamm.ini`` is still honoured but deprecated, as it is shared by
      every installation.

2026.9.27.3 -- Bugfix: services restart now restarts the services
    * ``seamm-manager services restart`` did nothing: it ran the start command, which
      reported that the service was already running. It now stops and starts each
      service, on macOS and Linux. (The restart that ``update`` does after upgrading the
      JobServer was not affected.)
    * When starting, stopping or restarting a service failed, the command and the
      manager's Services tab crashed with an AttributeError instead of showing what
      went wrong. They now print the error.

2026.9.27.2 -- The Mac services show up by name, with the SEAMM icon
    * On macOS the JobServer and the web interface showed up in Activity Monitor and
      ``ps`` as ``python3.12``. They now run as ``SEAMM-JobServer`` and ``SEAMM-WebUI``
      with the SEAMM icon: ``services create`` puts the environment's Python
      interpreter in a small background app under ``~/SEAMM/services`` (a hard link,
      so no extra disk space) and runs the service with it. Jobs are started exactly as
      before.
    * Existing services keep working as they are. ``seamm-manager update`` says how to
      convert them (``seamm-manager services create --force jobserver webui``, when no
      jobs are running), and keeps the bundles' interpreter in step with the
      environment.
    * ``services create --force`` sometimes left the new service stopped, without any
      message: launchd was still removing the old one when it was started. Stopping a
      service now waits until launchd has finished.

2026.9.27.1 -- Bugfix: the Mac apps no longer ask for Rosetta
    * On an Apple Silicon Mac without Rosetta, starting SEAMM or SEAMM-Manager from its
      app showed a dialog asking to install Rosetta. The app's executable was a shell
      script, which carries no architecture, so macOS assumed it might need Intel code.
      The apps now use a small compiled launcher, built for both Apple Silicon and
      Intel, which runs the same script from the app's Resources folder. Nothing in
      SEAMM needs Rosetta.
    * ``seamm-manager update`` converts existing apps automatically (and keeps their
      version current); ``seamm-manager apps update`` does the same on its own.
    * The app's process is now SEAMM itself rather than a shell waiting on it.

2026.9.27 -- update --latest picks up a same-day release from PyPI
    * ``seamm-manager update`` takes the available version of each package from the
      package list published nightly, so a release made today was reported as
      "Everything is up to date" until the next day, and ``--no-constraints`` did not
      help. The new ``--latest`` option asks PyPI for each package's newest release,
      pins it exactly when it is newer than the list's, and updates without the lock
      file (which would pin yesterday's version). If PyPI cannot be reached the
      package list is used as before.

2026.9.26.6 -- Bugfix: environment files no longer upgrade a machine's torch
    * Applying a plug-in's environment file to an existing conda environment no
      longer upgrades bare pip requirements. Conda runs a file's ``pip:`` section
      with ``pip install -U``, so ``torch`` in xnn_step's file was upgraded, in the
      ``seamm-lammps`` environment that xnn.ini on ChemAI shares with LAMMPS, to a
      CUDA 13 build the driver cannot run. Now a bare name is installed only if
      missing, while a requirement with a version specifier (``xnns>=0.3.0``,
      ``e3nn==0.4.4``) is kept current within it. The plug-in that adds the MLFF
      engine to LAMMPS's environment keeps doing so; the machine's driver-matched
      torch is left alone.

2026.9.26.5 -- Bugfix: the manager's release was only synced alongside other updates
    * The step added in 2026.9.26.4 that puts the running manager's release into the
      environment ran only when some other package was being installed or updated, so
      an environment with nothing else to update kept the older manager. It now runs
      every time.

2026.9.26.4 -- The environment keeps the manager's own release; manual codes
    * After installing or updating, the manager puts its own release into the
      environment if the package list still names an older one. The list is refreshed
      nightly, so for up to a day after a manager release the environment -- and with it
      the plug-ins' installers -- used to get the previous version.
    * A plug-in installer for a code that is not installed automatically (ORCA,
      Gaussian, VASP) now says so when asked to install, instead of failing with an
      AttributeError about a missing environment file.

2026.9.26.3 -- Bugfixes from the first Linux migration (ChemAI)
    * ``update --all`` upgrades the manager itself with a forced, index-refreshing
      reinstall; ``uv tool upgrade`` could report "Nothing to upgrade" minutes after a
      release because uv reused its cached view of PyPI.
    * The datastore version check ran ``alembic`` from the PATH, which the
      manager's own tool environment does not have; it now runs the environment's
      alembic, like the migration itself. On ChemAI this made a fresh install end
      in "updated to version unknown, but it should be None".
    * ``services create`` on Linux crashed after deleting the old unit and before
      writing the new one (the executable path is now a ``Path``), leaving no
      service. Found on ChemAI; the unit was restored by hand.

2026.9.26.2 -- Bugfixes from a first installation on a brand-new Mac
    * On a fresh Mac ``uv tool install seamm-manager`` built the manager on the
      system Python 3.9, because nothing declared a minimum version. The package now
      requires Python 3.12 or later, so uv installs one if needed.
    * A plug-in's own installer that fails (for instance because conda is not
      installed) now reports what went wrong, instead of leaving the code silently
      uninstalled.
    * The datastore is created at installation, and before a service is started,
      rather than by the web interface's first start; a JobServer created first
      used to crash-loop on the missing database.

2026.9.26.1 -- Bugfixes from the first real migration
    * Conda could not be found by a manager or plug-in installer launched from the
      Dock or as a service, whose PATH is minimal, so the GUI showed a traceback in
      each plug-in's description. Conda is now found through ``$CONDA_EXE``, the PATH,
      or the usual installation directories, and its directory is passed on to
      sub-processes. With no conda environment active the base installation is taken
      from ``root_prefix`` rather than the (empty) active prefix.
    * The services and datastore commands used the raw ``--root`` option, which is
      empty when the default root applies; the post-install step crashed. They now
      use the resolved root.
    * A plug-in installer writing a fresh ``<code>.ini`` crashed serializing an empty
      configuration.
    * The manager's desktop app is ``SEAMM-Manager``, running ``seamm-manager``.
    * ``install`` runs the per-package steps (datastore update, the plug-ins' own
      installers) for the packages it installed or updated; ``--rerun-installers``
      runs them for every requested package, which recovers an interrupted install.

2026.9.26 -- First release of seamm-manager
    * seamm-manager replaces seamm-installer. It manages a SEAMM installation in a
      uv-managed Python virtual environment under the SEAMM root (``~/SEAMM/venv``):
      every package comes from PyPI, resolved against the published lock file, so an
      installation is reproducible and takes seconds rather than minutes. Conda is
      used only for the external codes' own environments (MOPAC, Psi4, LAMMPS, ...).
    * ``seamm-manager install --all`` creates the environment (Python 3.12 via uv) and
      installs SEAMM with all the MolSSI plug-ins in one constrained step; ``update``
      keeps the manager and the packages current; a new ``environment`` command shows,
      creates, recreates or removes the environment. Services, desktop apps and the
      datastore migration use the environment's own executables.
    * seamm-installer stays available for existing conda-based installations, which
      keep working but no longer receive updates; see the migration guide in the
      installation documentation. A ``seamm_installer`` compatibility module keeps the
      plug-ins' own installers working inside the new environment.
