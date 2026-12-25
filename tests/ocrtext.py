"""Screen-like text pictures for the OCR checks (run_all and app_pages share them; importing run_all itself would
set up its fakes)."""
import os

import numpy as np


def render_text(texts, px=13, bg=(255, 255, 255), fg=(20, 20, 20), w=900, h=260):
    """A screen-like picture (BGR) of paragraphs side by side (one column each), drawn with Qt offscreen."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter
    from PySide6.QtWidgets import QApplication
    assert QApplication.instance() or QApplication([])
    img = QImage(w, h, QImage.Format_RGB888)
    img.fill(QColor(*bg))
    p = QPainter(img)
    f = QFont("Noto Sans")
    f.setPixelSize(px)
    p.setFont(f)
    p.setPen(QColor(*fg))
    col = w / len(texts)
    for i, t in enumerate(texts):
        p.drawText(QRectF(i * col + 20, 20, col - 40, h - 40), Qt.TextWordWrap, t)
    p.end()
    a = np.frombuffer(img.constBits(), np.uint8).reshape(h, img.bytesPerLine())[:, :w * 3].reshape(h, w, 3)
    return a[:, :, ::-1].copy()


OCR_NL = "De trein naar Amsterdam vertrekt om half negen vanaf spoor drie. Vergeet je kaartje niet."
OCR_EN = "Please remember to save your document before closing the window."
