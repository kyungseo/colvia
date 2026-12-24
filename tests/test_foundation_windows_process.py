"""Memory-pipe protocol double: no native Windows child or model invocation."""
import queue,unittest
from colvia.codec import RecordError
from colvia.platforms.windows_process import run

class Job:
    def __init__(self,api):self.api=api;self.stopped=False;self.closed=False
    def exited(self):return self.api.mode=='complete' or self.stopped
    def active(self):return 0 if self.exited() else 1
    def code(self):return 0
    def stop(self):
        if self.api.mode=='stop-fails':raise OSError('synthetic stop failure')
        self.stopped=True;self.api.eof()
    def close(self):self.closed=True;self.api.eof()

class Pipes:
    def __init__(self,mode='complete',out=b'output',err=b''):
        self.mode=mode;self.out=out;self.err=err;self.queues={};self.input=bytearray();self.created=0;self.closed=[]
    def pipe(self):
        n=len(self.queues)*2+10;self.queues[n]=queue.Queue();return n,n+1
    def start(self,*args,**kwargs):
        self.created+=1;self.job=Job(self)
        keys=list(self.queues);self.outputs=(keys[1],keys[2])
        if self.out:self.queues[self.outputs[0]].put(self.out)
        if self.err:self.queues[self.outputs[1]].put(self.err)
        if self.mode=='complete':self.eof()
        return self.job
    def eof(self):
        for h in self.outputs:self.queues[h].put(b'')
    def read_pipe(self,h,limit):return self.queues[h].get(timeout=2)
    def write_pipe(self,h,raw):self.input.extend(raw);return len(raw)
    def close(self,h):self.closed.append(h)

class WindowsProcessTests(unittest.TestCase):
    def run_with(self,api,**kwargs):return run([r'C:\tools\git.exe','status'],cwd=r'C:\project',env={},api=api,**kwargs)
    def test_exact_bytes_input_and_ownership_close(self):
        api=Pipes(out=b'raw\0output',err=b'diagnostic');result=self.run_with(api,input_bytes=b'input\0')
        self.assertEqual(b'raw\0output',result.stdout);self.assertEqual(b'diagnostic',result.stderr)
        self.assertEqual(b'input\0',api.input);self.assertTrue(api.job.closed);self.assertFalse(api.job.stopped)
        self.assertEqual(6,len(set(api.closed)));self.assertEqual(1,api.created)
    def test_verified_child_must_wait_before_approved_stdin(self):
        from colvia.group_windows_runner import _input_ready
        nonce=b"a"*32
        executable=r"C:\verified\python.exe"
        api=Pipes(out=b"diagnostic\r\nCOLVIA-FILE-CHECK-READY "+nonce+b" 987\r\n")
        verifications=[]
        def admit(job, output):
            self.assertEqual(b"",api.input)
            def contains(pid,path):
                verifications.append((pid,path));return True
            job.contains_process=contains
            return _input_ready(job,output,nonce,executable)
        self.run_with(api,input_bytes=b"approved",admit_input=admit)
        self.assertEqual([(987,executable)],verifications)
        self.assertEqual(b"approved",api.input)

    def test_no_approved_stdin_on_missing_or_unowned_handshake(self):
        from colvia.group_windows_runner import _input_ready
        nonce=b"b"*32
        cases=((b"launcher status only", "windows-child-input-not-admitted"),
               (b"COLVIA-FILE-CHECK-READY "+nonce+b" 987\n","group-check-runtime-process-unowned"))
        for output,code in cases:
            with self.subTest(code=code):
                api=Pipes(out=output)
                def admit(job, received):
                    job.contains_process=lambda pid,executable: False
                    return _input_ready(job,received,nonce,r"C:\verified\python.exe")
                with self.assertRaisesRegex(RecordError,code):
                    self.run_with(api,input_bytes=b"approved",admit_input=admit)
                self.assertEqual(b"",api.input)
                self.assertTrue(api.job.closed)

    def test_empty_job_still_drains_stdout_and_stderr_to_eof(self):
        class StaggeredPipes(Pipes):
            def start(self, *args, **kwargs):
                job = super().start(*args, **kwargs)
                self.stderr_worker_closed = False
                return job

            def eof(self):
                self.queues[self.outputs[0]].put(b'')
                self.queues[self.outputs[1]].put(b'late stderr')
                self.queues[self.outputs[1]].put(b'')

            def close(self, handle):
                if handle==self.outputs[1]:
                    self.stderr_worker_closed = True
                super().close(handle)

        api = StaggeredPipes(out=b'out', err=b'first ')
        result = self.run_with(api, output_limit=len(b'outfirst late stderr'))
        self.assertEqual((b'out', b'first late stderr'), (result.stdout, result.stderr))
        self.assertTrue(api.stderr_worker_closed)
        self.assertFalse(api.job.stopped)

    def test_combined_output_budget_failure_never_becomes_success(self):
        api=Pipes(out=b'x'*8,err=b'y'*8)
        with self.assertRaisesRegex(RecordError,'process-output-limit'):self.run_with(api,output_limit=10)
        self.assertTrue(api.job.closed);self.assertEqual(1,api.created)
    def test_deadline_closes_owned_job_and_unblocks_pipes(self):
        api=Pipes(mode='running',out=b'')
        with self.assertRaisesRegex(RecordError,'process-timeout'):self.run_with(api,seconds=.01)
        self.assertTrue(api.job.stopped);self.assertTrue(api.job.closed)
    def test_only_protected_mxc_can_observe_three_minutes_inside_a_bounded_job(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from colvia.platforms import windows_process

        api = Pipes()
        with self.assertRaisesRegex(RecordError,'invalid-process-budget'):
            self.run_with(api,seconds=190)
        with self.assertRaisesRegex(RecordError,'invalid-process-budget'):
            self.run_with(api,seconds=216,protected_mxc=True)
        self.assertEqual(api.created,0)

        class SimulatedClock:
            now = 0
            def monotonic(self):
                self.now += 3
                return self.now

        class LongCheck(Pipes):
            def __init__(self):
                super().__init__(mode='running',out=b'')
                self.clock = SimulatedClock()

            def start(self, *args, **kwargs):
                job = super().start(*args, **kwargs)
                original_exited = job.exited
                def exited():
                    if self.mode == 'running' and self.clock.now >= 181:
                        self.mode = 'complete'
                        self.eof()
                    return original_exited()
                job.exited = exited
                return job

        api = LongCheck()
        with patch.object(windows_process, 'time', SimpleNamespace(
                monotonic=api.clock.monotonic, sleep=lambda _:None)):
            result = self.run_with(api,seconds=190,protected_mxc=True)
        self.assertEqual(result.code,0)
        self.assertGreaterEqual(api.clock.now,181)
        self.assertTrue(api.job.closed)
        self.assertFalse(api.job.stopped)


    def test_provider_progress_crosses_old_cutoff_with_bounded_output(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        import threading

        from colvia.platforms import windows_process
        from colvia.platforms.windows_group_workers import CodexProgress

        class TimedPipes(Pipes):
            def __init__(self, frames, finish):
                super().__init__(mode='running', out=b'')
                self.frames = frames
                self.finish = finish
                self.now = 0
                self.seen = threading.Event()

            def start(self, *args, **kwargs):
                job = super().start(*args, **kwargs)
                def exited():
                    if job.stopped or self.now >= self.finish:
                        return True
                    self.now += 30
                    if self.now in self.frames:
                        self.seen.clear()
                        self.queues[self.outputs[0]].put(self.frames[self.now])
                        if not self.seen.wait(.1):
                            return False
                    if self.now >= self.finish:
                        self.eof()
                        return True
                    return False
                job.exited = exited
                return job

        class FastEvent(threading.Event):
            def wait(self, timeout=None):
                return super().wait(.0001 if timeout == .05 else timeout)

        def event(index):
            return ('{"type":"item.completed","item":{"type":"file_change","id":"item-%d"}}\n' % index).encode()
        fresh = {s:event(s) for s in range(30, 601, 30)}
        terminal = dict(fresh)
        terminal[270] = b'{"type":"turn.completed"}\n'
        for frames, finish, cancel, output_limit, failure in (
            (fresh, 600, False, 16384, None),
            ({30:event(1), 60:event(1)}, 14_400, False, 16384, None),
            (fresh, 999, True, 16384, 'process-cancelled'),
            ({}, 1800, False, 16384, None),
            # A completed turn can still drain informational output. A
            # subsequent file change is a new effect and must stop the Job.
            (dict((n, value if n <= 270 else b'{"type":"info","level":"info","message":"done"}\n')
                  for n, value in terminal.items()), 999, False, 16384, None),
            (terminal, 999, False, 16384, 'group-worker-turn-incomplete'),
            (fresh, 999, False, 1024, 'process-output-limit'),
        ):
            with self.subTest(failure=failure, finish=finish):
                api = TimedPipes(frames, finish)
                progress = CodexProgress()

                def observe(chunk):
                    result = progress(chunk)
                    api.seen.set()
                    return result

                with (patch.object(windows_process, 'time', SimpleNamespace(monotonic=lambda: api.now)),
                      patch.object(windows_process.threading, 'Event', FastEvent)):
                    options = dict(cwd=r'C:\project', env={}, api=api, input_bytes=b'', progress=observe,
                                   output_limit=output_limit, cancelled=lambda:cancel and api.now>=300)
                    if failure is None:
                        self.assertEqual(windows_process.run_provider(['synthetic'],**options).code,0)
                        self.assertGreaterEqual(api.now,finish)
                    else:
                        with self.assertRaisesRegex(RecordError,failure):
                            windows_process.run_provider(['synthetic'],**options)
                        self.assertTrue(api.job.stopped)
                self.assertTrue(api.job.closed)

    def test_provider_confirms_end_before_reaping_children_or_closed_output(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from colvia.platforms import windows_process

        for root_exited, code in ((True,'windows-provider-shutdown-timeout'),
                                  (False,'windows-provider-output-closed')):
            api = Pipes(mode='running',out=b'')
            with self.subTest(code=code):
                start = api.start
                ticks = iter(range(1000))

                def start_with_active_peer(*args, **kwargs):
                    child = start(*args, **kwargs)
                    child.active = lambda: 0 if child.stopped else 1
                    child.exited = lambda: root_exited or child.stopped
                    if not root_exited:
                        api.eof()
                    return child

                api.start = start_with_active_peer
                with (patch.object(windows_process,'time',SimpleNamespace(monotonic=lambda:next(ticks))),
                      self.assertRaisesRegex(RecordError,code)):
                    windows_process.run_provider(['synthetic'],cwd='.',env={},api=api,input_bytes=b'',
                                                 output_limit=1024,progress=lambda _:False,
                                                 cancelled=lambda:False)
                self.assertTrue(api.job.stopped and api.job.closed)

    def test_stop_failure_is_unknown_not_absent(self):
        api=Pipes(mode='stop-fails',out=b'')
        with self.assertRaisesRegex(RecordError,'closure-unknown'):self.run_with(api,seconds=.01)
        self.assertTrue(api.job.closed);self.assertEqual(1,api.created)

if __name__=='__main__':unittest.main()
