import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('validate_public', Path(__file__).resolve().parents[1] / 'scripts/validate_public.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PublicEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.catalog = {'sources': [{'source_id': 'S1', 'title': 'Source', 'page_count': 10, 'public_fulltext': False, 'excluded_from_knowledge_pages': [10]}]}
        self.entry = {'entry_id': 'e1', 'status': 'published', 'verification_status': 'reviewed', 'citations': [{'source_id': 'S1', 'physical_page': 2}]}

    def test_valid_evidence(self):
        self.assertEqual([], module.validate(self.catalog, {'entries': [self.entry]}))

    def test_reject_unreviewed_public_entry(self):
        self.entry['verification_status'] = 'pending_review'
        self.assertTrue(module.validate(self.catalog, {'entries': [self.entry]}))

    def test_reject_missing_or_metadata_page(self):
        for page in (0, 11, 10):
            self.entry['citations'][0]['physical_page'] = page
            self.assertTrue(module.validate(self.catalog, {'entries': [self.entry]}))

    def test_reject_private_source_metadata(self):
        self.catalog['sources'][0]['drive_file_id'] = 'private'
        self.assertTrue(module.validate(self.catalog, {'entries': []}))


if __name__ == '__main__':
    unittest.main()
