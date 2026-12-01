import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.analysis import package_geographic_freeze as package
from src.chain.checkpoint_integrity import file_sha256


class GeographicFreezePackageTest(unittest.TestCase):
    def test_checkpoint_paths_follow_the_platform_transition(self):
        with TemporaryDirectory() as temporary, patch.object(package, "ROOT", Path(temporary)):
            root = Path(temporary)
            definition = {"prefix": "demo", "epsilon": .001, "seeds": [17], "steps": 300}
            provenance = {"source": "target platform"}
            receipt = root / "receipt.json"
            receipt.write_text(json.dumps({"chains": [
                {"seed": 17, "first_new_segment_step": 200, "last_source_step": 199,
                 "assignment_and_rng_preserved": True, "target_provenance": provenance}
            ]}))
            wave = {
                "original_experiments": {"demo": {"input_dir": "source/ensembles"}},
                "experiments": {"demo": {"input_dir": "target/ensembles",
                                         "expected_checkpoint_provenance": {"17": provenance},
                                         "platform_transitions": [{"path": "receipt.json",
                                                                   "sha256": file_sha256(receipt)}]}},
            }
            expected = {"receipt.json"}
            for history, step in (("source", 100), ("target", 200), ("target", 300)):
                directory = root / history / "checkpoints"
                directory.mkdir(parents=True, exist_ok=True)
                checkpoint = package.checkpoint_path(directory, definition, 17, step)
                checkpoint.write_bytes(str(step).encode())
                expected.add(str(checkpoint.relative_to(root)))
            checksums = {}
            package.pin_checkpoints({"demo": definition}, wave, checksums)
            self.assertEqual(checksums.keys(), expected)
