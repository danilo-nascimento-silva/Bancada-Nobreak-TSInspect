"""Converte um frame bruto em JPEG colorido."""
import cv2
import numpy as np


def jpeg(raw, rois=None, lo=None, hi=None):
    """Escala automatica ou fixa (lo/hi em graus C), com as ROIs desenhadas."""
    if raw is None:
        raise FileNotFoundError("imagem ilegivel")
    c = raw.astype(np.float32) / 100.0 - 273.15
    lo = float(c.min()) if lo is None else lo
    hi = float(c.max()) if hi is None else hi
    if hi - lo < 0.5:
        hi = lo + 0.5
    img = cv2.applyColorMap(np.clip((c - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8), cv2.COLORMAP_INFERNO)
    for nome, (x0, y0, x1, y1) in (rois or {}).items():
        cv2.rectangle(img, (x0, y0), (x1, y1), (255, 255, 255), 1)
        cv2.putText(img, nome, (x0 + 3, y0 + 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
    cv2.putText(img, "%.1f - %.1f C" % (lo, hi), (6, 470), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return buf.tobytes()
