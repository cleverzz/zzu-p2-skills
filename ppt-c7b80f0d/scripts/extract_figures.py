#!/usr/bin/env python3
"""Locate figure captions in the supplied PDFs and render figure crops.

The output is a candidate list for agent review, not a claim about scientific
content. Use Poppler or optional PyMuPDF for coordinates and rasterisation.
When only coordinates are available, retain the candidate boxes for review.
"""
import argparse
import json
import os
import re
import shutil
import subprocess

CAPTION = re.compile(r"^\s*(figure|fig\.?|table|图|表)\s*([0-9]{1,2}[a-zA-Z]?)\s*[.:|｜、]?", re.I)
DPI = 180


def which(*names):
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    return None


def canonical_label(kind, token):
    match = re.match(r"0*(\d+)([A-Za-z]?)$", str(token or ""))
    if not match:
        return "%s %s" % (kind, token)
    return "%s %d%s" % (kind, int(match.group(1)), match.group(2).lower())


def pdf_pages(pdf, workdir):
    """Read layout coordinates using Poppler or the optional PyMuPDF backend."""
    pages, reason = poppler_pages(pdf)
    if pages:
        return pages, None
    try:
        import fitz
        pages = []
        with fitz.open(pdf) as doc:
            for page in doc:
                lines = []
                for block in page.get_text('dict', flags=0)['blocks']:
                    for line in block.get('lines', []):
                        x0,y0,x1,y1 = line['bbox']
                        text = ''.join(span['text'] for span in line['spans']).strip()
                        if text:
                            lines.append(dict(x0=x0,y0=y0,x1=x1,y1=y1,text=text))
                images = [m['bbox'] for m in page.get_image_info() if m['width'] >= 60 and m['height'] >= 60]
                pages.append(dict(width=page.rect.width, height=page.rect.height, images=images,
                                  lines=sorted(lines, key=lambda line: (line['y0'],line['x0']))))
        return pages, None
    except (ImportError, OSError, ValueError, RuntimeError, AttributeError) as exc:
        return None, '%s; PyMuPDF: %s' % (reason or 'empty bounding boxes', exc)


def poppler_pages(pdf):
    pdftotext = which("pdftotext")
    if not pdftotext:
        return None, "pdftotext not available"
    try:
        proc = subprocess.run([pdftotext, "-bbox", pdf, "-"], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=120)
    except Exception as exc:  # noqa: BLE001
        return None, "pdftotext failed: %s" % exc
    if proc.returncode not in (0, 1):
        return None, "pdftotext exit %d" % proc.returncode
    xml = proc.stdout.decode("utf-8", "replace")
    pages = []
    for page_match in re.finditer(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', xml, re.S):
        width, height, body = float(page_match.group(1)), float(page_match.group(2)), page_match.group(3)
        words = []
        for word in re.finditer(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>',
                                body, re.S):
            words.append({"x0": float(word.group(1)), "y0": float(word.group(2)),
                          "x1": float(word.group(3)), "y1": float(word.group(4)),
                          "text": re.sub(r"\s+", " ", word.group(5)).strip()})
        lines = []
        for word in words:
            if lines and abs(word["y0"] - lines[-1]["y0"]) < 3.0:
                lines[-1]["x1"] = max(lines[-1]["x1"], word["x1"])
                lines[-1]["y1"] = max(lines[-1]["y1"], word["y1"])
                lines[-1]["text"] += " " + word["text"]
            else:
                lines.append(dict(word))
        pages.append({"width": width, "height": height, "lines": lines})
    return pages, None


def crop(pdf, page, box, out_path):
    """Render one page region. box is (x0, y0, x1, y1) in PDF points."""
    pdftoppm = which("pdftoppm")
    if not pdftoppm:
        try:
            import fitz
            with fitz.open(pdf) as doc:
                clip = fitz.Rect(*box) & doc[page - 1].rect
                if clip.is_empty:
                    return None, 'empty figure region'
                os.makedirs(os.path.dirname(out_path), exist_ok=True)
                doc[page - 1].get_pixmap(dpi=DPI, clip=clip, alpha=False).save(out_path)
                return out_path, None
        except (ImportError, OSError, RuntimeError, AttributeError, ValueError, TypeError) as exc:
            return None, 'pdftoppm unavailable; PyMuPDF: %s' % exc
    scale = DPI / 72.0
    x0, y0, x1, y1 = box
    args = [pdftoppm, "-png", "-r", str(DPI), "-f", str(page), "-l", str(page),
            "-x", str(max(0, int(x0 * scale))), "-y", str(max(0, int(y0 * scale))),
            "-W", str(max(16, int((x1 - x0) * scale))), "-H", str(max(16, int((y1 - y0) * scale))),
            "-singlefile", pdf, os.path.splitext(out_path)[0]]
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    try:
        subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180, check=True)
    except Exception as exc:  # noqa: BLE001
        return None, "pdftoppm failed: %s" % exc
    candidate = os.path.splitext(out_path)[0] + ".png"
    return (candidate if os.path.isfile(candidate) else None), None


def figure_top(page, caption_index):
    """Exclude preceding body paragraphs when a clear text/figure gap exists."""
    caption = page["lines"][caption_index]
    for cursor in range(caption_index - 1, 0, -1):
        previous, following = page["lines"][cursor - 1], page["lines"][cursor]
        gap = following["y0"] - previous["y1"]
        words = re.findall(r"[A-Za-z]{2,}", previous["text"])
        prose_boundary = len(words) >= 5 and sum(len(word) for word in words) >= 20
        if gap >= 24.0 and prose_boundary:
            top = min(caption["y0"] - 16.0, previous["y1"] + 6.0)
            return max(0.0, top), "text-gap"
    top = 0.0
    for previous in reversed(page["lines"][:caption_index]):
        if previous["y1"] < caption["y0"] - 6:
            top = previous["y1"]
            break
    if caption["y0"] - top < 70:
        top = max(0.0, caption["y0"] - min(page["height"] * 0.55, 420))
    return top, "text-fallback"


def find_captions(pages):
    found = []
    for number, page in enumerate(pages, 1):
        for index, line in enumerate(page["lines"]):
            match = CAPTION.match(line["text"])
            if not match:
                continue
            if len(line["text"]) < 12:
                continue
            kind = "Figure" if match.group(1).lower().startswith(("fig", "图")) else "Table"
            label = canonical_label(kind, match.group(2))
            caption_text = line["text"]
            previous_line = line
            continuation_count = 0
            for continuation in page["lines"][index + 1:index + 3]:
                if CAPTION.match(continuation["text"]):
                    break
                leading = continuation["y0"] - previous_line["y0"]
                if not 0 < leading <= 20 or abs(continuation["x0"] - line["x0"]) > 8:
                    break
                caption_text += " " + continuation["text"]
                previous_line = continuation
                continuation_count += 1
            top, bbox_method = figure_top(page, index)
            left, right = 0, page['width']
            images = [b for b in page.get('images', []) if 0 <= line['y0']-b[3] <= 60 and b[3]-b[1] > 40]
            if images and kind == 'Figure':
                top = min(b[1] for b in images)
                left, right = min(b[0] for b in images), max(b[2] for b in images)
                for item in page['lines'][:index]:
                    if (top-26 <= item['y0'] <= top and item['x0'] < right and item['x1'] > left and len(item['text']) < 45):
                        top = min(top, item['y0'])
                        left, right = min(left, item['x0']), max(right, item['x1'])
                left, top, right = max(0,left-5), max(0,top-5), min(page['width'],right+5)
                bbox_method = 'embedded-image-union'
            found.append({'label': label, 'caption': caption_text[:500], 'caption_lines': 1 + continuation_count,
                          'page': number, 'page_label': 'p.%d' % number, 'bbox_method': bbox_method,
                          'bbox_pt': [round(v, 1) for v in (left, top, right, line['y0']-2)]})
    return found


def main():
    global DPI
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--materials", default="/input")
    ap.add_argument("--dpi", type=int, default=DPI)
    args = ap.parse_args()

    DPI = args.dpi
    os.makedirs(args.workdir, exist_ok=True)
    pdfs = []
    for root, dirs, files in os.walk(args.materials):
        dirs.sort()
        for name in sorted(files):
            if name.lower().endswith(".pdf"):
                pdfs.append(os.path.join(root, name))

    figures, notes = [], []
    # 1) images that already ship with the case (fig3.png, figure_2.jpg, ...)
    for root, dirs, files in os.walk(args.materials):
        dirs.sort()
        for name in sorted(files):
            if not name.lower().endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff")):
                continue
            match = re.search(r"(?:fig(?:ure)?)[.\s_-]*([0-9]{1,2})", name, re.I)
            if not match:
                continue
            figures.append({"label": canonical_label("Figure", match.group(1)), "caption": "", "page": None,
                            "page_label": "provided image", "bbox_pt": None,
                            "pdf": None, "path": os.path.abspath(os.path.join(root, name)),
                            "rendered": True, "source": "material"})

    for pdf in pdfs:
        pages, error = pdf_pages(pdf, args.workdir)
        if error:
            notes.append("%s: %s" % (os.path.basename(pdf), error))
            continue
        for item in find_captions(pages or []):
            record = dict(item, pdf=os.path.basename(pdf), path=None, rendered=False)
            out = os.path.join(args.workdir, "figures", "%s-p%d-%s.png" %
                               (re.sub(r"\W+", "-", os.path.splitext(os.path.basename(pdf))[0]).strip("-"),
                                item["page"], re.sub(r"\W+", "", item["label"]).lower()))
            rendered, render_error = crop(pdf, item["page"], item["bbox_pt"], out)
            if rendered:
                record["path"] = os.path.abspath(rendered)
                record["rendered"] = True
            elif render_error:
                record["render_error"] = render_error
            figures.append(record)

    toolbox = {"pdftotext": bool(which("pdftotext")), "pdftoppm": bool(which("pdftoppm")),
               "pdftocairo": bool(which("pdftocairo"))}
    next_actions = []
    if figures and not toolbox["pdftoppm"]:
        next_actions.append("Render each bbox with the platform PDF render tool or "
                            "`pdftoppm -png -r 180 -x X -y Y -W W -H H -f PAGE -l PAGE file.pdf out` "
                            "and set figures[].path to the PNG.")
    next_actions.append("Open every rendered crop before use; discard crops that contain body text "
                        "instead of a figure.")

    from deck_integrity import sha
    for item in figures:
        if item.get('rendered') and os.path.isfile(item['path']):
            item['sha256'] = sha(item['path'])
    payload = {"pdfs": [os.path.basename(p) for p in pdfs], "figures": figures,
               "toolbox": toolbox, "notes": notes, "next_actions": next_actions,
               "guidance": "Captions and page boxes are candidates. The agent must confirm each crop "
                           "shows the intended figure and keep the paper caption text unchanged."}
    path = os.path.join(args.workdir, "figures.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print("wrote %s; pdfs=%d figures=%d rendered=%d" %
          (path, len(pdfs), len(figures), sum(1 for f in figures if f.get("rendered"))))


if __name__ == "__main__":
    main()
