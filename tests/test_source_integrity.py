"""Archived evidence bytes survive Git clean/check-out filters on Windows and Linux."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from django.test import SimpleTestCase

ROOT=Path(__file__).resolve().parents[1]
EXCLUDED='Web-pages/T04_informative-reference-catalogue_e19642.html'


class SourceIntegrityTests(SimpleTestCase):
    def test_originals_match_existing_manifest_without_rehashing_or_redaction(self):
        manifest=json.loads((ROOT/'research/library/sources.json').read_text(encoding='utf-8-sig'))
        for row in manifest.values():
            if row.get('error') or not row.get('file') or not row.get('sha256'): continue
            path=ROOT/'research/library'/row['file']
            if row['file']==EXCLUDED and not path.exists(): continue
            with self.subTest(file=row['file']):
                self.assertTrue(path.is_file())
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),row['sha256'])

    @unittest.skipUnless(shutil.which('git'),'Git required for filter/checkout regression')
    def test_git_preserves_mixed_line_endings_with_windows_and_linux_checkout_modes(self):
        original=b'<html>\r\noriginal bytes\nno newline conversion\r\n</html>\n'
        with tempfile.TemporaryDirectory(prefix='compliaid-source-integrity-') as tmp:
            root=Path(tmp)/'repo'; root.mkdir()
            def git(*args):
                return subprocess.run(['git','-C',str(root),*args],capture_output=True,check=True).stdout
            git('init','-q'); git('config','core.autocrlf','true')
            (root/'.gitattributes').write_bytes((ROOT/'.gitattributes').read_bytes())
            path='research/library/Web-pages/fictional-original.html'
            (root/path).parent.mkdir(parents=True); (root/path).write_bytes(original)
            git('add','--','.gitattributes',path)
            self.assertEqual(git('show',':'+path),original)
            for mode in ('true','false'):
                export=Path(tmp)/('checkout-'+mode); export.mkdir()
                git('-c','core.autocrlf='+mode,'checkout-index','--prefix='+export.as_posix()+'/','--',path)
                self.assertEqual((export/path).read_bytes(),original)

    @unittest.skipUnless(shutil.which('git'),'Git required for exclusion policy regression')
    def test_token_bearing_original_remains_excluded(self):
        if not (ROOT/'.git').exists(): self.skipTest('No repository metadata in source export')
        path='research/library/'+EXCLUDED
        base=['git','-c','safe.directory='+ROOT.as_posix(),'-C',str(ROOT)]
        self.assertEqual(subprocess.run([*base,'check-ignore','--quiet','--',path]).returncode,0)
        self.assertNotEqual(subprocess.run([*base,'ls-files','--error-unmatch','--',path],capture_output=True).returncode,0)
