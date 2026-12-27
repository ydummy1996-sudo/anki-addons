import importlib, sys, types, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
pkg=types.ModuleType("pdf_underline_cards")
pkg.__path__=[str(ROOT)]
sys.modules["pdf_underline_cards"]=pkg
core=importlib.import_module("pdf_underline_cards.core")
store=importlib.import_module("pdf_underline_cards.anki_store")
render=importlib.import_module("pdf_underline_cards.render")

class FakeModels:
    def __init__(self): self.m=None; self.updates=0
    def by_name(self,n): return self.m
    def new(self,n): return {"name":n,"flds":[],"tmpls":[]}
    def new_field(self,n): return {"name":n}
    def add_field(self,m,f): m["flds"].append(f)
    def new_template(self,n): return {"name":n}
    def add_template(self,m,t): m["tmpls"].append(t)
    def add(self,m): self.m=m
    def update_dict(self,m): self.m=m; self.updates+=1
class FakeMedia:
    def __init__(self,d): self.d=Path(d); self.writes=0
    def dir(self): return str(self.d)
    def write_data(self,n,data):
        self.writes+=1
        (self.d/n).write_bytes(data)
        return n
class FakeDecks:
    def get(self,i,default=True): return {"id":1} if i==1 else None
class FakeNote(dict): pass
class FakeCollection:
    def __init__(self,d):
        self.models=FakeModels(); self.media=FakeMedia(d); self.decks=FakeDecks(); self.notes=[]
    def new_note(self,m): return FakeNote()
    def add_note(self,n,d): self.notes.append(n); n.id=len(self.notes)

class TestCore(unittest.TestCase):
    def test_horizontal_and_reverse_marks(self):
        self.assertEqual(core.rect_normalize(80,50,20,50,100,100,10),[.2,.4,.6,.1])
        self.assertEqual(core.rect_normalize(-20,-20,200,200,100,100),[0,0,1,1])
        self.assertIsNone(core.rect_normalize(2,3,2,3,100,100,10))
        self.assertFalse(core.valid_rect([0,0,1.1,.5]))
    def test_crop(self):
        self.assertEqual(core.crop_pixels([.25,.25,.5,.5],100,200),(25,50,50,100))
    def test_geometry_html(self):
        html=core.mark_html([[.1,.2,.3,.04],[.2,.3,.3,.04]])
        self.assertEqual(html.count('class="puc-mark"'),2)
        self.assertIn("left:10.000000%",html)
    def test_state(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"state.json"
            state={"recent":["/tmp/한글.pdf"],"docs":{"x":{"marks":[[.2,.3,.4,.02]]}}}
            core.save_state(p,state); self.assertEqual(core.load_state(p),state)
    def test_two_cards_one_media_file(self):
        with tempfile.TemporaryDirectory() as d:
            col=FakeCollection(d)
            png=b"same_image_bytes"
            n1,f1=store.create_card(col,1,png,[[.1,.1,.5,.02],[.1,.2,.5,.02]],"Q < 5","A","PDF",False)
            n2,f2=store.create_card(col,1,png,[[.1,.3,.5,.02]],"","", "PDF",True)
            self.assertNotEqual(n1,n2)
            self.assertEqual(f1,f2)
            self.assertEqual(col.media.writes,1)
            self.assertEqual(len(list(Path(d).iterdir())),1)
            self.assertEqual(col.notes[0]["Image"],col.notes[1]["Image"])
            self.assertEqual(col.notes[0]["Marks"].count("puc-mark"),2)
            self.assertEqual(col.notes[1]["Marks"].count("puc-mark"),1)
            self.assertNotEqual(col.notes[0]["CardID"],col.notes[1]["CardID"])
            self.assertIn("&lt;",col.notes[0]["Prompt"])
            self.assertEqual(col.notes[1]["Mode"],"mask")
            self.assertEqual(len(col.models.m["tmpls"]),1)
    def test_reject_no_marks(self):
        with tempfile.TemporaryDirectory() as d:
            col=FakeCollection(d)
            with self.assertRaises(ValueError):
                store.create_card(col,1,b"x",[],"","","",False)
            self.assertEqual(col.media.writes,0)
            self.assertEqual(len(col.notes),0)
    def test_existing_type_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            col=FakeCollection(d);col.models.m={"flds":[],"tmpls":[]}
            with self.assertRaises(RuntimeError): store.ensure_model(col)
            self.assertEqual(col.models.m,{"flds":[],"tmpls":[]})

    def test_colors_and_legacy_marks(self):
        for key in core.TAPES:
            h=core.mark_html([core.make_mark([.1,.2,.3,.04],key)])
            self.assertIn('data-puc-tape="'+key+'"',h)
        self.assertIn('data-puc-tape="yellow"',core.mark_html([[.1,.2,.3,.04]]))
        self.assertEqual(core.tape_key('<script>'),"yellow")
    def test_upgrade_old_model_in_place(self):
        with tempfile.TemporaryDirectory() as d:
            c=FakeCollection(d)
            m=store.ensure_model(c)
            m["id"]=42
            m["tmpls"][0]["qfmt"]=core.legacy_template("front")
            m["tmpls"][0]["afmt"]=core.legacy_template("back")
            m["css"]=core.LEGACY_CSS.replace(".puc-front .puc-mark",".puc-front.mask .puc-mark")+"/* custom */"
            c.notes.append({"id":18,"Marks":"legacy", "schedule":20})
            upgraded=store.upgrade_existing_model(c)
            self.assertEqual(upgraded["id"],42)
            self.assertEqual(c.notes,[{"id":18,"Marks":"legacy","schedule":20}])
            self.assertIn("/* custom */",upgraded["css"])
            self.assertIn(core.STYLE_MARKER,upgraded["css"])
            self.assertEqual(upgraded["tmpls"][0]["qfmt"],core.template("front"))
            store.upgrade_existing_model(c)
            self.assertEqual(c.models.updates,1)
    def test_v113_upgrade_and_context(self):
        with tempfile.TemporaryDirectory() as d:
            c=FakeCollection(d); m=store.ensure_model(c)
            m["tmpls"][0]["qfmt"]=core.v113_template("front")
            m["tmpls"][0]["afmt"]=core.v113_template("back")
            m["css"]=core.LEGACY_CSS+core.INTERACTIVE_CSS+"/* own CSS */"
            m=store.upgrade_existing_model(c)
            self.assertIn(core.CONTEXT_MARKER,m["css"])
            self.assertIn("/* own CSS */",m["css"])
            self.assertEqual(m["tmpls"][0]["qfmt"],core.template("front"))
            store.upgrade_existing_model(c)
            self.assertEqual(c.models.updates,1)
        mark=core.make_mark([.1,.2,.3,.04],"stripe")
        h=core.mark_html([core.context_mark(mark),mark])
        self.assertIn('data-puc-role="context"',h)
        self.assertIn('data-puc-role="target"',h)
        self.assertNotIn("role",mark)

    def test_v114_upgrade_reversible_preserves_cards(self):
        with tempfile.TemporaryDirectory() as d:
            c=FakeCollection(d); m=store.ensure_model(c)
            m["id"]=99
            m["tmpls"][0]["qfmt"]=core.v114_template("front")
            m["tmpls"][0]["afmt"]=core.v114_template("back")
            m["css"]=core.LEGACY_CSS+core.INTERACTIVE_CSS+core.CONTEXT_CSS+"/* own CSS */"
            c.notes=[{"Marks":"old mask","Image":"old image","id":71,"due":5}]
            out=store.upgrade_existing_model(c)
            self.assertEqual(out["id"],99)
            self.assertEqual(c.notes,[{"Marks":"old mask","Image":"old image","id":71,"due":5}])
            self.assertIn(core.TOGGLE_MARKER,out["css"])
            self.assertIn("/* own CSS */",out["css"])
            self.assertEqual(out["tmpls"][0]["afmt"],core.template("back"))
            store.upgrade_existing_model(c); self.assertEqual(c.models.updates,1)

    def test_saved_mask_coordinates(self):
        crop=[.2,.2,.4,.4]
        mark=core.make_mark([.1,.1,.4,.2],"pink")
        full=core.mark_to_page(mark,crop,1000,2000)
        restore=core.mark_from_page(full,crop,1000,2000)
        for a,b in zip(mark["rect"], restore["rect"]):self.assertAlmostEqual(a,b)
        self.assertEqual(restore["tape"],"pink")
        self.assertIsNone(core.mark_from_page(full,[.8,.8,.2,.2],1000,2000))

    def test_v115_migration_and_white_ink(self):
        with tempfile.TemporaryDirectory() as d:
            c=FakeCollection(d);m=store.ensure_model(c)
            m["tmpls"][0]["qfmt"]=core.v115_template("front")
            m["tmpls"][0]["afmt"]=core.v115_template("back")
            m["css"]=core.LEGACY_CSS+core.INTERACTIVE_CSS+core.CONTEXT_CSS+core.TOGGLE_CSS+"/* own */"
            c.notes=[{"Marks":"old mask","Image":"old image","id":7,"due":12}]
            new=store.upgrade_existing_model(c)
            self.assertIn(core.WHITE_INK_MARKER,new["css"])
            self.assertIn("/* own */",new["css"])
            self.assertEqual(c.notes,[{"Marks":"old mask","Image":"old image","id":7,"due":12}])
            store.upgrade_existing_model(c);self.assertEqual(c.models.updates,1)
            stroke=core.make_stroke([[.1,.1],[.3,.2]],"red",.003)
            ink=core.ink_html([stroke],None,1000,2000)
            white=core.make_mark([.2,.2,.5,.03],"white")
            store.create_card(c,1,b"image",[white],"","","PDF",True,ink)
            store.create_card(c,1,b"image",[core.context_mark(white)],"","","PDF",True)
            self.assertIn('data-puc-tape="white"',c.notes[1]["Marks"])
            self.assertIn('<svg class="puc-ink"',c.notes[1]["Marks"])
            self.assertIn('viewBox="0 0 1000 2000"',ink)
            self.assertEqual(c.media.writes,1)
    def test_v116_to_v1110_white_reveal_migration(self):
        with tempfile.TemporaryDirectory() as d:
            c=FakeCollection(d);m=store.ensure_model(c)
            m["tmpls"][0]["qfmt"]=core.v116_template("front")
            m["tmpls"][0]["afmt"]=core.v116_template("back")
            m["css"]=core.CSS.replace(core.WHITE_REVEAL_CSS,"")+"/* custom style */"
            old_card={"id":77,"due":21,"Marks":core.mark_html([core.make_mark([.2,.2,.5,.03],"white")]),"Image":"old image"}
            c.notes=[old_card.copy()]
            upgraded=store.upgrade_existing_model(c)
            self.assertEqual(c.notes,[old_card])
            self.assertEqual(upgraded["tmpls"][0]["qfmt"],core.template("front"))
            self.assertEqual(upgraded["tmpls"][0]["afmt"],core.template("back"))
            self.assertIn(core.WHITE_REVEAL_MARKER,upgraded["css"])
            self.assertIn("/* custom style */",upgraded["css"])
            self.assertNotIn(":not([data-puc-tape=white])",upgraded["tmpls"][0]["qfmt"])
            store.upgrade_existing_model(c)
            self.assertEqual(c.models.updates,1)

    def test_pen_geometry(self):
        s=core.make_stroke([[.1,.2],[.1,.2],[.6,.5]],"blue",.005)
        self.assertEqual(len(s["points"]),2)
        points,width=core.stroke_pixels(s,[.1,.2,.5,.4],1000,2000)
        self.assertEqual(points,[(0.,0.),(500.,600.)])
        self.assertAlmostEqual(width,5)
        self.assertTrue(core.stroke_hit(points,250,300,2))
        self.assertFalse(core.stroke_hit(points,250,450,2))
        with self.assertRaises(ValueError):core.make_stroke([[float("nan"),1]],"red",.002)
        self.assertIn('stroke-linecap="round"',core.ink_html([s],None,1000,2000))

    def test_custom_template_not_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            c=FakeCollection(d);m=store.ensure_model(c)
            m["tmpls"][0]["qfmt"]="custom"
            with self.assertRaises(RuntimeError): store.upgrade_existing_model(c)
            self.assertEqual(c.models.m["tmpls"][0]["qfmt"],"custom")

class TestPdf(unittest.TestCase):
    def test_offline_ocr(self):
        import shutil
        if not shutil.which("tesseract"):self.skipTest("Tesseract not installed")
        from reportlab.pdfgen.canvas import Canvas
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"ocr.pdf"
            c=Canvas(str(p),pagesize=(400,100));c.setFont("Helvetica",26)
            c.drawString(20,40,"Sample text 123");c.save()
            backend=render.MuPdf(p)
            try:png=backend.render(0,1600)
            finally:backend.close()
            text,method=render.ocr_png(png,Path(d)/"cache")
            self.assertIn("Sample text 123",text)
            self.assertIn("OCR",method)

    def test_actual_pdf_engines(self):
        from reportlab.pdfgen.canvas import Canvas
        from PIL import Image
        import io
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"테스트.pdf"
            c=Canvas(str(p),pagesize=(300,500))
            c.drawString(40,400,"PDF page 1"); c.showPage()
            c.setPageSize((500,300)); c.drawString(40,200,"PDF page 2"); c.save()
            for cls in [render.MuPdf,render.Pdfium,render.Poppler]:
                with self.subTest(backend=cls.name):
                    b=cls(p)
                    try:
                        self.assertEqual(b.count,2)
                        dims=render.page_pixel_sizes(b)
                        self.assertGreater(dims[0][1],dims[0][0])
                        self.assertGreater(dims[1][0],dims[1][1])
                        self.assertIn("PDF page 1",b.extract_text(0,[0,0,1,1]))
                        preview=Image.open(io.BytesIO(b.render(0,1000)))
                        self.assertLessEqual(max(preview.size),1001)
                        a=Image.open(io.BytesIO(b.render(0)))
                        z=Image.open(io.BytesIO(b.render(1)))
                        self.assertGreater(a.height,a.width)
                        self.assertGreater(z.width,z.height)
                        self.assertLessEqual(max(a.size),render.MAX_DIM+1)
                        self.assertLess(a.convert("L").getextrema()[0],200)
                    finally: b.close()
            info=[]
            backend,first=render.open_pdf(p,Path(d)/"cache",info.append)
            try:
                self.assertEqual(backend.count,2)
                self.assertTrue(first.startswith(b"\x89PNG"))
            finally:backend.close()

if __name__=="__main__": unittest.main(verbosity=2)
