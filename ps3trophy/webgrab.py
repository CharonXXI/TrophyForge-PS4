"""Navigateur séparé (processus à part) : s'il plante, Trophy Forge reste ouvert.

Usage : python -m ps3trophy.webgrab <url> <fichier_sortie> [recherche_psthc]
Écrit le HTML de chaque page de liste de trophées dans <fichier_sortie>.
"""
from __future__ import annotations

import faulthandler
import os
import re
import sys

LOG = os.environ.get("TROPHYFORGE_LOG")
if LOG:
    faulthandler.enable(open(LOG, "a", encoding="utf-8"))

QML = r'''
import QtQuick
import QtWebView
Item {
    property string target: ""
    property string js: ""
    property int grabTick: 0
    onTargetChanged: web.url = target
    onJsChanged: if (js !== "") web.runJavaScript(js)
    onGrabTickChanged: web.runJavaScript("document.documentElement.outerHTML",
                                         function(r) { bridge.html(web.url.toString(), r) })
    WebView {
        id: web
        anchors.fill: parent
        onLoadingChanged: function(req) { if (!web.loading) bridge.loaded(web.url.toString()) }
    }
}
'''
TROPHY_PAGE = re.compile(r"psnprofiles\.com/trophies/\d+|psthc\.fr/unjeu/.+/(liste-trophees|guide-trophees)", re.I)


def main():
    url, out = sys.argv[1], sys.argv[2]
    pending = (sys.argv[3] or None) if len(sys.argv) > 3 else None
    next_url = sys.argv[4] if len(sys.argv) > 4 else None  # mode auto : PSNProfiles après le guide PSTHC
    import PySide6
    from PySide6.QtCore import QLibraryInfo, QCoreApplication
    plugdir = QLibraryInfo.path(QLibraryInfo.PluginsPath)
    wv = os.path.join(plugdir, "webview")
    sys.stderr.write(f"PySide6 {PySide6.__version__} | plugins={plugdir} | webview="
                     f"{os.listdir(wv) if os.path.isdir(wv) else 'ABSENT'}\n")
    os.environ.pop("QT_WEBVIEW_PLUGIN", None)  # laisser Qt choisir le moteur natif (WebKit, WebView2, WebEngine)
    if os.path.isdir(wv):
        QCoreApplication.addLibraryPath(plugdir)
    from PySide6.QtWebView import QtWebView
    QtWebView.initialize()
    from PySide6.QtCore import QObject, QTimer, QUrl, Slot
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQuick import QQuickView

    app = QGuiApplication(sys.argv)

    class Bridge(QObject):
        @Slot(str)
        def loaded(self, u):
            nonlocal pending
            if pending and u.rstrip("/").endswith("psthc.fr"):
                q = pending.replace("\\", "\\\\").replace('"', '\\"')
                pending = None
                root.setProperty("js", 'var i=document.querySelector("input[name=header-search-input]");'
                                       f'if(i){{i.value="{q}";i.form.submit();}}')
            elif TROPHY_PAGE.search(u):
                QTimer.singleShot(700, lambda: root.setProperty("grabTick", int(root.property("grabTick")) + 1))

        @Slot(str, str)
        def html(self, u, h):
            # PSTHC : après la liste (rareté), on ouvre le guide (trophées online / impossibles)
            nonlocal next_url
            m = re.search(r"(https?://[^/]*psthc\.fr/unjeu/[^/]+)/liste-trophees\.htm", u)
            if m:
                QTimer.singleShot(1500, lambda: root.setProperty("target", m.group(1) + "/guide-trophees.htm"))
            elif next_url and re.search(r"psthc\.fr/unjeu/[^/]+/guide-trophees", u):
                nxt, next_url = next_url, None
                QTimer.singleShot(1500, lambda: root.setProperty("target", nxt))
            tmp = out + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(f"<!-- url: {u} -->\n" + (h or ""))
            for _ in range(20):  # Windows refuse de remplacer un fichier en cours de lecture : on réessaie
                try:
                    os.replace(tmp, out)
                    break
                except PermissionError:
                    import time
                    time.sleep(0.1)

    bridge = Bridge()
    view = QQuickView()
    view.setTitle("Trophy Forge — navigateur (clique sur la liste des trophées du jeu)")
    view.rootContext().setContextProperty("bridge", bridge)
    view.setResizeMode(QQuickView.SizeRootObjectToView)
    qml = out + ".qml"
    with open(qml, "w", encoding="utf-8") as f:
        f.write(QML)
    view.setSource(QUrl.fromLocalFile(qml))
    if view.status() != QQuickView.Ready:
        sys.stderr.write("QML: " + "; ".join(e.toString() for e in view.errors()) + "\n")
        sys.exit(2)
    root = view.rootObject()
    view.resize(1150, 800)
    view.show()
    root.setProperty("target", url)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
