#!/usr/bin/env python3
"""Render PPTX with LibreOffice or PowerPoint and report actual preview files."""
import argparse
import glob
import json
import os
import shutil
import subprocess


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pptx")
    ap.add_argument("--slides", type=int, required=True)
    args = ap.parse_args()
    pptx = os.path.abspath(args.pptx)
    outdir = os.path.dirname(pptx)
    pdf = os.path.join(outdir, "presentation.pdf")
    preview = os.path.join(outdir, "preview")
    os.makedirs(preview, exist_ok=True)
    for name in os.listdir(preview):
        if name.lower().endswith(".png"):
            os.remove(os.path.join(preview, name))
    if os.path.isfile(pdf):
        os.remove(pdf)
    renderer, errors = None, []
    office = shutil.which("soffice") or shutil.which("libreoffice")
    if office:
        try:
            subprocess.run([office, "--headless", "--convert-to", "pdf", "--outdir", outdir, pptx],
                           check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
            renderer = "libreoffice"
            pdftoppm = shutil.which("pdftoppm")
            if pdftoppm:
                subprocess.run([pdftoppm, "-png", "-r", "150", pdf, os.path.join(preview, "slide")],
                               check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
        except Exception as exc:
            errors.append(str(exc))
    elif shutil.which("powershell.exe"):
        win_pptx = pptx.replace("/", "\\")
        win_pdf = pdf.replace("/", "\\")
        win_preview = preview.replace("/", "\\")
        script = '$ppt=New-Object -ComObject PowerPoint.Application; try { $p=$ppt.Presentations.Open("%s",$true,$false,$false); $p.SaveAs("%s",32); $p.Export("%s","PNG",1600,900); $p.Close() } finally { $ppt.Quit() }' % (win_pptx, win_pdf, win_preview)
        try:
            proc = subprocess.run(["powershell.exe", "-NoProfile", "-Command", script],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
            if proc.returncode:
                errors.append(proc.stderr.decode("utf-8", errors="replace"))
            else:
                renderer = "powerpoint"
        except Exception as exc:
            errors.append(str(exc))
    else:
        errors.append("no LibreOffice or PowerPoint renderer found")
    pngs = sorted(os.path.join(preview, name) for name in os.listdir(preview)
                  if name.lower().endswith(".png"))
    status = "ok" if renderer and os.path.isfile(pdf) and len(pngs) == args.slides else "failed"
    report = {"renderer": renderer, "status": status, "pdf": pdf if os.path.isfile(pdf) else None,
              "pngs": pngs, "expected_slides": args.slides, "errors": errors,
              "visual_review": "not_performed_by_script"}
    path = os.path.join(outdir, "render_report.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print("wrote %s; renderer=%s pngs=%d status=%s" % (path, renderer, len(pngs), status))
    if status != "ok":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
