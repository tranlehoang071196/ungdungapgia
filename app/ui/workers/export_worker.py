"""
Background worker for exporting Excel and Word documents without freezing the GUI.
Uses QThreadPool and QRunnable.
"""
from typing import Callable, Any, Dict, Set
from PySide6.QtCore import QObject, QRunnable, Signal, Slot, QThreadPool

class ExportWorkerSignals(QObject):
    finished = Signal(str)
    error = Signal(str)

class ExportRunnable(QRunnable):
    def __init__(self, task_fn: Callable[..., str], *args, **kwargs):
        super().__init__()
        self.task_fn = task_fn
        self.args = args
        self.kwargs = kwargs
        self.signals = ExportWorkerSignals()

    @Slot()
    def run(self):
        try:
            output_file = self.task_fn(*self.args, **self.kwargs)
            self.signals.finished.emit(str(output_file))
        except Exception as e:
            self.signals.error.emit(str(e))

# Persistent set to retain strong Python references to running tasks.
# Without this, Python GC deletes the runnable and its signals QObject before the worker finishes,
# causing Qt to disconnect signal receivers and drop the finished/error notifications.
_active_export_runnables: Set[ExportRunnable] = set()

def run_export_task(task_fn: Callable[..., str], on_finished: Callable[[str], None],
                    on_error: Callable[[str], None], *args, **kwargs) -> ExportRunnable:
    runnable = ExportRunnable(task_fn, *args, **kwargs)
    _active_export_runnables.add(runnable)

    def _cleanup_and_finish(res: str):
        _active_export_runnables.discard(runnable)
        on_finished(res)

    def _cleanup_and_error(err: str):
        _active_export_runnables.discard(runnable)
        on_error(err)

    runnable.signals.finished.connect(_cleanup_and_finish)
    runnable.signals.error.connect(_cleanup_and_error)
    QThreadPool.globalInstance().start(runnable)
    return runnable
