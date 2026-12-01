"""Figure candidate boxes. Two proposers, one adjudicator:
- DocLayout-YOLO (if installed): learned layout detector, 'figure' class.
- Classic CV: large ink components left after OCR text is erased.
Candidates are only proposals. The transcriber subagent sees them drawn on the page
and decides which are real figures, may union them, or supplies a manual box."""
import os
import cv2
import numpy as np


def _ink(gray):
    """Binary ink mask after flattening uneven illumination (analysis only, never saved)."""
    k = max(15, (min(gray.shape) // 40) | 1)
    bg = cv2.medianBlur(cv2.dilate(gray, np.ones((7, 7), np.uint8)), min(k, 255) | 1)
    norm = cv2.divide(gray, bg, scale=255)
    _, ink = cv2.threshold(norm, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return ink


def _merge(boxes, gap):
    boxes = [list(b) for b in boxes]
    changed = True
    while changed:
        changed = False
        out = []
        while boxes:
            a = boxes.pop()
            i = 0
            while i < len(boxes):
                b = boxes[i]
                if a[0] - gap <= b[2] and b[0] - gap <= a[2] and a[1] - gap <= b[3] and b[1] - gap <= a[3]:
                    a = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                    boxes.pop(i)
                    changed = True
                    i = 0
                else:
                    i += 1
            out.append(a)
        boxes = out
    return boxes


def nwords(line):
    return len(line["t"].split())


def cv_candidates(gray, lines):
    """gray: full-res uint8 page. lines: OCR lines in full-res px (may be empty).
    Returns boxes [x0,y0,x1,y1] in full-res px."""
    H, W = gray.shape
    s = 1400 / max(H, W)
    g = cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    h, w = g.shape
    ink = _ink(g)
    sl = [[int(v * s) for v in l["b"]] for l in lines]
    if sl:
        hm = float(np.median([b[3] - b[1] for b in sl])) * 0.6
    else:
        n, _, st, _ = cv2.connectedComponentsWithStats(ink, 8)
        hs = [st[i, 3] for i in range(1, n) if 4 <= st[i, 3] <= 60]
        hm = float(np.median(hs)) if hs else 10.0
    hm = max(6.0, hm)
    # erase running text (lines of 3+ words); short lines may be labels inside a drawing
    for l, b in zip(lines, sl):
        if nwords(l) >= 3:
            ink[max(0, b[1] - 2):b[3] + 2, max(0, b[0] - 2):b[2] + 2] = 0
    if sl:  # connect broken strokes and halftone dots once text is gone
        k = max(3, int(hm * 0.5) | 1)
        ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(ink, 8)
    seeds, small = [], []
    for i in range(1, n):
        x, y, bw, bh, area = st[i]
        box = [x, y, x + bw, y + bh]
        edge = x <= 2 or y <= 2 or x + bw >= w - 2 or y + bh >= h - 2
        if edge and (bw > 0.7 * w or bh > 0.7 * h) and area < 0.25 * bw * bh:
            continue  # scan border or gutter shadow
        if bw > 0.9 * w and bh > 0.9 * h and area < 0.05 * bw * bh:
            continue  # page frame
        if max(bw, bh) >= 6 * hm and min(bw, bh) >= 2 * hm:
            seeds.append(box)
        elif area >= 6:
            small.append(box)
    seeds = _merge(seeds, 1.5 * hm)
    # labels: short OCR lines centred inside a seed keep their ink; other short lines are text
    def inside(b, boxes, pad):
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        return any(q[0] - pad <= cx <= q[2] + pad and q[1] - pad <= cy <= q[3] + pad for q in boxes)
    text_boxes = [b for l, b in zip(lines, sl) if nwords(l) < 3 and not inside(b, seeds, hm)]
    def is_text(b):
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        return any(q[0] - 2 <= cx <= q[2] + 2 and q[1] - 2 <= cy <= q[3] + 2 for q in text_boxes)
    def text_sized(b):
        return 0.4 * hm <= (b[3] - b[1]) <= 2.2 * hm and (b[2] - b[0]) <= 3 * hm
    for _ in range(2):  # absorb nearby strokes (arrows, dashes) that belong to the drawing
        for b in small:
            if is_text(b) or (not sl and text_sized(b) and not inside(b, seeds, 0)):
                continue
            for q in seeds:
                d = 1.2 * hm
                if b[0] - d <= q[2] and q[0] - d <= b[2] and b[1] - d <= q[3] and q[1] - d <= b[3]:
                    q[0], q[1], q[2], q[3] = min(q[0], b[0]), min(q[1], b[1]), max(q[2], b[2]), max(q[3], b[3])
                    break
        seeds = _merge(seeds, 0.8 * hm)
    out = []
    for q in seeds:
        bw, bh = q[2] - q[0], q[3] - q[1]
        if bw * bh < 0.006 * w * h or min(bw, bh) < 4 * hm:
            continue
        out.append([int(q[0] / s), int(q[1] / s), int(q[2] / s), int(q[3] / s)])
    return out


_yolo = None


def yolo_available():
    try:
        import doclayout_yolo  # noqa: F401
        import huggingface_hub  # noqa: F401
        return True
    except Exception:
        return False


def yolo_candidates(image_path):
    """DocLayout-YOLO 'figure' boxes as (box, score). The checkpoint is a trusted pickle
    from the model authors; newer torch refuses pickles unless told otherwise."""
    global _yolo
    if _yolo is None:
        os.environ.setdefault("TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD", "1")
        from doclayout_yolo import YOLOv10
        from huggingface_hub import hf_hub_download
        wpath = hf_hub_download(repo_id="juliozhao/DocLayout-YOLO-DocStructBench",
                                filename="doclayout_yolo_docstructbench_imgsz1024.pt")
        import torch
        dev = "mps" if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available() else "cpu"
        _yolo = (YOLOv10(wpath), dev)
    model, dev = _yolo
    try:
        res = model.predict(str(image_path), imgsz=1024, conf=0.2, device=dev, verbose=False)[0]
    except Exception:
        if dev == "cpu":
            raise
        _yolo = (model, "cpu")  # some ops are missing on MPS in some torch builds
        res = model.predict(str(image_path), imgsz=1024, conf=0.2, device="cpu", verbose=False)[0]
    names = res.names
    out = []
    for xyxy, c, p in zip(res.boxes.xyxy.cpu().numpy(), res.boxes.cls.cpu().numpy(), res.boxes.conf.cpu().numpy()):
        if str(names[int(c)]).lower() == "figure":
            out.append(([int(v) for v in xyxy], float(p)))
    return out


def iou_or_contained(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    if inter == 0:
        return 0.0
    aa = (a[2] - a[0]) * (a[3] - a[1])
    bb = (b[2] - b[0]) * (b[3] - b[1])
    return max(inter / (aa + bb - inter), inter / min(aa, bb))


def combine(yolo, cv_boxes, known=()):
    """Boxes the source knows (images of a text PDF) first, then YOLO; CV boxes only where
    neither found anything (recall safety net)."""
    cands = [{"b": b, "src": "pdf", "score": round(p, 2)} for b, p in known]
    for b, p in yolo:
        if all(iou_or_contained(b, c["b"]) < 0.5 for c in cands):
            cands.append({"b": b, "src": "yolo", "score": round(p, 2)})
    for b in cv_boxes:
        if all(iou_or_contained(b, c["b"]) < 0.3 for c in cands):
            cands.append({"b": b, "src": "cv", "score": 0.0})
    cands.sort(key=lambda c: (c["b"][1] // 50, c["b"][0]))
    for i, c in enumerate(cands, 1):
        c["id"] = f"c{i}"
    return cands
