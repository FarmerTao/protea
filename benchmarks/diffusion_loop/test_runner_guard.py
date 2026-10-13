import tempfile
import unittest
from pathlib import Path
from run import execute,checked_json

class RunnerGuard(unittest.IsolatedAsyncioTestCase):
    async def test_draft_cannot_start(self):
        with self.assertRaisesRegex(RuntimeError,'Draft'):
            await execute({'status':'draft'},Path('/not/read/config'))
    def test_changed_asset_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'history.json';p.write_text('[]')
            with self.assertRaisesRegex(RuntimeError,'asset changed'):
                checked_json({'path':str(p),'sha256':'0'*64})

if __name__=='__main__':unittest.main()
