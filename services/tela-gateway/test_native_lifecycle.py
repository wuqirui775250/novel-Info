import importlib.util
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
from unittest import mock

spec=importlib.util.spec_from_file_location('native_lifecycle',Path(__file__).with_name('native_lifecycle.py'))
native=importlib.util.module_from_spec(spec)
spec.loader.exec_module(native)

class NativeLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.binary=self.root/'fake-native'
        self.binary.write_text('test fixture; never executed')
        self.binary.chmod(0o755)
        self.model=self.root/'checkpoint.safetensors'
        self.model.write_bytes(b'test fixture')
        native._last_attempt=0

    def test_existing_listener_is_reused_without_spawn(self):
        with mock.patch.object(native,'_is_listening',return_value=True), mock.patch.object(native.subprocess,'Popen') as popen:
            self.assertIsNone(native.ensure_native_running(self.root,self.binary,self.model))
            popen.assert_not_called()

    def test_parallel_start_attempts_spawn_exactly_once(self):
        state={'up':False}
        process=mock.Mock(pid=987654321)
        process.poll.return_value=None
        def spawn(*args,**kwargs):
            state['up']=True
            return process
        with mock.patch.object(native,'_is_listening',side_effect=lambda:state['up']), mock.patch.object(native.time,'monotonic',return_value=100), mock.patch.object(native.subprocess,'Popen',side_effect=spawn) as popen:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results=list(pool.map(lambda _:native.ensure_native_running(self.root,self.binary,self.model),range(2)))
            self.assertEqual(sum(item is process for item in results),1)
            self.assertEqual(popen.call_count,1)
            self.assertIn('serve',popen.call_args.args[0])
            self.assertEqual((self.root/'tela-native.pid').read_text(),'987654321')

    def test_dead_process_restarts_only_after_backoff(self):
        state={'up':False}
        process=mock.Mock(pid=987654321)
        process.poll.return_value=None
        def spawn(*args,**kwargs):
            state['up']=True
            return process
        with mock.patch.object(native,'_is_listening',side_effect=lambda:state['up']), mock.patch.object(native.time,'monotonic') as clock, mock.patch.object(native.subprocess,'Popen',side_effect=spawn) as popen:
            clock.return_value=100
            native.ensure_native_running(self.root,self.binary,self.model)
            state['up']=False
            clock.return_value=110
            self.assertIsNone(native.ensure_native_running(self.root,self.binary,self.model))
            self.assertEqual(popen.call_count,1)
            clock.return_value=131
            native.ensure_native_running(self.root,self.binary,self.model)
            self.assertEqual(popen.call_count,2)

    def test_missing_checkpoint_does_not_spawn(self):
        self.model.unlink()
        with mock.patch.object(native,'_is_listening',return_value=False), mock.patch.object(native.time,'monotonic',return_value=100), mock.patch.object(native.subprocess,'Popen') as popen:
            with self.assertRaisesRegex(RuntimeError,'checkpoint'):
                native.ensure_native_running(self.root,self.binary,self.model)
            popen.assert_not_called()

if __name__=='__main__':
    unittest.main()
