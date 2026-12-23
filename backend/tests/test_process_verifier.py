"""Whether an app is running, read without starting any helper program."""
import os
import unittest
from unittest.mock import patch

from app.tools.process_verifier import verify_os_process


class ProcessVerifierTests(unittest.TestCase):
    def test_works_when_no_program_can_be_started(self):
        # The installed app's stderr handle can go stale, which made every tasklist call fail.
        import psutil
        name = psutil.Process(os.getpid()).name()
        with patch("subprocess.Popen", side_effect=OSError(6, "The handle is invalid")):
            self.assertTrue(verify_os_process(name)[0])
            self.assertEqual(verify_os_process("anything", pid=os.getpid(), pid_only=True)[:2], (True, os.getpid()))
            running, _, _, error = verify_os_process("no_such_app_12345")
        self.assertFalse(running)
        self.assertIn("was not found", error)


if __name__ == "__main__":
    unittest.main()
