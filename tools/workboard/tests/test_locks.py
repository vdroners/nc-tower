"""
Tests for tools/workboard/locks.py
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

# Add tools/workboard to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from locks import (
    pid_alive,
    read_slots,
    claw_lock_held,
    running_claw_jobs,
    builder_count,
)


class TestPidAlive(unittest.TestCase):
    def test_pid_alive_current_process(self):
        self.assertTrue(pid_alive(os.getpid()))

    def test_pid_alive_none(self):
        self.assertFalse(pid_alive(None))

    def test_pid_alive_zero(self):
        self.assertFalse(pid_alive(0))

    def test_pid_alive_negative(self):
        self.assertFalse(pid_alive(-1))


class TestReadSlots(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.jobs_dir = Path(self.tmpdir.name)

    def tearDown(self):
        self.tmpdir.cleanup()

    def _write(self, filename: str, content: str):
        (self.jobs_dir / filename).write_text(content, encoding='utf-8')

    def test_two_slots_with_name_and_dir(self):
        # Slot 1
        self._write('.lock', '12345\n')
        self._write('.lock.name', 'grok:revc2-grok-wb-a1-scrub')
        self._write('.lock.dir', '/home/user/worktree1')

        # Slot 2
        self._write('.lock.s2', '67890\n')
        self._write('.lock.s2.name', 'claude:x')
        self._write('.lock.s2.dir', '/home/user/worktree2')

        def fake_alive(pid):
            return pid == 12345

        slots = read_slots(str(self.jobs_dir), alive=fake_alive)

        self.assertEqual(len(slots), 2)
        self.assertEqual(slots[0]['slot'], 1)
        self.assertEqual(slots[0]['pid'], 12345)
        self.assertEqual(slots[0]['builder'], 'grok')
        self.assertEqual(slots[0]['job'], 'revc2-grok-wb-a1-scrub')
        self.assertEqual(slots[0]['worktree'], '/home/user/worktree1')
        self.assertTrue(slots[0]['alive'])
        self.assertFalse(slots[0]['orphaned'])

        self.assertEqual(slots[1]['slot'], 2)
        self.assertEqual(slots[1]['pid'], 67890)
        self.assertEqual(slots[1]['builder'], 'claude')
        self.assertEqual(slots[1]['job'], 'x')
        self.assertEqual(slots[1]['worktree'], '/home/user/worktree2')
        self.assertFalse(slots[1]['alive'])
        self.assertTrue(slots[1]['orphaned'])

    def test_lock_select_and_stray_files_ignored(self):
        self._write('.lock', '111\n')
        self._write('.lock.name', 'grok:job1')
        self._write('.lock.dir', '/wt1')
        self._write('.lock.select', 'something')
        self._write('.lock.select.name', 'ignored')
        self._write('.lock.random', 'stray')
        self._write('.lock.s2.name', 'no-lock-file')

        slots = read_slots(str(self.jobs_dir))

        self.assertEqual(len(slots), 1)
        self.assertEqual(slots[0]['slot'], 1)

    def test_empty_and_non_numeric_pid(self):
        self._write('.lock', '')
        self._write('.lock.s2', 'not-a-number\n')
        self._write('.lock.s3', '   \n')

        slots = read_slots(str(self.jobs_dir))

        self.assertEqual(len(slots), 3)
        for s in slots:
            self.assertIsNone(s['pid'])
            self.assertFalse(s['orphaned'])

    def test_fake_alive_false_orphaned_true(self):
        self._write('.lock', '99999\n')
        self._write('.lock.name', 'grok:job1')

        def fake_alive(pid):
            return False

        slots = read_slots(str(self.jobs_dir), alive=fake_alive)
        self.assertEqual(len(slots), 1)
        self.assertEqual(slots[0]['pid'], 99999)
        self.assertFalse(slots[0]['alive'])
        self.assertTrue(slots[0]['orphaned'])

    def test_name_without_colon(self):
        self._write('.lock', '123\n')
        self._write('.lock.name', 'job-without-builder')
        self._write('.lock.dir', '/wt')

        slots = read_slots(str(self.jobs_dir))
        self.assertEqual(len(slots), 1)
        self.assertIsNone(slots[0]['builder'])
        self.assertEqual(slots[0]['job'], 'job-without-builder')

    def test_bad_characters_in_name(self):
        self._write('.lock', '123\n')
        self._write('.lock.name', 'grok:job@bad!')
        self._write('.lock.dir', '/wt')

        slots = read_slots(str(self.jobs_dir))
        self.assertEqual(len(slots), 1)
        self.assertEqual(slots[0]['builder'], 'grok')
        self.assertIsNone(slots[0]['job'])

    def test_missing_jobs_dir(self):
        slots = read_slots('/nonexistent/path/that/does/not/exist')
        self.assertEqual(slots, [])

    def test_worktree_capped_at_200_chars(self):
        long_path = '/a' * 150  # 300 chars
        self._write('.lock', '123\n')
        self._write('.lock.name', 'grok:job1')
        self._write('.lock.dir', long_path)

        slots = read_slots(str(self.jobs_dir))
        self.assertEqual(len(slots), 1)
        self.assertEqual(len(slots[0]['worktree']), 200)

    def test_job_capped_at_200_chars(self):
        long_job = 'j' * 250
        self._write('.lock', '123\n')
        self._write('.lock.name', f'grok:{long_job}')

        slots = read_slots(str(self.jobs_dir))
        self.assertEqual(len(slots), 1)
        self.assertEqual(len(slots[0]['job']), 200)

    def test_pid_overflow_3000000000(self):
        # OverflowError from os.kill should not crash
        self._write('.lock', '3000000000\n')
        self._write('.lock.name', 'grok:job1')
        self._write('.lock.dir', '/wt')
        slots = read_slots(str(self.jobs_dir))
        self.assertEqual(len(slots), 1)
        self.assertIsNone(slots[0]['pid'])

    def test_pid_overflow_2147483648(self):
        # OverflowError from os.kill should not crash
        self._write('.lock', '2147483648\n')
        self._write('.lock.name', 'grok:job1')
        self._write('.lock.dir', '/wt')
        slots = read_slots(str(self.jobs_dir))
        self.assertEqual(len(slots), 1)
        self.assertIsNone(slots[0]['pid'])

    def test_pid_invalid_digit(self):
        # 9*5000 = 45000 but int() would fail
        self._write('.lock', '9*5000\n')
        self._write('.lock.name', 'grok:job1')
        self._write('.lock.dir', '/wt')
        slots = read_slots(str(self.jobs_dir))
        self.assertEqual(len(slots), 1)
        self.assertIsNone(slots[0]['pid'])

    def test_pid_unicode_digit(self):
        # Unicode digit should not crash
        self._write('.lock', '²\n')
        self._write('.lock.name', 'grok:job1')
        self._write('.lock.dir', '/wt')
        slots = read_slots(str(self.jobs_dir))
        self.assertEqual(len(slots), 1)
        self.assertIsNone(slots[0]['pid'])

    def test_name_bytes_unicode_decode_error(self):
        # bytes with unicode decode error should not crash
        name_file = self.jobs_dir / '.lock.name'
        name_file.write_bytes(b'grok:goodjob\xff\xfe\n')
        self._write('.lock', '123\n')
        self._write('.lock.dir', '/wt')
        slots = read_slots(str(self.jobs_dir))
        self.assertEqual(len(slots), 1)
        self.assertEqual(slots[0]['job'], 'goodjob')  # Should get first line after decode error

    def test_dir_permission_error(self):
        # PermissionError on .dir should not crash
        dir_file = self.jobs_dir / '.lock.dir'
        dir_file.write_text('/wt')
        dir_file.chmod(0o000)
        self._write('.lock', '123\n')
        self._write('.lock.name', 'grok:job1')
        slots = read_slots(str(self.jobs_dir))
        self.assertEqual(len(slots), 1)
        self.assertIsNone(slots[0]['worktree'])  # Should be None due to PermissionError

    def test_all_slots_with_one_bad_file(self):
        # One bad file should not crash, other slots should still be returned
        self._write('.lock', '123\n')
        self._write('.lock.name', 'grok:job1')
        self._write('.lock.dir', '/wt1')
        self._write('.lock.s2', '3000000000\n')  # OverflowError
        self._write('.lock.s2.name', 'claude:job2')
        self._write('.lock.s2.dir', '/wt2')
        self._write('.lock.s3', 'not-a-number\n')
        self._write('.lock.s3.name', 'cursor:job3')
        self._write('.lock.s3.dir', '/wt3')
        slots = read_slots(str(self.jobs_dir))
        self.assertEqual(len(slots), 3)
        # Slot 1 should be good
        self.assertEqual(slots[0]['slot'], 1)
        self.assertEqual(slots[0]['pid'], 123)
        self.assertEqual(slots[0]['job'], 'job1')
        # Slot 2 should have pid None due to overflow
        self.assertEqual(slots[1]['slot'], 2)
        self.assertIsNone(slots[1]['pid'])
        self.assertEqual(slots[1]['job'], 'job2')
        # Slot 3 should have pid None due to invalid number
        self.assertEqual(slots[2]['slot'], 3)
        self.assertIsNone(slots[2]['pid'])
        self.assertEqual(slots[2]['job'], 'job3')


class TestClawLockHeld(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.lock_file = Path(self.tmpdir.name) / 'test.lock'

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_free_lock(self):
        self.lock_file.write_text('', encoding='utf-8')
        result = claw_lock_held(str(self.lock_file))
        self.assertFalse(result)

    def test_missing_lock(self):
        result = claw_lock_held(str(self.lock_file))
        self.assertIsNone(result)

    def test_held_lock(self):
        self.lock_file.write_text('', encoding='utf-8')
        # Open with LOCK_EX to hold the lock
        fd = os.open(str(self.lock_file), os.O_RDWR)
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            result = claw_lock_held(str(self.lock_file))
            self.assertTrue(result)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)


class TestRunningClawJobs(unittest.TestCase):
    def test_injected_argv_lists(self):
        cmdlines = [
            ["/usr/bin/python3", "/home/x/claw/bin/clawjob", "--name", "wb-b-fix3-nvidia", "--prompt-file", "/p"],
            ["/usr/bin/python3", "/home/x/claw/bin/clawjob", "--name=wb-c-test", "--other"],
            ["/usr/bin/other", "process", "--name", "not-a-clawjob"],
            ["/usr/bin/python3", "/home/x/claw/bin/clawjob", "--name", "bad@name!"],
            ["/usr/bin/python3", "/home/x/claw/bin/clawjob", "no-name-here"],
        ]
        jobs = running_claw_jobs(cmdlines)
        self.assertEqual(jobs, ['wb-b-fix3-nvidia', 'wb-c-test'])

    def test_empty_input(self):
        self.assertEqual(running_claw_jobs([]), [])

    def test_no_clawjob_processes(self):
        cmdlines = [
            ["/usr/bin/python3", "script.py", "--name", "foo"],
            ["/bin/bash", "--name=bar"],
        ]
        self.assertEqual(running_claw_jobs(cmdlines), [])


class TestBuilderCount(unittest.TestCase):
    def test_counts_live_paid_builders(self):
        slots = [
            {'alive': True, 'orphaned': False},
            {'alive': False, 'orphaned': True},
            {'alive': True, 'orphaned': False},
            {'alive': True, 'job': 'rev-example'},
            {'alive': True, 'job': 'job1'},
        ]
        claw_jobs = ['job1', 'job2']
        count = builder_count(slots, claw_jobs)
        self.assertEqual(count, 2)


class TestReadSlotsFixRound1(unittest.TestCase):
    """Fix round 1 regression probes: read_slots must never raise."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.jobs_dir = Path(self.tmpdir.name)

    def tearDown(self):
        self.tmpdir.cleanup()

    def _write(self, filename, content):
        (self.jobs_dir / filename).write_text(content, encoding='utf-8')

    def _good_slot1(self):
        self._write('.lock', '123\n')
        self._write('.lock.name', 'grok:okjob')
        self._write('.lock.dir', '/wt1')

    def test_bad_pid_lines_yield_none_but_slots_returned(self):
        # Overflow (os.kill), arith junk and unicode digits must not raise.
        for bad in ('3000000000', '2147483648', '9*5000', '\u00b2'):
            with self.subTest(pid_line=bad):
                self._good_slot1()
                self._write('.lock.s2', bad + '\n')
                self._write('.lock.s2.name', 'claude:job2')
                slots = read_slots(str(self.jobs_dir))
                self.assertEqual([s['slot'] for s in slots], [1, 2])
                self.assertEqual(slots[0]['pid'], 123)
                self.assertEqual(slots[0]['job'], 'okjob')
                self.assertIsNone(slots[1]['pid'])
                self.assertEqual(slots[1]['job'], 'job2')

    def test_name_bad_bytes_keep_good_slot(self):
        # b'\xff\xfe' must not lose the slot or crash.
        (self.jobs_dir / '.lock.name').write_bytes(b'grok:ok\xff\xfe\n')
        self._write('.lock', '123\n')
        self._write('.lock.dir', '/wt1')
        slots = read_slots(str(self.jobs_dir))
        self.assertEqual(len(slots), 1)
        self.assertEqual(slots[0]['builder'], 'grok')
        self.assertEqual(slots[0]['job'], 'ok')

    def test_name_and_dir_use_first_line_only(self):
        self._write('.lock', '123\n')
        self._write('.lock.name', 'grok:goodjob\nNOT_A_NAME junk\n')
        (self.jobs_dir / '.lock.dir').write_bytes(b'/ok/path\nsecond line\n')
        slots = read_slots(str(self.jobs_dir))
        self.assertEqual(len(slots), 1)
        self.assertEqual(slots[0]['job'], 'goodjob')
        self.assertEqual(slots[0]['worktree'], '/ok/path')

    def test_empty_builder_or_job_become_none(self):
        self._write('.lock', '123\n')
        self._write('.lock.name', ':onlyjob')
        self._write('.lock.s2', '456\n')
        self._write('.lock.s2.name', 'grok:')
        slots = read_slots(str(self.jobs_dir))
        self.assertIsNone(slots[0]['builder'])
        self.assertEqual(slots[0]['job'], 'onlyjob')
        self.assertEqual(slots[1]['builder'], 'grok')
        self.assertIsNone(slots[1]['job'])

    def test_pid_file_capped_at_4096_bytes(self):
        self._good_slot1()
        self._write('.lock.s2', '1' * 4100 + '\n')  # no newline within cap
        self._write('.lock.s3', '12345\n' + 'x' * 5000)
        slots = read_slots(str(self.jobs_dir))
        self.assertEqual(len(slots), 3)
        self.assertIsNone(slots[1]['pid'])  # no ValueError from huge int()
        self.assertEqual(slots[2]['pid'], 12345)

    def test_glob_permission_error_returns_empty(self):
        self._good_slot1()
        self.jobs_dir.chmod(0o000)
        try:
            slots = read_slots(str(self.jobs_dir))
        finally:
            self.jobs_dir.chmod(0o700)
        self.assertEqual(slots, [])

    def test_pid_alive_huge_pid_false(self):
        self.assertFalse(pid_alive(2 ** 40))
        self.assertFalse(pid_alive(10 ** 20))


if __name__ == '__main__':
    unittest.main()