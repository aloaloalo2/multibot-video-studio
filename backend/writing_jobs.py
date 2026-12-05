"""Cancellable author processes, with a receipt even when no terminal answer arrives."""
from contextlib import contextmanager
import json
import math
import os
import signal
import subprocess
import threading
import time

import project_costs
import process_cleanup
import store
import job_timing
import platform_os

LOCK = threading.RLock()
LOCAL = threading.local()
PROCESSES = {}


class Cancelled(Exception):
    pass


@contextmanager
def scope(job):
    previous = getattr(LOCAL, 'job', None)
    LOCAL.job = job
    try:
        yield
    finally:
        LOCAL.job = previous


def check():
    if (getattr(LOCAL, 'job', None) or {}).get('cancelled'):
        raise Cancelled()


def _kill(process):
    if process.poll() is None:
        try:
            platform_os.killpg(process.pid, platform_os.SIGKILL)
        except ProcessLookupError:
            pass


def cancel(job):
    with LOCK:
        job['cancelled'] = True
        process = PROCESSES.get(id(job))
        if process is not None:
            _kill(process)


# A full script at a high effort took over 15 minutes on another Mac and was cut off (user, 15 November 2026: «timed out
# after 900 seconds»); here scripts take 8-11 minutes and a self-review up to 17, so the limit leaves room for a slow day.
TIMEOUT = 2700


@job_timing.measure('service')
def run(command, prompt, root, identity, timeout=TIMEOUT, *, session_cwd=None, category='script', previous_session_cost=0):
    check()
    job = getattr(LOCAL, 'job', None)
    receipt = root / (identity + '-receipt.json')
    started = time.time()
    record = {'status': 'starting', 'started_at': started, 'identity': identity}
    store.atomic_json(receipt, record)
    # Unknown charges stay unknown if the CLI is interrupted or returns malformed output.
    project_costs.record_at(root, 'claude_code', None, identity=identity, category=category)
    process, answer, output = None, {}, ''
    state = 'failed'
    try:
        with LOCK:
            check()
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       text=True, cwd=session_cwd or root, start_new_session=True)
            if job is not None:
                PROCESSES[id(job)] = process
        try:
            output, _ = process.communicate(prompt, timeout=timeout)
            state = 'complete' if process.returncode == 0 else 'failed'
        except subprocess.TimeoutExpired:
            state = 'interrupted'
            _kill(process)
            output, _ = process.communicate(timeout=5)
        for line in reversed(output.strip().splitlines()):
            try:
                value = json.loads(line)
                if isinstance(value, dict):
                    answer = value
                    break
            except ValueError:
                continue
        if (job or {}).get('cancelled'):
            state = 'cancelled'
        elif state == 'interrupted':
            raise subprocess.TimeoutExpired(command, timeout)
        check()
        return process.returncode, answer
    finally:
        process_cleanup.stop_group(process)
        if (job or {}).get('cancelled'):
            state = 'cancelled'
        with LOCK:
            if job is not None and PROCESSES.get(id(job)) is process:
                PROCESSES.pop(id(job), None)
        cumulative=answer.get('total_cost_usd')
        valid=lambda n:type(n) in (int,float) and math.isfinite(n) and n>=0
        incremental=(cumulative-previous_session_cost if valid(cumulative) and valid(previous_session_cost)
                     and cumulative>=previous_session_cost else None)
        store.atomic_json(receipt, {**answer, **record, 'status': state, 'finished_at': time.time(),
                                    'output': output if not answer else None,
                                    'cost_baseline_usd':previous_session_cost,'incremental_cost_usd':incremental})
        project_costs.record_at(root, 'claude_code', incremental, identity=identity, category=category)
