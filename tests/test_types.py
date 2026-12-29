from test_app import app,bb,f,unittest,Path,tempfile,patch
import time

class FileTests(unittest.TestCase):
    def test_all_extensions(self):
        known=set()
        for key,extensions in f.EXTENSIONS.items():
            for ext in extensions:
                self.assertNotIn(ext,known)
                known.add(ext)
                name="Lecture 3"+ext.upper()
                self.assertEqual(f.classify(name,("Lectures","Week 1"))[0],key,name)
                if key in ("code","data"):
                    self.assertEqual(f.classify(name,("Assignment 2",),True)[0],key,name)
        for ext in f.DOCUMENTS:
            self.assertNotIn(ext,known)
            known.add(ext)
            self.assertEqual(f.classify("lecture"+ext,("Lectures",))[0],"lectures",ext)
            self.assertEqual(f.classify("brief"+ext,("HW1",),True),("assignments","1"))
        print("Unique extensions validated",len(known))

    def test_multipart(self):
        for suffix,kind in [(".csv.gz","data"),(".sql.zip","code"),(".ipynb","code"),
                            (".Rdata","data"),(".tar.gz","archives"),(".3Dunknown","other")]:
            self.assertEqual(f.classify("Lecture 1"+suffix,("Lectures",))[0],kind)
        self.assertEqual(f.classify("lab3.zip",("Tutorial",))[0],"tutorials")
        self.assertEqual(f.classify("HW1.zip",("Lecture 1",)),("assignments","1"))
        self.assertEqual(f.classify("data structures.pdf",("Lectures",))[0],"lectures")

    def test_download_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib=f.Library(tmp)
            try:
                item=f.File("Course","Week 1",("Lecture",),"src","unknown","r1")
                hdr={"content-disposition":'attachment; filename="example.SQL"'}
                _,dest=lib.save(item,lambda u:(b"example",hdr))
                self.assertEqual(dest.parent.name,"code")
                self.assertEqual(item.name,"example.SQL")
                item=f.File("Course","Week 1",("Lecture",),"src","unknown","r1")
                self.assertEqual(lib.save(item,lambda u:self.fail())[0],"已跳过")
                self.assertEqual(item.category,"code")
                item=f.File("Course","Week 2",("Lecture",),"src","xlsx")
                _,dest=lib.save(item,lambda u:(b"binary",{"content-type":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}))
                self.assertEqual(dest.parent.name,"data")
                item=f.File("Course","Week 3",("Lecture",),"src","manual")
                item.manual=True
                item.category="tutorials"
                _,dest=lib.save(item,lambda u:(b"example",hdr))
                self.assertEqual(dest.parent.name,"tutorials")
                obj={"content-type":"application/json"}
                self.assertEqual(f.proposed_name("exam.ipynb",obj,b'{"nbformat":4,"cells":[]}'),"exam.ipynb")
                with self.assertRaises(f.SaveError):
                    f.proposed_name("exam.ipynb",obj,b'{"message":"Sign in"}')
            finally:
                lib.close()

    def test_relocate_original_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib=f.Library(tmp)
            try:
                original={}
                for name in ("Lec1.SQL","slides.pdf","input.CSV","Part1.ipynb"):
                    item=f.File("Class",name,("Lectures",),name,name,"v")
                    item.category="lectures"
                    item.manual=True
                    original[name]=lib.save(item,lambda url:(b"%PDF-example data",{}))[1]
                self.assertEqual(len(list(lib.misplaced())),3)
                original["Lec1.SQL"].write_bytes(b"personal edit")
                conflict=lib.root/"Class/data/input.CSV"
                conflict.parent.mkdir(parents=True)
                conflict.write_bytes(b"keep this too")
                for item in list(lib.misplaced()):
                    if item.name=="input.CSV":
                        with self.assertRaises(f.SaveError):
                            lib.relocate(item)
                    else:
                        status,path=lib.relocate(item)
                        self.assertEqual(status,"已归类")
                        self.assertEqual(path.parent.name,"code")
                        self.assertFalse(original[item.name].exists())
                        remote=f.File("Class",item.name,("Lectures",),item.name,item.name,"v")
                        self.assertEqual(lib.save(remote,lambda u:self.fail())[0],"已跳过")
                self.assertEqual((lib.root/"Class/code/Lec1.SQL").read_bytes(),b"personal edit")
                self.assertTrue(original["slides.pdf"].exists())
                self.assertEqual(original["input.CSV"].read_bytes(),b"%PDF-example data")
                self.assertEqual(conflict.read_bytes(),b"keep this too")
                self.assertEqual(len(list(lib.misplaced())),1)
            finally:
                lib.close()

    def test_new_controls(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(app.messagebox,"showwarning") as warn:
            lib=f.Library(tmp)
            item=f.File("Class","Lec1.py",("Lectures",),"a","a")
            item.category="lectures"
            item.manual=True
            before=lib.save(item,lambda u:(b"sample",{}))[1]
            lib.close()
            root=app.tk.Tk()
            root.withdraw()
            win=app.Window(root)
            def wait():
                start=time.monotonic()
                while win.busy and time.monotonic()<start+3:
                    root.update()
                    time.sleep(.02)
                self.assertFalse(win.busy)
            try:
                win.root_dir.set(str(Path(tmp).resolve()))
                win.submit("existing",Path(tmp).resolve())
                wait()
                self.assertEqual(len(win.files),1)
                with patch.object(app.messagebox,"askyesno",return_value=False):
                    win.save()
                self.assertTrue(before.exists())
                with patch.object(app.messagebox,"askyesno",return_value=True):
                    win.save()
                    wait()
                self.assertFalse(before.exists())
                self.assertTrue((Path(tmp)/"Class/code/Lec1.py").exists())
                self.assertFalse(warn.called)
            finally:
                win.close()
                root.after(3000,root.quit)
                root.mainloop()

if __name__=="__main__":
    unittest.main(verbosity=2)
