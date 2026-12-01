import asyncio
import threading
from concurrent.futures import CancelledError

from PySide6.QtCore import QObject, Signal


class Tasks(QObject):
    done = Signal(int, object, object)
    progress = Signal(int, object)

    def __init__(self):
        super().__init__()
        self.loop = asyncio.new_event_loop()
        self.counter = 0
        self.pending = {}
        self.worker = threading.Thread(target=self.run, daemon=True)
        self.worker.start()

    def run(self):
        self.loop.run_forever()
        remaining = asyncio.all_tasks(self.loop)
        for task in remaining:
            task.cancel()
        if remaining:
            self.loop.run_until_complete(asyncio.gather(*remaining, return_exceptions=True))
        self.loop.run_until_complete(self.loop.shutdown_asyncgens())
        self.loop.run_until_complete(self.loop.shutdown_default_executor())
        self.loop.close()

    def submit(self, coroutine_factory):
        self.counter += 1
        job = self.counter

        async def run():
            return await coroutine_factory(lambda value: self.progress.emit(job, value))

        future = asyncio.run_coroutine_threadsafe(run(), self.loop)
        self.pending[job] = future

        def finish(result):
            error = CancelledError() if result.cancelled() else result.exception()
            self.done.emit(job, None if error is not None else result.result(), error)

        future.add_done_callback(finish)
        return job

    def cancel(self, job):
        future = self.pending.get(job)
        if future:
            future.cancel()

    def close(self):
        self.loop.call_soon_threadsafe(self.loop.stop)
