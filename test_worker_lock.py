import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from worker_lock import acquire,ENV

class WorkerLockTests(unittest.TestCase):
    def test_child_can_use_lease_but_second_runner_cannot(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'worker.lock'
            owner=acquire(path)
            try:
                code='from worker_lock import acquire; import sys; h=acquire(sys.argv[1],allow_parent=sys.argv[2]=="yes"); print(bool(h)); h.close() if h else None'
                def child(allow,token):
                    return subprocess.check_output([sys.executable,'-c',code,str(path),allow],env={**os.environ,ENV:token},text=True,cwd=Path(__file__).parent).strip()
                self.assertEqual(child('yes',owner.token),'True')
                self.assertEqual(child('yes','wrong-token'),'False')
                self.assertEqual(child('no',owner.token),'False')
                self.assertIsNone(acquire(path))
            finally: owner.close()
            replacement=acquire(path)
            self.assertIsNotNone(replacement)
            replacement.close()

if __name__=='__main__':unittest.main()
