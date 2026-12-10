import importlib.util
from pathlib import Path
import unittest
from unittest import mock

spec=importlib.util.spec_from_file_location('tela_startup',Path(__file__).with_name('start-tela-web.py'))
startup=importlib.util.module_from_spec(spec)
spec.loader.exec_module(startup)

class ListenerScanTests(unittest.TestCase):
    def test_socket_disappearing_during_scan_is_treated_as_stopped(self):
        with mock.patch.object(startup,'listener_targets',side_effect=[{'socket:[1]'},set()]), mock.patch.object(startup,'Path') as path:
            path.return_value.iterdir.return_value=[]
            self.assertEqual(startup.listeners(8188),{})

    def test_unidentified_live_socket_is_not_ignored(self):
        with mock.patch.object(startup,'listener_targets',return_value={'socket:[1]'}), mock.patch.object(startup,'Path') as path:
            path.return_value.iterdir.return_value=[]
            with self.assertRaisesRegex(RuntimeError,'identify'):
                startup.listeners(8188)

if __name__=='__main__':
    unittest.main()
