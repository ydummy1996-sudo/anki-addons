"""Linked excerpt geometry, transaction, and exact migration."""
import copy, tempfile, unittest
from pathlib import Path
from test_core import core, store, FakeCollection, FakeNote
from pdf_underline_cards.excerpt_core import CardMarkup, region_html, coverage, inherited_masks

class Note(FakeNote):
    def note_type(self):return {"name":core.MODEL}
class Collection(FakeCollection):
    def new_note(self,m):return Note()
    def get_note(self,nid):
        return next(n for n in self.notes if n.id==nid)
    def update_note(self,note):pass
    def remove_notes(self,nids):self.notes[:]=[n for n in self.notes if n.id not in nids]

class TestExcerpt(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.col=Collection(self.tmp.name)
        self.masks=[core.make_mark([.1,.1,.3,.1],"white"),core.make_mark([.5,.5,.3,.1],"blue")]
        self.nid,_=store.create_card(self.col,1,b"original",self.masks,"","","Book",True)
        self.note=self.col.get_note(self.nid)
    def tearDown(self):self.tmp.cleanup()
    def save(self,r,allow=False):
        return store.create_excerpt_card(self.col,self.nid,self.note["Image"],self.note["CardID"],1,
              b"crop",self.masks[:1],r,allow_overlap=allow)
    def test_links_preserve_original(self):
        before=copy.deepcopy(dict(self.note))
        child,_,i=self.save([0,0,.45,.4])
        self.assertEqual(i,1);self.assertEqual(len(self.col.notes),2)
        source=CardMarkup(self.note["Image"],self.note["Marks"])
        self.assertEqual(source.regions,[dict(rect=[0,0,.45,.4],child_nid=child,index=1)])
        self.assertEqual(len(source.masks),2)
        self.assertEqual({k:v for k,v in self.note.items() if k!="Marks"},{k:v for k,v in before.items() if k!="Marks"})
        new=self.col.get_note(child)
        self.assertEqual(CardMarkup(marks=new["Marks"]).origin,self.nid)
        self.assertIn("PDF_Excerpt",new.tags)
        with self.assertRaisesRegex(ValueError,"중복"):self.save([.1,.1,.1,.1])
        with self.assertRaisesRegex(ValueError,"겹칩니다"):self.save([.3,.2,.4,.4])
        ch,_,idx=self.save([.3,.2,.4,.4],True)
        self.assertEqual(idx,2)
    def test_restore_region_preserves_child(self):
        child,_,_=self.save([0,0,.45,.4])
        self.assertEqual(store.remove_excerpt_region(self.col,self.nid,child),[])
        self.assertEqual(len(self.col.notes),2)
        self.assertEqual(len(CardMarkup(marks=self.note["Marks"]).masks),2)
        self.assertEqual(CardMarkup(marks=self.col.get_note(child)["Marks"]).origin,self.nid)
    def test_geometry(self):
        self.assertAlmostEqual(coverage([0,0,1,1],[[0,0,.5,1],[.25,0,.5,1]]),.75)
        self.assertAlmostEqual(coverage([0,0,1,1],[[0,0,.5,1],[.5,0,.5,1]]),1)
        r=inherited_masks(self.masks,[0,0,.6,.6],[[0,0,.45,.4]],100,100)
        self.assertEqual(len(r),1);self.assertEqual(r[0]["tape"],"blue")
        self.assertAlmostEqual(r[0]["rect"][2],1/6)
    def test_parent_change_and_rollback(self):
        old=self.note["Marks"]
        def fail(*_):raise RuntimeError("forced")
        self.col.update_note=fail
        with self.assertRaisesRegex(RuntimeError,"취소"):self.save([0,0,.45,.4])
        self.assertEqual(len(self.col.notes),1);self.assertEqual(self.note["Marks"],old)
        with self.assertRaisesRegex(RuntimeError,"변경"):store.create_excerpt_card(self.col,self.nid,"wrong",self.note["CardID"],1,b"crop",self.masks,[0,0,.4,.4])
    def test_migrate_1115(self):
        m=self.col.models.m
        m["tmpls"][0]["qfmt"]=core.v1115_template("front");m["tmpls"][0]["afmt"]=core.v1115_template("back")
        m["css"]=core.CSS.split(core.EXCERPT_MARKER)[0]
        before=copy.deepcopy(dict(self.note))
        store.upgrade_existing_model(self.col)
        self.assertIn(core.EXCERPT_MARKER,self.col.models.m["css"])
        self.assertEqual(self.col.models.m["tmpls"][0]["afmt"],core.template("back"))
        self.assertEqual(self.note,before)
if __name__=="__main__":unittest.main(verbosity=2)
