"""The scheduled tasks in a process of their own, started and watched by the gunicorn master.

A task may hold the CPU or a database connection for minutes: here it delays no
request and no worker heartbeat, and nothing forks while it runs. No gevent here.
"""
import logging
import os
import signal
import threading
import time

GRACE_ENV = 'UCM_SCHEDULER_GRACEFUL_TIMEOUT'
MASTER_ENV = 'UCM_SCHEDULER_MASTER_PID'  # set by the supervisor: the master that started this process

logger = logging.getLogger('ucm.scheduler_main')


def main() -> int:
    # Named by the master, or read before anything loads: one that dies while this process
    # starts is noticed below
    parent = int(os.environ.get(MASTER_ENV) or os.getppid())
    from services.scheduler_service import SUPERVISED_ENV, get_scheduler
    os.environ[SUPERVISED_ENV] = '1'  # create_app registers the tasks, the loop starts below

    stop = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    signal.signal(signal.SIGHUP, signal.SIG_IGN)  # the master restarts this process itself

    from app import create_app, run_startup_housekeeping
    app = create_app()
    # No browser is connected here: without Redis the events reach the workers through the database
    from services.ws_relay import start_publisher, stop_publisher
    try:
        start_publisher(app)
    except Exception as e:
        logger.error("WebSocket relay not started, scheduler events reach no browser: %s", e)
    run_startup_housekeeping(app, inventory=False)
    scheduler = get_scheduler()
    scheduler.rearm_grace()
    scheduler.start(app=app)
    # Background jobs run here; orphans are recovered once this process holds the lock
    from services.jobs.runner import JobRunner
    runner = JobRunner(app, scheduler).start()
    # HA: reloads this process's own copies; the web worker owns the node's restart
    from services.cluster_commands import start_applier
    start_applier(app, record=False)
    # Reads every stored certificate: in its own thread, the loop already runs
    from services.strict_reader_inventory import start_startup_log
    start_startup_log(app)
    logger.info("Scheduler process %s started", os.getpid())

    while not stop.wait(1):
        if os.getppid() != parent:
            logger.warning("The gunicorn master is gone: the scheduler process stops")
            break

    grace = float(os.environ.get(GRACE_ENV, '30'))
    deadline = time.monotonic() + grace
    runner.stop()
    scheduler.relinquish()
    # The loop, a follower's per-node task and the running jobs share the grace; a job cut
    # short stays running and is concluded by the next start (or, in HA, its lapsed lease)
    if not scheduler.join(grace) or not runner.join(max(0.0, deadline - time.monotonic())):
        # A stop that was asked for: 0, or the arbiter logs "Worker exited with code 1"
        logger.warning("A scheduled task or a background job outlasted %ss: "
                       "the scheduler process exits anyway", grace)
        stop_publisher(timeout=2)
        logging.shutdown()
        os._exit(0)
    stop_publisher()
    logger.info("Scheduler process %s stopped", os.getpid())
    return 0


def exit_code(run) -> int:
    """0 or 1, whatever ``run`` returns or raises.

    The gunicorn arbiter reaps every child with waitpid(-1) and halts the whole
    service on 3 or 4 (worker boot / app load error); a SIGKILL here still logs
    "Worker (pid) was sent SIGKILL", which nothing in this process can prevent.
    """
    try:
        code = run()
    except SystemExit as e:
        code = e.code
    except BaseException:
        logger.exception("The scheduler process failed")
        code = 1
    return 0 if code in (0, None) else 1


if __name__ == '__main__':
    code = exit_code(main)
    logging.shutdown()
    os._exit(code)
