"""Build a student's personal review PDF: questions, answers, points and photos."""

from __future__ import annotations

import base64
import io
import textwrap
from datetime import date

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import Rectangle
from PIL import Image

NAVY = "#1f3864"
BLUE = "#4C78A8"
GRAY = "#555555"
LIGHT = "#eef2f8"
PAGE_W, PAGE_H = 8.27, 11.69   # A4 portrait (inches)


def _wrap(text, width=100):
    text = str(text or "")
    out = []
    for para in text.split("\n"):
        if not para.strip():
            out.append("")
        else:
            out.extend(textwrap.wrap(para, width=width) or [""])
    return "\n".join(out)


def _header(fig, title, subtitle=None):
    fig.add_artist(Rectangle((0, 1 - 1.0 / PAGE_H), 1, 1.0 / PAGE_H,
                             transform=fig.transFigure, facecolor=NAVY,
                             edgecolor="none", zorder=2))
    fig.text(0.5, 1 - 0.33 / PAGE_H, _wrap(title, 65), color="white",
             fontsize=15, fontweight="bold", ha="center", va="center")
    if subtitle:
        fig.text(0.5, 1 - 0.72 / PAGE_H, _wrap(subtitle, 100), color="#d6e2f3",
                 fontsize=9, ha="center", va="center")


def _footer(fig, page_no, total_pages):
    fig.text(0.5, 0.30 / PAGE_H,
             f"AF5353 In-Class Quiz — My Answers & Review  |  Page {page_no} of {total_pages}",
             color="#888888", fontsize=7.5, ha="center", va="center")


def _fmt_result(r):
    if r.get("is_correct") == 1:
        return "Correct"
    if r.get("is_correct") == 0:
        return "Incorrect"
    return "Open / pending"


def _question_lines(ex):
    lines = []
    if ex:
        lines.append(_wrap(ex.get("question", ""), 108))
        items = ex.get("items") or []
        if items and ex.get("qtype") in ("tf_multi", "matching", "multi_text"):
            for it in items:
                lines.append("  - " + _wrap(it, 103).replace("\n", "\n    "))
        opts = ex.get("options") or []
        if opts and ex.get("qtype") in ("mcq", "multi", "matching", "dropdown"):
            for o in opts:
                lines.append(f"  - {o.get('key')}. " + _wrap(o.get("text", ""), 102))
    return "\n".join(lines)


def _draw_photos(fig, photos, top_y, bottom_y=0.75):
    """Draw up to 3 photos in the area from top_y down to bottom_y (inches from top)."""
    photos = photos or []
    if not photos:
        return
    imgs = []
    for p in photos[:3]:
        try:
            raw = base64.b64decode(p.get("data_b64", ""))
            imgs.append((Image.open(io.BytesIO(raw)).convert("RGB"),
                         p.get("filename") or "photo"))
        except Exception:
            continue
    if not imgs:
        return
    n = len(imgs)
    cols = 1 if n == 1 else (2 if n == 2 else 3)
    area_top = top_y + 0.18
    area_bottom = bottom_y
    area_h = max(1.0, PAGE_H - area_top - area_bottom)
    margin = 0.45
    gap = 0.18
    cell_w = (PAGE_W - 2 * margin - gap * (cols - 1)) / cols
    cell_h = area_h
    for idx, (img, fname) in enumerate(imgs):
        row = idx // cols
        col = idx % cols
        x_in = margin + col * (cell_w + gap)
        y_top_in = area_top + row * (cell_h + gap)
        # scale image to fit inside cell preserving aspect (use image size ratio)
        iw, ih = img.size
        ratio = min(cell_w / max(1, iw), cell_h / max(1, ih))
        w_in = iw * ratio
        h_in = ih * ratio
        # if 2 rows needed (only if > cols; we cap 3 so one row), font size small
        left = (x_in + (cell_w - w_in) / 2) / PAGE_W
        bottom = 1 - (y_top_in + (cell_h - h_in) / 2 + h_in) / PAGE_H
        ax = fig.add_axes([left, bottom, w_in / PAGE_W, h_in / PAGE_H])
        ax.imshow(img)
        ax.axis("off")
        fig.text((x_in + cell_w / 2) / PAGE_W,
                 1 - (y_top_in + cell_h + 0.10) / PAGE_H if False else
                 1 - (y_top_in + (cell_h - h_in) / 2 + h_in + 0.12) / PAGE_H,
                 _wrap(fname, 40), fontsize=6.5, color=GRAY, ha="center", va="top")


def build_review_pdf(user, rows, ex_lookup, photos_lookup, total_points,
                     generated=None, lecture=None) -> bytes:
    """Return PDF bytes for the student's review.

    rows: list of response dicts (from db.get_student_responses)
    ex_lookup: dict ex_id -> exercise dict
    photos_lookup: dict (ex_id, user_id) -> list of photo dicts
    lecture: optional lecture label; when given, PDF title shows that lecture
    """
    generated = generated or date.today().strftime("%d %B %Y")
    base_title = "AF5353 In-Class Quiz — My Answers & Review"
    if lecture is not None:
        base_title += f" — Lecture {lecture}"
    buf = io.BytesIO()
    total_pages = 1 + len(rows)  # summary page + one page per response
    page_no = 1
    with PdfPages(buf) as pdf:
        # ---------------- Summary page ----------------
        fig = plt.figure(figsize=(PAGE_W, PAGE_H))
        _header(fig, base_title,
                f"Generated {generated}")
        y = 1.35
        fig.text(0.6 / PAGE_W, 1 - y / PAGE_H,
                 f"Student: {((str(user.get('salutation') or '').strip() + ' ') if user.get('salutation') else '')}{user.get('name', '')}"
                 f"   ({user.get('user_id', '')})",
                 fontsize=12, fontweight="bold", color=NAVY)
        fig.text(0.6 / PAGE_W, 1 - (y + 0.32) / PAGE_H,
                 f"Total points: {total_points}      Submitted answers: {len(rows)}",
                 fontsize=11, color=GRAY)
        y += 0.85
        fig.text(0.6 / PAGE_W, 1 - y / PAGE_H, "Summary of submitted answers",
                 fontsize=11, fontweight="bold", color=NAVY)
        y += 0.32
        if not rows:
            fig.text(0.6 / PAGE_W, 1 - y / PAGE_H,
                     "No submitted answers yet.", fontsize=10, color=GRAY)
        else:
            # header row
            cols_x = [0.55, 1.15, 1.58, 5.55, 7.45]
            for x, t in zip(cols_x, ["Lecture", "Ex", "Title", "Submitted", "Points"]):
                fig.text(x / PAGE_W, 1 - y / PAGE_H, t, fontsize=8.5,
                         fontweight="bold", color=NAVY)
            y += 0.23
            for r in rows:
                if y > PAGE_H - 1.2:
                    _footer(fig, page_no, total_pages)
                    pdf.savefig(fig)
                    plt.close(fig)
                    page_no += 1
                    fig = plt.figure(figsize=(PAGE_W, PAGE_H))
                    _header(fig, base_title,
                            f"Student: {user.get('name', '')} ({user.get('user_id', '')})")
                    y = 1.35
                title = str(r.get("title", ""))[:36]
                row_vals = [str(r.get("lecture", "")), str(r.get("ex_id", "")), title,
                            str(r.get("submitted_at", ""))[:16].replace("T", " "),
                            str(r.get("total_points", 0))]
                for x, v in zip(cols_x, row_vals):
                    fig.text(x / PAGE_W, 1 - y / PAGE_H, v, fontsize=8.2, color="#222222")
                y += 0.25
        _footer(fig, page_no, total_pages)
        pdf.savefig(fig)
        plt.close(fig)

        # ---------------- One page per response ----------------
        for r in rows:
            page_no += 1
            ex = ex_lookup.get(r.get("ex_id")) or {}
            uid = r.get("user_id") or user.get("user_id")
            photos = (photos_lookup or {}).get((r.get("ex_id"), uid), [])
            fig = plt.figure(figsize=(PAGE_W, PAGE_H))
            title = f"Lecture {r.get('lecture', '')} · Exercise {r.get('ex_id', '')} — {r.get('title', '')}"
            _header(fig, title,
                    f"Submitted {str(r.get('submitted_at', ''))[:16].replace('T', ' ')}  |  "
                    f"Result: {_fmt_result(r)}  |  Points: {r.get('total_points', 0)} "
                    f"(participation {r.get('base_points', 0)} + bonus {r.get('bonus_points', 0)})")
            y = 1.28
            fig.text(0.55 / PAGE_W, 1 - y / PAGE_H, "Question", fontsize=10,
                     fontweight="bold", color=NAVY)
            y += 0.25
            qtext = _question_lines(ex) or "(question text not available)"
            # wrap qtext to ~108 chars; split into chunks of 50 lines to stay on page
            q_wrapped = _wrap(qtext, 108)
            q_lines = q_wrapped.split("\n")
            max_q_lines = 22
            if len(q_lines) > max_q_lines:
                q_lines = q_lines[:max_q_lines] + ["... (see app for full question text)"]
            fig.text(0.55 / PAGE_W, 1 - y / PAGE_H, "\n".join(q_lines),
                     fontsize=9, color="#222222", va="top", linespacing=1.35)
            y += 0.20 * len(q_lines) + 0.22
            fig.text(0.55 / PAGE_W, 1 - y / PAGE_H, "Your answer", fontsize=10,
                     fontweight="bold", color=NAVY)
            y += 0.25
            ans_text = r.get("answer_text") or "(no text answer)"
            ans_lines = _wrap(ans_text, 108).split("\n")[:12]
            fig.text(0.55 / PAGE_W, 1 - y / PAGE_H, "\n".join(ans_lines),
                     fontsize=9, color="#222222", va="top", linespacing=1.35)
            y += 0.20 * len(ans_lines) + 0.18
            notes_text = (r.get("notes") or "").strip()
            if notes_text:
                fig.text(0.55 / PAGE_W, 1 - y / PAGE_H, "My notes", fontsize=10,
                         fontweight="bold", color=NAVY)
                y += 0.25
                note_lines = _wrap(notes_text, 108).split("\n")[:10]
                fig.text(0.55 / PAGE_W, 1 - y / PAGE_H, "\n".join(note_lines),
                         fontsize=9, color="#333333", va="top", linespacing=1.35, style="italic")
                y += 0.20 * len(note_lines) + 0.18
            if photos:
                fig.text(0.55 / PAGE_W, 1 - y / PAGE_H,
                         f"Uploaded photo(s): {len(photos)}", fontsize=9,
                         fontweight="bold", color=NAVY)
                y += 0.22
                _draw_photos(fig, photos, top_y=y, bottom_y=0.70)
            _footer(fig, page_no, total_pages)
            pdf.savefig(fig)
            plt.close(fig)
    return buf.getvalue()
