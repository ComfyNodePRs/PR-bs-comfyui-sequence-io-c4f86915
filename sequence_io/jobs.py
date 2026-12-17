# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Enob-Studio S.L. and Juan Gea
"""Cola de escritura en segundo plano (write_mode = background).

El nodo saver valida, prepara el trabajo y lo encola; devuelve el control a ComfyUI al instante y
un único hilo trabajador escribe las secuencias una tras otra (cada trabajo usa internamente su
propio pool de hilos para codificar). La cola está acotada: si hay demasiados trabajos pendientes,
el nodo espera (contrapresión) para no acumular en RAM decenas de lotes de imágenes.

Progreso y resultado se notifican al frontend por websocket (`sequence_io.job`) y por HTTP
(`GET /sequence_io/jobs`).
"""
import logging
import queue
import threading
import time
import uuid

log = logging.getLogger("SequenceIO")

MAX_QUEUE = 4
MAX_HISTORY = 50


class Job:
    def __init__(self, kind, description, total, folder=""):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.description = description
        self.folder = folder
        self.total = int(total)
        self.done = 0
        self.status = "queued"   # queued | running | done | error | cancelled
        self.error = None
        self.created = time.time()
        self.started = None
        self.finished = None
        self.cancel_event = threading.Event()
        self._last_emit = 0.0

    @property
    def cancelled(self):
        return self.cancel_event.is_set()

    def progress(self, done=None, step=1):
        self.done = int(done) if done is not None else self.done + step
        now = time.time()
        if now - self._last_emit >= 0.5:
            self._last_emit = now
            _emit(self)

    def to_dict(self):
        return {
            "id": self.id, "kind": self.kind, "description": self.description, "folder": self.folder,
            "total": self.total, "done": self.done, "status": self.status, "error": self.error,
            "created": self.created, "started": self.started, "finished": self.finished,
        }


def _emit(job):
    try:
        from server import PromptServer
        srv = PromptServer.instance
        if srv is not None:
            srv.send_sync("sequence_io.job", job.to_dict())
    except Exception:  # fuera de ComfyUI (tests) no hay servidor
        pass


class JobManager:
    def __init__(self, max_queue=MAX_QUEUE):
        self._queue = queue.Queue(maxsize=max_queue)
        self._jobs = {}
        self._order = []
        self._lock = threading.Lock()
        self._thread = None
        self.current = None

    def _ensure_worker(self):
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="SequenceIO-writer", daemon=True)
            self._thread.start()

    def submit(self, job, fn):
        """Encola `fn(job)`. Bloquea si la cola está llena (contrapresión)."""
        with self._lock:
            self._jobs[job.id] = job
            self._order.append(job.id)
            while len(self._order) > MAX_HISTORY:
                old = self._order.pop(0)
                if self._jobs.get(old) is not None and self._jobs[old].status in ("done", "error", "cancelled"):
                    self._jobs.pop(old, None)
                else:
                    self._order.insert(0, old)
                    break
        self._ensure_worker()
        _emit(job)
        self._queue.put((job, fn))  # bloquea si está llena
        return job

    def _run(self):
        while True:
            job, fn = self._queue.get()
            self.current = job
            if job.cancelled:
                job.status = "cancelled"
                job.finished = time.time()
                _emit(job)
                self._queue.task_done()
                continue
            job.status = "running"
            job.started = time.time()
            _emit(job)
            try:
                fn(job)
                job.status = "cancelled" if job.cancelled else "done"
            except Exception as exc:  # noqa: BLE001
                job.status = "error"
                job.error = str(exc)
                log.exception("[SequenceIO] Trabajo en segundo plano fallido: %s", exc)
            finally:
                job.finished = time.time()
                job.done = job.done if job.status != "done" else job.total
                self.current = None
                _emit(job)
                self._queue.task_done()

    def list(self):
        with self._lock:
            return [self._jobs[i].to_dict() for i in self._order if i in self._jobs]

    def get(self, job_id):
        return self._jobs.get(job_id)

    def cancel(self, job_id):
        job = self._jobs.get(job_id)
        if job is None:
            return False
        job.cancel_event.set()
        return True

    def wait_idle(self, timeout=None):
        """Solo para tests: espera a que se vacíe la cola."""
        end = None if timeout is None else time.time() + timeout
        while True:
            if self._queue.unfinished_tasks == 0:
                return True
            if end is not None and time.time() > end:
                return False
            time.sleep(0.02)


manager = JobManager()
