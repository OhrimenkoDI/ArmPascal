import hashlib,json,tempfile,unittest
from pathlib import Path
import apc
from refresh_interrupt_regressions import canonical_report


class ReportNormalizationTests(unittest.TestCase):
    def test_lf_and_dependent_fingerprint_preserve_data(self):
        with tempfile.TemporaryDirectory(dir=apc.ROOT/'build',prefix='irq-report-') as name:
            root=Path(name);parent=root/'parent.json';child=root/'child.json'
            parent.write_bytes(b'{\r\n  "values": [1, 2, 3]\r\n}\r\n')
            old=hashlib.sha256(parent.read_bytes()).hexdigest()
            original={'inputSha256':old,'nested':[{'sha':old}],'values':[0,4294967295],'text':'unmodified'}
            child.write_bytes((json.dumps(original)+'\r\n').encode())
            mapping={};data,note=canonical_report(parent,mapping)
            self.assertEqual(data,{'values':[1,2,3]});self.assertNotIn(b'\r',parent.read_bytes())
            data,note=canonical_report(child,mapping)
            new=hashlib.sha256(parent.read_bytes()).hexdigest()
            self.assertEqual(data,{**original,'inputSha256':new,'nested':[{'sha':new}]})
            self.assertEqual(note['fingerprintsUpdated'],2)

    def test_already_canonical_is_stable(self):
        with tempfile.TemporaryDirectory(dir=apc.ROOT/'build',prefix='irq-report-') as name:
            p=Path(name)/'report.json';raw=b'{"status":"passed","values":[3,2,1]}\n';p.write_bytes(raw)
            data,note=canonical_report(p,{})
            self.assertEqual(p.read_bytes(),raw);self.assertEqual(note['beforeSha256'],note['afterSha256'])


if __name__=='__main__':unittest.main()
