"""Unit tests for env_file.load_env_file.

Run: python -m unittest discover -s tests -v
"""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from env_file import load_env_file, set_env_value  # noqa: E402


class LoadEnvFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.path = os.path.join(self.tmp, "bot.env")

    def write(self, content: str) -> None:
        with open(self.path, "w") as f:
            f.write(content)

    def test_load_env_file_rules(self):
        self.write(
            "\n# COMMENTED=1\nNO_EQUALS\n  SPACED  =  value  \nURL=http://x?a=b\nEMPTY=\n"
        )
        with mock.patch.dict(os.environ, {}, clear=True):
            load_env_file(self.path)
            self.assertEqual(os.environ["SPACED"], "value")
            self.assertEqual(os.environ["URL"], "http://x?a=b")
            self.assertEqual(os.environ["EMPTY"], "")
            self.assertNotIn("COMMENTED", os.environ)
            self.assertNotIn("NO_EQUALS", os.environ)

    def test_existing_variable_is_not_overwritten(self):
        self.write("KEY=new\n")
        with mock.patch.dict(os.environ, {"KEY": "old"}, clear=True):
            load_env_file(self.path)
            self.assertEqual(os.environ["KEY"], "old")

    def test_missing_file_does_nothing(self):
        with mock.patch.dict(os.environ, {"A": "1"}, clear=True):
            load_env_file(os.path.join(self.tmp, "missing.env"))
            self.assertEqual(dict(os.environ), {"A": "1"})


class SetEnvValueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.path = os.path.join(self.tmp, "bot.env")

    def write(self, content: str) -> None:
        with open(self.path, "w") as f:
            f.write(content)
        os.chmod(self.path, 0o600)

    def read(self) -> str:
        with open(self.path) as f:
            return f.read()

    def test_replaces_only_the_key_line(self):
        self.write("# LINKEDIN_LI_AT=commented\nTOKEN=abc\nLINKEDIN_LI_AT=old\nOTHER=1")
        set_env_value(self.path, "LINKEDIN_LI_AT", "new")
        self.assertEqual(self.read(), "# LINKEDIN_LI_AT=commented\nTOKEN=abc\nLINKEDIN_LI_AT=new\nOTHER=1\n")

    def test_appends_a_missing_key(self):
        self.write("TOKEN=abc\n")
        set_env_value(self.path, "LINKEDIN_LI_AT", "new")
        self.assertEqual(self.read(), "TOKEN=abc\nLINKEDIN_LI_AT=new\n")

    def test_similar_key_is_not_replaced(self):
        self.write("LINKEDIN_LI_AT_OLD=x\n")
        set_env_value(self.path, "LINKEDIN_LI_AT", "new")
        self.assertEqual(self.read(), "LINKEDIN_LI_AT_OLD=x\nLINKEDIN_LI_AT=new\n")

    def test_keeps_permissions_and_leaves_no_temporary_file(self):
        self.write("LINKEDIN_LI_AT=old\n")
        set_env_value(self.path, "LINKEDIN_LI_AT", "new")
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        self.assertEqual(os.listdir(self.tmp), ["bot.env"])

    def test_value_round_trips_through_load_env_file(self):
        self.write("LINKEDIN_LI_AT=old\n")
        set_env_value(self.path, "LINKEDIN_LI_AT", "AQE=abc==")
        with mock.patch.dict(os.environ, {}, clear=True):
            load_env_file(self.path)
            self.assertEqual(os.environ["LINKEDIN_LI_AT"], "AQE=abc==")

    def test_missing_file_raises(self):
        with self.assertRaises(OSError):
            set_env_value(os.path.join(self.tmp, "missing.env"), "KEY", "v")


if __name__ == "__main__":
    unittest.main()
