from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile, ZipInfo

from decision_memory.official_eval import load_references
from decision_memory.sources import discover_requirements, discover_samples


class UnflaggedUnicodeName(ZipInfo):
    def _encodeFilenameFlags(self):
        return self.filename.encode('utf-8'), self.flag_bits & ~0x800


class SplitAnnotationTests(unittest.TestCase):
    @staticmethod
    def files():
        for name in ('first', 'second'):
            root = f'{name}-bundle'
            yield f'{root}/{name}/上下文/需求确认记录.md', f'User: Finish {name}.\n'
            yield f'{root}/{name}/产物/需求分析.md', f'Finish {name} before release.\n'
            yield f'{root}/评测标注/有效上下文标注.md', (f'## 一、需求 1\n'
                f'详细材料 [确认](../{name}/上下文/需求确认记录.md)。\n')
            yield f'{root}/评测标注/应被沉淀知识标注.md', (
                f'## 一、需求 1\n| K1 | Finish {name} | 需求分析 | 需求确认 | Before release |\n'
                '## 二、隐性约束\n| H1 | Signal | Use the order | 需求 1 需求确认记录 | Only the current design |\n')

    def test_unflagged_utf8_split_zip_recovers_sources_and_both_references(self):
        with TemporaryDirectory() as work:
            root = Path(work) / 'split.zip'
            with ZipFile(root, 'w') as archive:
                for name, text in self.files():
                    archive.writestr(UnflaggedUnicodeName(name), text)
                archive.writestr(UnflaggedUnicodeName('__MACOSX/评测标注/应被沉淀知识标注.md'), b'ignored')
            self.assertEqual([s.sample_id for s in discover_samples(root)], ['first-analysis', 'second-analysis'])
            reference = load_references(root)
            self.assertEqual(list(reference), ['first', 'second'])
            self.assertEqual([r['id'] for r in reference['first']['positives']], ['K1', 'H1'])
            self.assertEqual(reference['second']['positives'][0]['text'], 'Finish second')

    def test_two_annotation_folders_are_kept_for_extracted_directory(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            for name, text in self.files():
                file = root / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(text, encoding='utf-8')
            self.assertEqual(set(load_references(root)), {'first', 'second'})

    def test_directory_requirement_scan_ignores_binary_macos_metadata(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            for name, text in self.files():
                file = root / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(text, encoding='utf-8')
            sidecar = root / '__MACOSX/first-bundle/first/上下文/._需求确认记录.md'
            sidecar.parent.mkdir(parents=True)
            sidecar.write_bytes(b'\xff\x00metadata')
            samples = discover_requirements(root)
            self.assertEqual([sample.sample_id for sample in samples], ['first', 'second'])
            self.assertTrue(all('__MACOSX' not in file for sample in samples for file in sample.file_hashes))


if __name__ == '__main__':
    unittest.main()
