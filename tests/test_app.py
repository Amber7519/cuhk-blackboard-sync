from pathlib import Path
import json, sys, unittest, tempfile, threading, time
from unittest.mock import patch
from types import SimpleNamespace
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import filing as f
import blackboard as bb


class Fake:
    def __init__(self, routes):
        self.routes, self.calls, self.active = routes, [], []
        self.pages = [SimpleNamespace(url="about:blank")]
        self.request = self

    def get(self, url, **kwargs):
        self.calls.append(url)
        assert url.startswith(bb.BASE + "/")
        path = url[len(bb.BASE):]
        value = self.routes[path]
        reply = SimpleNamespace(url=url, status=200, headers={}, json=lambda: value, body=lambda: value)
        if isinstance(value, int):
            reply.status = value
        self.active.append(reply)
        reply.dispose = lambda: self.active.remove(reply)
        return reply


def fixture():
    base = bb.CONTENT.format("_11_1")
    link = """<span data-bbfile='{"linkName":"讲义.pdf","resourceUrl":"@X@EmbeddedFile.requestUrlStub@X@bbcswebdav/xid-33"}'></span>"""
    return Fake({
        bb.MEMBERSHIPS: {"results": [{"courseId":"_11_1","course":{"id":"_11_1","courseId":"CSCI2100","name":"Algorithms"}}],
                         "paging":{"nextPage":"/learn/api/v1/users/me/memberships?offset=1"}},
        "/learn/api/v1/users/me/memberships?offset=1":{"results":[{"courseId":"_22_1","course":{"courseId":"MAT1001","name":"Math"}}]},
        base+"?limit=100": {"results":[
            {"id":"_f","title":"Homework 02","hasChildren":True,"contentHandler":{"id":"resource/x-bb-folder"}},
            {"id":"_x","title":"Hidden","availability":{"available":"No"}},
            {"id":"_t","title":"Test","contentHandler":{"id":"resource/x-bb-test"}},
            {"id":"_slide","title":"Week 1","contentHandler":{"id":"resource/x-bb-document"}},
            {"id":"_lab","title":"Lab #1","modified":"D1"}]},
        base+"/_f/children?limit=100":{"results":[
            {"id":"_f","title":"cycle","hasChildren":True},
            {"id":"_q","title":"Your files","modified":"D1","contentHandler":{"id":"resource/x-bb-assignment"}}]},
        base+"/_q/attachments?limit=100":{"results":[{"id":"_qa","fileName":"data.csv"},{"id":"_qb","fileName":"Brief.pdf"}]},
        base+"/_q/attachments/_qa/download":b"a,b,c\n1,2,3",
        base+"/_q/attachments/_qb/download":b"%PDF-test mock",
        base+"/_slide/attachments?limit=100":{"results":[]},
        base+"/_slide":{"body":link+"<a href='https://external.example/bbcswebdav/skip.xls'>x</a>"},
        "/bbcswebdav/xid-33":b"%PDF-mock lecture",
        base+"/_lab/attachments?limit=100":{"results":[{"id":"_l","fileName":"lab-sample.zip"}]},
        base+"/_lab/attachments/_l/download":b"PK\x03\x04test",
    })


class Rules(unittest.TestCase):
    def test_classify(self):
        for name, trail, expected in [
            ("Lecture 4.pdf",(),("lectures","")),
            ("Lecture 4.pdf",("Assignment 2",),("lectures","")),
            ("notes_HW3.pdf",(),("assignments","3")),
            ("CSCI2100HW02.pdf",(),("assignments","2")),
            ("Problem_set_5.pdf",(),("assignments","5")),
            ("brief.pdf",("Assignment 03","Resources"),("assignments","3")),
            ("题目.docx",("第２次作業",),("assignments","2")),
            ("附件.zip",("功課 4",),("assignments","4")),
            ("dataset2.xls", (), ("data","")),
            ("collaboration.pdf",(),("lectures","")),
            ("實驗指引.pdf",(),("tutorials","")),
            ("sample.py",("LAB03",),("code","")),
            ("sheet.pdf",("Tutorials",),("tutorials","")),
            ("TA slides.pdf", ("Tutorials",), ("lectures","")),
            ("lesson.pdf",("導修",),("tutorials","")),
            ("Lab assignment 4.pdf",(),("assignments","4")),
        ]:
            with self.subTest(name=name):
                self.assertEqual(f.classify(name,trail),expected)
        self.assertEqual(f.classify("Notes.pdf", ("Assignment 2",),True), ("assignments","2"))

    def test_clean(self):
        self.assertEqual(f.clean("CON.txt"),"_CON.txt")
        for n in ("../outside.pdf", "C:\\foo.txt","..", "a:b", "a"*150+".pptx"):
            result=f.clean(n)
            self.assertFalse(any(c in result for c in ":/\\"))
            self.assertNotIn(result,("",".",".."))
            self.assertLessEqual(len(result),90)

    def test_scan(self):
        ctx=fixture()
        src=bb.Reader(ctx,lambda _:None,threading.Event())
        courses=src.courses()
        self.assertEqual([c.code for c in courses],["CSCI2100","MAT1001"])
        files=[]
        self.assertEqual(src.scan(courses[0],files.append),0)
        self.assertEqual([x.category for x in files],["data","assignments","lectures","tutorials"])
        self.assertEqual(files[1].hw,"2")
        self.assertEqual(files[2].name,"讲义.pdf")
        self.assertFalse(ctx.active)
        self.assertFalse(any("/_x/" in c or "/_t/" in c for c in ctx.calls))

    def test_external_link(self):
        ctx=fixture()
        src=bb.Reader(ctx,lambda _:None,threading.Event())
        for link in ["https://example.org/bbcswebdav/abc.pdf","//example.org/bbcswebdav/a","/unrelated"]:
            with self.assertRaises((bb.SiteError,f.SaveError)):
                src.download(link)
        self.assertFalse(ctx.calls)

    def test_login_expired(self):
        with self.assertRaises(f.SaveError):
            f.proposed_name("hw.zip", {}, b"<!doctype html><body>Login</body>")
        with self.assertRaises(f.SaveError):
            f.proposed_name("hw.pdf", {}, b"Please sign in")
        ctx=fixture()
        ctx.routes[bb.MEMBERSHIPS]=403
        with self.assertRaises(bb.SiteError):
            bb.Reader(ctx,lambda _:None,threading.Event()).courses()
        self.assertFalse(ctx.active)

    def test_protect(self):
        with tempfile.TemporaryDirectory() as temp:
            lib=f.Library(temp)
            try:
                item=f.File('Math','HW1.pdf',(),'x','X','v1')
                result, dest = lib.save(item,lambda url:(b"%PDF-v1",{}))
                self.assertEqual(result,"已保存")
                dest.write_bytes(b"my notes")
                self.assertEqual(lib.save(item,lambda u:self.fail())[0],"已跳过")
                item.revision="v2"
                result, v2=lib.save(item,lambda url:(b"%PDF-v2",{}))
                self.assertEqual(result,"已另存")
                self.assertEqual(dest.read_bytes(),b"my notes")
                self.assertNotEqual(v2,dest)
                self.assertEqual(lib.save(item,lambda url:(b"%PDF-v2",{}),True)[0],"已跳过")
                v2.unlink()
                self.assertEqual(lib.save(item,lambda url:(b"%PDF-v2",{}))[1].read_bytes(),b"%PDF-v2")
                self.assertFalse(list(Path(temp).rglob("*.part")))
            finally:
                lib.close()


class Integration(unittest.TestCase):
    def test_desktop(self):
        ctx=fixture()
        class Login:
            context=ctx
            browser=SimpleNamespace(is_connected=lambda: True)
            def open(self):pass
            def close(self):pass
        with tempfile.TemporaryDirectory() as temp, patch.object(app,"Session",Login), patch.object(app.messagebox,"showwarning") as alert:
            tk=app.tk.Tk()
            tk.withdraw()
            win=app.Window(tk)
            def wait():
                end=time.time()+5
                while win.busy and time.time()<end:
                    tk.update()
                    time.sleep(0.01)
                self.assertFalse(win.busy)
                self.assertFalse(alert.called,str(alert.call_args))
            root=Path(temp).resolve()
            try:
                win.root_dir.set(str(root/"saved"))
                win.submit("login");wait()
                win.submit("list");wait()
                self.assertEqual(len(win.courses),2)
                win.toggle_courses(["0"])
                win.scan();wait()
                self.assertEqual(len(win.files),4)
                win.select_files("assignments")
                win.save();wait()
                out = root/"saved"/"CSCI2100 [11_1]"
                self.assertFalse((out/"assignments/hw2/data.csv").exists())
                self.assertEqual(len(list(out.rglob("*.pdf"))),1)
                self.assertFalse((out/"tutorials").exists())
                win.filter.set("数据");win.only_kind(None)
                self.assertEqual([i.checked for i in win.files],[True,False,False,False])
                win.save();wait()
                self.assertEqual((out/"data/data.csv").read_bytes(), b"a,b,c\n1,2,3")
                win.select_files("*")
                win.save();wait()
                self.assertEqual(win.results,{0:"已跳过",1:"已跳过",2:"已保存",3:"已保存"})
                self.assertTrue((out/"lectures/讲义.pdf").exists())
                self.assertTrue((out/"tutorials/lab-sample.zip").exists())
                self.assertFalse(ctx.active)
                local=root/"MATH"
                local.mkdir()
                (local/"题目.txt").write_text("sample")
                with patch.object(app.filedialog, "askdirectory",return_value=str(local)):
                    win.load_local();wait()
                win.tree.selection_set("0");tk.update()
                win.kind.set("作业");win.number.set("9")
                win.apply()
                win.save();wait()
                self.assertEqual((root/"saved/MATH/assignments/hw9/题目.txt").read_text(),"sample")
                self.assertTrue((local/"题目.txt").exists())
            finally:
                win.close()
                tk.after(2000,tk.quit)
                tk.mainloop()


if __name__=="__main__":
    unittest.main(verbosity=2)
