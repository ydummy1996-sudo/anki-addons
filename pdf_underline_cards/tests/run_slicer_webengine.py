import os, qt, slicer, traceback
try:
    w=slicer.qSlicerWebWidget()
    web=w.webView()
    def finish(ok):
        title=web.title
        if title.startswith("PUC_PASS") or title.startswith("PUC_FAIL"):
            print("QtWebEngine:",title,flush=True)
            slicer.app.exit(0 if ok and title=="PUC_PASS" else 1)
        else: qt.QTimer.singleShot(1000, lambda:finish(ok))
    web.connect("loadFinished(bool)",finish)
    w.setHtml(open(os.environ.get("PUC_HTML","/tmp/puc_review_test.html"),encoding="utf-8").read())
    qt.QTimer.singleShot(15000,lambda:slicer.app.exit(2))
except Exception:
    traceback.print_exc();slicer.app.exit(1)
