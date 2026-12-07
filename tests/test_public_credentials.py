import tempfile
from pathlib import Path
import unittest
from scripts.check_public_credentials import assert_clean


class CredentialTests(unittest.TestCase):
    def test_credential_identifier_blocks_publication_without_echoing_value(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'config.js'
            value='LT'+'AI'+'x'*20
            path.write_text('var key="'+value+'";')
            with self.assertRaises(ValueError) as error:assert_clean([path])
            self.assertNotIn(value,str(error.exception))

    def test_secret_without_identifier_also_blocks_and_links_are_allowed(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'assets.json'
            secret=b'not-a-real-secret-for-this-test'
            path.write_bytes(secret)
            with self.assertRaises(ValueError):assert_clean([path],[secret])
            path.write_text('{"href":"https://viaim-design.oss-ap-southeast-1.aliyuncs.com/vision-lib/assets/a/file.png"}')
            self.assertEqual(assert_clean([path],[secret]),1)

    def test_credential_csv_filename_is_rejected_even_if_empty(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'AccessKey.csv';path.touch()
            with self.assertRaises(ValueError):assert_clean([path])
