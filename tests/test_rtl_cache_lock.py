"""Contention on the shared RTL is distinct from a busy project."""
from contextlib import contextmanager
import errno
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

from compat.rtl import _cache_lock


class Builder:
    def __init__(self, failures, code=errno.EACCES):
        self.failures = failures
        self.code = code
        self.attempts = self.releases = 0

    @contextmanager
    def project_lock(self, folder):
        self.attempts += 1
        if self.attempts <= self.failures:
            raise RuntimeError('busy') from OSError(self.code, 'file lock')
        try:
            yield
        finally:
            self.releases += 1


class RtlCacheLockTests(unittest.TestCase):
    def test_release_after_contention(self):
        backend = Builder(2)
        with patch('compat.rtl.time.sleep') as delay:
            with _cache_lock(backend, Path('cache')):
                self.assertEqual((backend.attempts, backend.releases), (3, 0))
            self.assertEqual((backend.releases, delay.call_count), (1, 2))

    def test_timeout_does_not_enter_body(self):
        backend = Builder(10)
        with self.assertRaisesRegex(RuntimeError, 'RTL002.*cache'):
            with _cache_lock(backend, Path('cache'), timeout=0):
                self.fail('unexpected entry')
        self.assertEqual((backend.attempts, backend.releases), (1, 0))

    def test_other_failure_is_immediate(self):
        backend = Builder(1, errno.EIO)
        with self.assertRaisesRegex(RuntimeError, 'busy'):
            with _cache_lock(backend, Path('cache')):
                self.fail('unexpected entry')
        self.assertEqual(backend.attempts, 1)

    def test_body_is_never_retried(self):
        backend = Builder(0)
        with self.assertRaisesRegex(RuntimeError, 'compiler'):
            with _cache_lock(backend, Path('cache')):
                raise RuntimeError('compiler') from PermissionError(errno.EACCES, 'file')
        self.assertEqual((backend.attempts, backend.releases), (1, 1))

    @unittest.skipUnless(sys.platform == 'win32', 'Windows backend file lock')
    def test_real_contention_and_separate_project_guard(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from tempfile import TemporaryDirectory
        import apc

        backend = apc.backend()
        acquire = backend.project_lock
        busy = Event()

        @contextmanager
        def observed(path):
            try:
                with acquire(path):
                    yield
            except RuntimeError:
                busy.set()
                raise

        with TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=1) as pool:
            folder = Path(tmp)

            def wait_for_cache():
                with _cache_lock(backend, folder):
                    return True

            with patch.object(backend, 'project_lock', observed):
                with acquire(folder):
                    with self.assertRaisesRegex(RuntimeError, 'Another build'):
                        with acquire(folder):
                            self.fail('project lock unexpectedly shared')
                    pending = pool.submit(wait_for_cache)
                    self.assertTrue(busy.wait(2))
                    self.assertFalse(pending.done())
                self.assertTrue(pending.result(timeout=3))
            with acquire(folder):
                pass
