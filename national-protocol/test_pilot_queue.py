"""Check that failed input and a remote owner prevent dispatch."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pilot_queue import available
from protocol import HERE, digest


class QueueTests(unittest.TestCase):
    def test_gate_and_state_owner(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            data, queue=root/"data",root/"queue"
            queue.mkdir()
            seal=digest(HERE/"release.json")
            (queue/"explorer-replay.json").write_text(json.dumps(dict(valid_continuation=True,
                platform="Linux-x86_64",release_sha256=seal)))
            (queue/"explorer-timing.json").write_text(json.dumps(dict(host="Linux-x86_64",
                release_at_start_sha256=seal,steps_timed=3000,phases={"proposal_and_feasibility":[12,12]})))
            (queue/"AL.owner").write_text("mac\n")
            for state in ("TX","AL","RI"):
                (data/state).mkdir(parents=True)
                (data/state/"controls.json").write_text("{}")
            def gate(cmd,**kw):
                return subprocess.CompletedProcess(cmd,0 if "RI" in cmd else 1,stderr="invalid votes")
            with patch("pilot_queue.platform.system",return_value="Linux"), patch("pilot_queue.platform.machine",return_value="x86_64"), \
                 patch.dict("os.environ",SLURM_JOB_ID="fixture",SLURM_CPUS_PER_TASK="2"), \
                 patch("pilot_queue.subprocess.run",side_effect=gate),patch("pilot_queue.dispatch",return_value=False) as run:
                available(data,root/"runs",queue,2,root,"explorer")
            self.assertEqual([call.args[0] for call in run.call_args_list],["RI"])
            self.assertEqual((queue/"RI.owner").read_text().strip(),"explorer")
            self.assertFalse((queue/"TX.owner").exists())
            self.assertTrue((queue/"TX.gate-error").is_file())
            self.assertEqual((queue/"AL.owner").read_text().strip(),"mac")
