"""Cache, security policy, immutable revision and failure tests."""
from pathlib import Path
import tempfile, unittest
from test_core import core
from pdf_underline_cards.html_render import (
    LocalResourcePolicy, prepare_html, document_state_key, file_digest, is_html
)

class TestHTML(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.source=self.root/"exam.HTML"
        self.source.write_text("<h1>question 1</h1>",encoding="utf-8")
        self.css=self.root/"theme.css";self.css.write_text("body{color:blue}")
        self.missing=self.root/"missing.png"
        self.cache=self.root/"cache";self.calls=0;self.logs=[]
    def tearDown(self):self.tmp.cleanup()
    def renderer(self,source,destination,log):
        self.calls+=1
        # Snapshot identity reflects current source and dependencies, as a real
        # PDF renderer would. Content is a test double, not a valid PDF page.
        dependencies={str(self.css):file_digest(self.css),str(self.missing):file_digest(self.missing)}
        destination.write_bytes(b"%PDF-1.4\n"+source.read_bytes()+str(dependencies).encode())
        return dependencies,["https:example.invalid"]
    def prepare(self):return prepare_html(self.source,self.cache,self.logs.append,self.renderer)
    def test_cache_and_versions(self):
        p,a,info=self.prepare()
        self.assertFalse(info["cache_hit"]);self.assertEqual(self.calls,1)
        self.assertEqual(info["missing"],[str(self.missing)])
        self.assertEqual(self.prepare()[1],a);self.assertEqual(self.calls,1)
        self.source.write_text("<h1>question 2</h1>",encoding="utf-8")
        p2,b,info=self.prepare();self.assertNotEqual(a,b);self.assertTrue(p.is_file())
        self.assertNotEqual(document_state_key(self.source,a),document_state_key(self.source,b))
        self.source.write_text("<h1>question 1</h1>",encoding="utf-8")
        self.assertEqual(self.prepare()[1],a);self.assertEqual(self.calls,2)
        self.css.write_text("body{color:red}")
        self.assertNotEqual(self.prepare()[1],a);self.assertEqual(self.calls,3)
        self.missing.write_bytes(b"asset")
        info=self.prepare()[2];self.assertEqual(info["missing"],[]);self.assertEqual(self.calls,4)
    def test_source_and_dependency_race(self):
        def changed(source,destination,log):
            result=self.renderer(source,destination,log)
            self.css.write_text("changed during print")
            return result
        with self.assertRaisesRegex(RuntimeError,"변환 중 변경"):prepare_html(self.source,self.cache,self.logs.append,changed)
        self.assertEqual(list((self.cache/"html_snapshots").glob("*.pdf")),[])
    def test_corrupted_pdf_rebuilt(self):
        p,a,_=self.prepare();p.write_bytes(b"broken")
        p2,b,info=self.prepare()
        self.assertEqual(a,b);self.assertFalse(info["cache_hit"]);self.assertEqual(file_digest(p2),b)
    def test_security_policy(self):
        policy=LocalResourcePolicy(self.source)
        self.assertTrue(policy.permit("file",str(self.source)))
        self.assertTrue(policy.permit("file",str(self.css)))
        self.assertTrue(policy.permit("file",str(self.missing)))
        self.assertFalse(policy.permit("file",str(self.root/"local.txt")))
        self.assertFalse(policy.permit("file",str(self.root/"../outside.png")))
        self.assertFalse(policy.permit("file",str(self.css),"remote-host"))
        self.assertFalse(policy.permit("https",host="example.invalid"))
        self.assertFalse(policy.permit("data",display="data:text/html,<script>"))
        self.assertTrue(policy.permit("data",display="data:image/png;base64,abc"))
        self.assertTrue(policy.permit("about",display="about:blank"))
        deps,blocked,errors=policy.report()
        self.assertEqual(set(deps),{str(self.css),str(self.missing)});self.assertEqual(len(blocked),5);self.assertEqual(errors,[])
        if hasattr(Path,"symlink_to"):
            outside=self.root.parent/"puc_outside_asset.png"
            link=self.root/"link.png"
            link.symlink_to(outside)
            self.assertFalse(policy.permit("file",str(link)))
    def test_type(self):
        self.assertTrue(is_html("x.HTM"));self.assertTrue(is_html("x.xhtml"))
        self.assertFalse(is_html("x.pdf"))
        self.assertEqual(document_state_key("x.pdf"),"x.pdf")

if __name__=="__main__":unittest.main(verbosity=2)
