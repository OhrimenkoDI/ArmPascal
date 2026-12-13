"""Only separately pinned EDF sources, with no writes to the private snapshots."""
import hashlib
import json
from pathlib import Path
import unittest

from compat.fixes import prepare_fixed_sources, plan_fixes
from compat.preprocessor import preprocess
from compat.project import read_source
from compat.frontend import tokenize
from compat.roket_sd_idma import FIX, EDF_FIX, TARGET, apply_project, buffer_edits, plan


ROOT=Path(__file__).resolve().parents[1]
SNAPSHOTS=(
    ('build/h743-full-checkpoint/RoketPas/source-verified',
     'f1c115063dd76a4e07a71899ce8baf7cb1bc98ba8119cea4df8987bb74fbbc41',35200),
    ('build/roket-1511/source',
     'e853571482320aef4855f37433f387f0ba5dc2b0e458aecd0cee4a12a3e2cae1',51200),
)
SCALE='roket-edf-scale-literals'
FIXES=(EDF_FIX,SCALE,FIX)
FILES=('SDCard/uEDFLog.mpas','SDCard/uEDFChannelsConfig.mpas','SDCard/uSDCard.mpas')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tokens(source):
    return [t for t in tokenize(source,'Probe.mpas') if t.kind not in ('comment','space')]


class RevisionGuards(unittest.TestCase):
    def test_denies_unknown_revision(self):
        from unittest.mock import Mock
        for fix,name in zip(FIXES,FILES):
            with self.subTest(fix=fix),self.assertRaisesRegex(ValueError,'FIX001'):
                plan_fixes([],[],[fix])
            source=Mock(stem=Path(name).stem)
            source.read_bytes.return_value=b'unknown revision'
            with self.subTest(fix=fix),self.assertRaisesRegex(ValueError,'FIX001'):
                plan_fixes([source],['unknown revision'],[fix])

    def test_wrong_target(self):
        with self.assertRaisesRegex(ValueError,'FIX001'):
            apply_project([],[],[dict(id=EDF_FIX)],'STM32F401RC')

    def test_template_and_reference_count(self):
        src="""EDF_Record_Buffer_Addr=0x24000200;
EDFRecordBuffers:^TEDFRecordBufferRing;
EDFRecordBuffers:=EDF_Record_Buffer_Addr;
EDFRecordBuffers^[0]:=EDFRecordBuffers^[1];
EDFRecordBuffers^[2]:=0;"""
        self.assertEqual(len(buffer_edits(tokens(src),EDF_FIX)),6)
        for bad in (src+' EDFRecordBuffers:=nil;',src.replace('24000200','24000220'),
                    src.replace('^[2]','[2]'),src+' X:=EDF_Record_Buffer_Addr;'):
            with self.assertRaisesRegex(ValueError,'FIX001'):
                buffer_edits(tokens(bad),EDF_FIX)


@unittest.skipUnless(all((ROOT/folder/'corpus-manifest.json').is_file() for folder,_,_ in SNAPSHOTS),
                     'Requires retained private snapshots')
class RevisionImport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs=[]
        for folder,digest,width in SNAPSHOTS:
            base=ROOT/folder
            manifest=base/'corpus-manifest.json'
            if sha(manifest)!=digest:
                raise ValueError('Snapshot identity changed')
            indexed={r['path']:r['sha256'] for r in json.loads(manifest.read_bytes())['files']}
            paths=[base/name for name in FILES]
            for name,path in zip(FILES,paths):
                if not path.resolve().is_relative_to(base.resolve()) or sha(path)!=indexed[name]:
                    raise ValueError('Changed snapshot input: '+name)
            cls.inputs.append((paths,[read_source(p)[0] for p in paths],width))

    def test_actual_digests_and_mapped_edits(self):
        for paths,src,width in self.inputs:
            with self.subTest(width=width):
                early,rest,rows=prepare_fixed_sources(paths,src,FIXES)
                self.assertEqual(rest,{})
                self.assertEqual({r['id']:(r['source'],r['sha256']) for r in rows},
                                 {fix:(str(p),sha(p)) for fix,p in zip(FIXES,paths)})
                self.assertEqual(early[0],src[0])
                self.assertEqual(early[2],src[2])
                self.assertEqual(src[1].count("'1000000.0'"),11)
                self.assertEqual(early[1],src[1].replace("'1000000.0'","'1000000'  "))
                prepared=[preprocess(text,str(path)) for path,text in zip(paths,early)]
                result=apply_project(prepared,paths,rows,TARGET)
                self.assertEqual(result[1],prepared[1])
                keys=[t.text.lower() for t in tokens(result[0][0])]
                self.assertIn(f'tedfrecordbuffer = array [ 0 .. {width-1} ] of byte ;',' '.join(keys))
                self.assertIn('tedfrecordbufferring = array [ 0 .. 3 ] of tedfrecordbuffer ;',' '.join(keys))
                self.assertEqual(keys.count('edfrecordstorage'),4)
                self.assertNotIn('edfrecordbuffers',keys)
                self.assertNotIn('edf_record_buffer_addr',keys)
                self.assertEqual(result[2][0].count('SDIDMAStorage'),7)

    def test_mismatched_text_and_duplicate(self):
        for paths,src,width in self.inputs:
            for fix,path,text in zip(FIXES,paths,src):
                for owners,sources in (([path],[text+' ']),([path,path],[text,text]),([path],[])):
                    with self.subTest(fix=fix,width=width),self.assertRaisesRegex(ValueError,'FIX001'):
                        plan_fixes(owners,sources,[fix])

    def test_external_address_and_bad_target(self):
        for paths,src,_ in self.inputs:
            foreign=Path('Reference.mpas')
            with self.assertRaisesRegex(ValueError,'referenced from Reference'):
                plan([paths[0],foreign],[src[0],'X:=EdF_ReCord_BufFer_Addr;'],EDF_FIX)
            entry=plan([paths[0]],[src[0]],EDF_FIX)
            with self.assertRaisesRegex(ValueError,'FIX001'):
                apply_project([],[],[entry],'STM32F401RC')


if __name__=='__main__':
    unittest.main()
