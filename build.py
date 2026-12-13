#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
쿤의 라이프로그 — 정적 블로그 빌드 스크립트
=============================================

새 글 추가 방법
---------------
1. `posts/<YYYY-MM-DD>/` 폴더를 만든다.
2. 그 안에 `content.txt` (본문) 와 `meta.json` (제목·요약·태그 등) 을 둔다.
3. 웹툰 컷 이미지를 `assets/images/<YYYY-MM-DD>/cut-01.webp` … 로 넣는다.
4. `python3 build.py` 를 실행한다.

생성물: index.html, posts/index.html, posts/<slug>/index.html, about/index.html,
404.html, sitemap.xml, rss.xml, robots.txt, .nojekyll

본문 표기 규칙 (content.txt)
---------------------------
- 첫 문단들            → 도입부(리드)
- `[1컷] 제목`          → 소제목 + 해당 번호 컷 이미지
- `쿠니: "..."` `지니: "..."` → 대화 말풍선
- `· 항목`              → 목록
- `[한눈에 보는 요약]`   → 요약 박스
- `[공식 출처]`         → 출처 목록 (`· 이름` 다음 줄에 URL)
- `!audio 파일.mp3 | 제목` → 오디오 플레이어 (`assets/audio/파일.mp3`)
- `!lyrics` … `!end`    → 가사 블록 (`[Verse 1]`, `[Chorus]` 줄은 소제목)
- `*...`                → 맨 아래 유의 문구
"""

import json
import html
import re
import shutil
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9))

CONFIG = {
    "site_name": "쿤의 라이프로그",
    "tagline": "주간 부동산 정책·세금 브리핑",
    "base_url": "https://hsyun0083-bot.github.io",
    "author": "쿤",
    "author_desc": "2025년 공인중개사 자격 취득 · 부동산 정책·세금을 공부하며 매주 정리해 기록합니다.",
    "lang": "ko",
    # 네이버 서치어드바이저에서 받은 인증 코드를 넣으면 <meta> 가 자동 삽입됩니다.
    "naver_site_verification": "12b4abeb760be8107d1d12aa917a213842186af6",
    "google_site_verification": "",
}

IMAGE_WIDTHS = [1536, 900]


# --------------------------------------------------------------------------
# 본문 파싱
# --------------------------------------------------------------------------
def read_blocks(text: str):
    blocks, cur = [], []
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            if cur:
                blocks.append(cur)
                cur = []
            continue
        cur.append(line.strip())
    if cur:
        blocks.append(cur)
    return blocks


CUT_RE = re.compile(r"^\[(\d)컷\]\s*(.+)$")
SPEAKER_RE = re.compile(r"^(쿠니|지니)\s*:\s*(.+)$")
IMG_RE = re.compile(r"^!img\s+(\S+)(?:\s*\|\s*(.+))?$")
AUDIO_RE = re.compile(r"^!audio\s+(\S+)(?:\s*\|\s*(.+))?$")
VERSE_RE = re.compile(r"^\[(.{1,24})\]$")
H2_RE = re.compile(r"^##\s+(.+)$")
H3_RE = re.compile(r"^###\s+(.+)$")
DATE_LINE_RE = re.compile(r"^작성일\s*:")
NUM_RE = re.compile(r"^\d+\.\s*(.+)$")


def esc(s: str) -> str:
    return html.escape(s, quote=False)


def rich(s: str) -> str:
    """이스케이프 + 맨 뒤 유의문구의 법령명 강조."""
    return esc(s)


def _add_lyric_lines(sec, lines):
    """가사 블록 한 덩어리([Verse 1] 같은 라벨 + 여러 줄)를 verse 로 붙인다."""
    lines = [line for line in lines if line.strip()]
    if not lines:
        return
    vm = VERSE_RE.match(lines[0])
    label = ""
    if vm:
        label = vm.group(1).strip()
        lines = lines[1:]
    if label or not sec["verses"]:
        sec["verses"].append({"label": label, "paragraphs": []})
    if lines:
        sec["verses"][-1]["paragraphs"].append(lines)


def parse_post(text: str, slug: str):
    blocks = read_blocks(text)
    sections = []
    lead_paras = []
    mode = "lead"
    src_pending = None

    for block in blocks:
        first = block[0]

        if mode == "lyrics":
            sec = sections[-1]
            stop = len(block)
            for i, line in enumerate(block):
                if line.strip() == "!end":
                    stop = i
                    break
            _add_lyric_lines(sec, block[:stop])
            if stop < len(block):
                mode = "article"
                rest = [line for line in block[stop + 1:] if line.strip()]
                if rest:
                    sections.append({"kind": "para", "text": " ".join(rest)})
            continue

        if mode == "sources":
            sec = sections[-1]
            for line in block:
                if line.startswith("#"):
                    if src_pending is not None:
                        sec["items"].append({"name": src_pending, "url": ""})
                        src_pending = None
                    sec["items"].append({"group": line.lstrip("#").strip()})
                elif line.startswith("http"):
                    if src_pending is not None:
                        sec["items"].append({"name": src_pending, "url": line})
                        src_pending = None
                elif line.startswith("·"):
                    if src_pending is not None:
                        sec["items"].append({"name": src_pending, "url": ""})
                    src_pending = line.lstrip("·").strip()
                elif line.startswith("*"):
                    if src_pending is not None:
                        sec["items"].append({"name": src_pending, "url": ""})
                        src_pending = None
                    sections.append({"kind": "disclaimer", "text": line.lstrip("*").strip()})
                    mode = "done"
            continue

        if mode == "done":
            if sections and sections[-1]["kind"] == "disclaimer":
                sections[-1]["text"] += " " + " ".join(block)
            continue

        m = CUT_RE.match(first)
        if m:
            sections.append(
                {
                    "kind": "cut",
                    "num": int(m.group(1)),
                    "title": m.group(2).strip(),
                    "dialogue": [],
                    "bullets": [],
                }
            )
            mode = "cut"
            continue

        if first.startswith("[") and "요약" in first:
            sections.append({"kind": "summary", "title": "한눈에 보는 요약", "bullets": []})
            mode = "summary"
            continue

        if first.startswith("[") and ("출처" in first or "참고 자료" in first):
            title = "공식 출처" if "출처" in first else "참고 자료"
            sections.append({"kind": "sources", "title": title, "items": []})
            mode = "sources"
            continue

        am = AUDIO_RE.match(first)
        if am:
            sections.append(
                {"kind": "audio", "name": am.group(1), "title": (am.group(2) or "").strip()}
            )
            mode = "article"
            continue

        if first.strip() == "!lyrics":
            sections.append({"kind": "lyrics", "verses": []})
            mode = "lyrics"
            if len(block) > 1:
                _add_lyric_lines(sections[-1], block[1:])
            continue

        im = IMG_RE.match(first)
        if im:
            sections.append(
                {"kind": "image", "name": im.group(1), "alt": (im.group(2) or "").strip()}
            )
            mode = "article"
            continue

        m3 = H3_RE.match(first)
        if m3:
            sections.append({"kind": "h3", "text": m3.group(1).strip()})
            mode = "article"
            continue

        m2 = H2_RE.match(first)
        if m2:
            sections.append({"kind": "h2", "text": m2.group(1).strip()})
            mode = "article"
            continue

        if mode == "lead":
            lead_paras.append(" ".join(block))

        elif mode == "cut":
            sec = sections[-1]
            spoke = False
            for line in block:
                sm = SPEAKER_RE.match(line)
                if sm:
                    sec["dialogue"].append({"who": sm.group(1), "line": sm.group(2).strip()})
                    spoke = True
                elif line.startswith("·"):
                    sec["bullets"].append(line.lstrip("·").strip())
                elif line.startswith("*"):
                    sections.append({"kind": "disclaimer", "text": line.lstrip("*").strip()})
                else:
                    if spoke:
                        sec["dialogue"][-1]["line"] += " " + line
                    elif sec["bullets"]:
                        sec["bullets"][-1] += " " + line
            if any(s["kind"] == "disclaimer" for s in sections[-2:]):
                mode = "done"

        elif mode == "summary":
            sec = sections[-1]
            for line in block:
                if line.startswith("·"):
                    item = line.lstrip("·").strip()
                    mm = re.match(r"^([^:]{1,14}):\s*(.+)$", item)
                    if mm:
                        sec["bullets"].append({"label": mm.group(1).strip(), "text": mm.group(2).strip()})
                    else:
                        sec["bullets"].append({"label": "", "text": item})
                elif line.startswith("*"):
                    sections.append({"kind": "disclaimer", "text": line.lstrip("*").strip()})
                    mode = "done"

        elif mode == "sources":
            sec = sections[-1]
            pending = None
            for line in block:
                if line.startswith("http"):
                    if pending is not None:
                        sec["items"].append({"name": pending, "url": line})
                        pending = None
                elif line.startswith("·"):
                    if pending is not None:
                        sec["items"].append({"name": pending, "url": ""})
                    pending = line.lstrip("·").strip()
                elif line.startswith("*"):
                    if pending is not None:
                        sec["items"].append({"name": pending, "url": ""})
                        pending = None
                    sections.append({"kind": "disclaimer", "text": line.lstrip("*").strip()})
                    mode = "done"
            if pending is not None:
                sec["items"].append({"name": pending, "url": ""})

        elif mode == "article":
            if all(line.startswith("·") for line in block):
                items = [line.lstrip("·").strip() for line in block]
                if sections and sections[-1]["kind"] == "points":
                    sections[-1]["items"].extend(items)
                else:
                    sections.append({"kind": "points", "items": items})
            elif all(NUM_RE.match(line) for line in block):
                sections.append(
                    {"kind": "olist", "items": [NUM_RE.match(line).group(1).strip() for line in block]}
                )
            elif first.startswith("*"):
                sections.append({"kind": "disclaimer", "text": " ".join(block).lstrip("*").strip()})
                mode = "done"
            else:
                sections.append({"kind": "para", "text": " ".join(block)})

    if src_pending is not None and sections and sections[-1]["kind"] == "sources":
        sections[-1]["items"].append({"name": src_pending, "url": ""})

    return lead_paras, sections


def img_src(slug: str, num: int, width: int) -> str:
    return f"/assets/images/{slug}/cut-0{num}-{width}.webp"


def image_size(slug: str, name: str):
    """assets/images/<slug>/<name>-1536.webp 의 실제 픽셀 크기 (없으면 4:3 기본값)."""
    from PIL import Image
    path = ROOT / "assets" / "images" / slug / f"{name}-1536.webp"
    try:
        with Image.open(path) as im:
            return im.size
    except Exception:
        return (1536, 1152)


def img_size(slug: str, num: int):
    """웹툰 컷의 실제 픽셀 크기 (없으면 4:3 기본값)."""
    return image_size(slug, f"cut-0{num}")


def render_article(slug: str, lead_paras, sections, audio_sub: str = "쿤의 라이프로그 · 바로 재생") -> str:
    out = []
    if lead_paras:
        out.append('<div class="lead">')
        for p in lead_paras:
            if DATE_LINE_RE.match(p):
                out.append(f'<p class="date-line">{rich(p)}</p>')
                continue
            cls = "note" if p.startswith("※") else ""
            out.append(f'<p class="{cls}">{rich(p)}</p>' if cls else f"<p>{rich(p)}</p>")
        out.append("</div>")

    for sec in sections:
        k = sec["kind"]

        if k == "cut":
            n = sec["num"]
            iw, ih = img_size(slug, n)
            out.append(f"""
<figure class="cut" id="cut-{n}">
  <picture>
    <source media="(max-width: 640px)" srcset="{img_src(slug, n, 900)} 900w, {img_src(slug, n, 1536)} 1536w" sizes="100vw">
    <img src="{img_src(slug, n, 1536)}" width="{iw}" height="{ih}" loading="lazy" decoding="async"
         alt="{n}컷 웹툰: {esc(sec['title'])}">
  </picture>
</figure>""")
            out.append(
                f'<h2 id="sec-{n}"><span class="cut-label">{n}컷</span>'
                f'<span class="cut-title">{esc(sec["title"])}</span></h2>'
            )
            if sec["dialogue"]:
                out.append('<div class="chat">')
                for d in sec["dialogue"]:
                    who = d["who"]
                    cls = "kun" if who == "쿠니" else "jini"
                    out.append(
                        f'<div class="bubble {cls}"><span class="who">{who}</span>'
                        f'<p>{rich(d["line"])}</p></div>'
                    )
                out.append("</div>")
            if sec["bullets"]:
                out.append("<ul class=\"points\">")
                for b in sec["bullets"]:
                    out.append(f"<li>{rich(b)}</li>")
                out.append("</ul>")

        elif k == "image":
            name = sec["name"]
            iw, ih = image_size(slug, name)
            src1536 = f"/assets/images/{slug}/{name}-1536.webp"
            src900 = f"/assets/images/{slug}/{name}-900.webp"
            out.append(f"""
<figure class="cut">
  <picture>
    <source media="(max-width: 640px)" srcset="{src900} 900w, {src1536} 1536w" sizes="100vw">
    <img src="{src1536}" width="{iw}" height="{ih}" loading="lazy" decoding="async"
         alt="{esc(sec['alt'])}">
  </picture>
</figure>""")

        elif k == "audio":
            src = f"/assets/audio/{sec['name']}"
            out.append('<figure class="audio-player">')
            out.append('  <div class="audio-head">')
            out.append('    <span class="audio-note" aria-hidden="true">♪</span>')
            out.append("    <div>")
            if sec["title"]:
                out.append(f'      <p class="audio-title">{esc(sec["title"])}</p>')
            out.append(f'      <p class="audio-sub">{esc(audio_sub)}</p>')
            out.append("    </div>")
            out.append("  </div>")
            out.append(
                f'  <audio controls preload="metadata">'
                f'<source src="{src}" type="audio/mpeg">'
                f'브라우저가 오디오를 지원하지 않습니다. <a href="{src}">MP3로 듣기</a></audio>'
            )
            out.append("</figure>")

        elif k == "lyrics":
            out.append('<section class="lyrics">')
            out.append('<h2 class="plain"><span class="cut-title">가사</span></h2>')
            out.append('<div class="lyrics-body">')
            for v in sec["verses"]:
                out.append('<div class="lyric-verse">')
                if v["label"]:
                    out.append(f'<p class="lyric-label">{esc(v["label"])}</p>')
                for para in v["paragraphs"]:
                    out.append(
                        '<p class="lyric-lines">' + "<br>".join(esc(line) for line in para) + "</p>"
                    )
                out.append("</div>")
            out.append("</div></section>")

        elif k == "h2":
            out.append(f'<h2 class="plain"><span class="cut-title">{esc(sec["text"])}</span></h2>')

        elif k == "h3":
            out.append(f'<h3>{esc(sec["text"])}</h3>')

        elif k == "points":
            out.append('<ul class="points">')
            for b in sec["items"]:
                out.append(f"<li>{rich(b)}</li>")
            out.append("</ul>")

        elif k == "olist":
            out.append('<ol class="steps">')
            for b in sec["items"]:
                out.append(f"<li>{rich(b)}</li>")
            out.append("</ol>")

        elif k == "para":
            out.append(f'<p>{rich(sec["text"])}</p>')

        elif k == "summary":
            out.append('<section class="summary-box">')
            out.append('<h2 id="summary" class="plain"><span class="cut-title">한눈에 보는 요약</span></h2>')
            out.append('<dl>')
            for b in sec["bullets"]:
                if b["label"]:
                    out.append(f'<dt>{rich(b["label"])}</dt><dd>{rich(b["text"])}</dd>')
                else:
                    out.append(f"<dd>{rich(b['text'])}</dd>")
            out.append("</dl></section>")

        elif k == "sources":
            out.append('<section class="sources">')
            out.append(
                f'<h2 id="sources" class="plain"><span class="cut-title">{esc(sec["title"])}</span></h2>'
            )
            out.append('<ul>')
            for it in sec["items"]:
                if "group" in it:
                    out.append(f'<li class="src-group"><strong>{esc(it["group"])}</strong></li>')
                    continue
                name = esc(it["name"])
                if it["url"]:
                    out.append(f'<li>{name}<a href="{html.escape(it["url"])}" target="_blank" rel="noopener noreferrer">{html.escape(it["url"])}</a></li>')
                else:
                    out.append(f"<li>{name}</li>")
            out.append("</ul></section>")

        elif k == "disclaimer":
            text = esc(sec["text"])
            text = text.replace("국세기본법 제47조의4", "<strong>국세기본법 제47조의4</strong>")
            out.append(f'<p class="disclaimer">{text}</p>')

    return "\n".join(out)


# --------------------------------------------------------------------------
# 메타데이터
# --------------------------------------------------------------------------
def load_posts():
    posts = []
    for meta_path in sorted(ROOT.glob("posts/*/meta.json")):
        folder = meta_path.parent
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        content = (folder / "content.txt").read_text(encoding="utf-8")
        lead, sections = parse_post(content, folder.name)
        meta.setdefault("slug", folder.name)
        meta.setdefault("tags", [])
        meta.setdefault("draft", False)
        meta["lead_text"] = " ".join(lead)
        meta["body"] = render_article(folder.name, lead, sections, meta.get("audio_sub") or "쿤의 라이프로그 · 바로 재생")
        meta["toc"] = [
            {"id": f"sec-{s['num']}", "label": f"{s['num']}컷", "title": s["title"]}
            for s in sections
            if s["kind"] == "cut"
        ]
        if meta["toc"]:
            meta["toc_label"] = (
                "이 글의 다섯 컷" if len(meta["toc"]) == 5 else f"이 글의 {len(meta['toc'])}컷"
            )
        else:
            meta["toc_label"] = ""
        d = datetime.strptime(meta["date"], "%Y-%m-%d").replace(tzinfo=KST)
        meta["dt"] = d
        meta["date_ko"] = f"{d.year}년 {d.month}월 {d.day}일"
        meta["weekday_ko"] = "월화수목금토일"[d.weekday()]
        hero_name = meta.get("hero_image") or "cut-01"
        meta["hero"] = f"/assets/images/{folder.name}/{hero_name}-1536.webp"
        meta["hero_small"] = f"/assets/images/{folder.name}/{hero_name}-900.webp"
        meta["og_image"] = meta.get("og_image") or f"/assets/images/{folder.name}/og-cover.jpg"
        if (ROOT / "assets" / "images" / folder.name / f"{hero_name}-1536.webp").exists():
            meta["hero"] = f"/assets/images/{folder.name}/{hero_name}-1536.webp"
            meta["hero_small"] = f"/assets/images/{folder.name}/{hero_name}-900.webp"
            meta["hero_w"], meta["hero_h"] = image_size(folder.name, hero_name)
            meta["hero_small_w"] = int(round(meta["hero_w"] * 900 / 1536))
            meta["hero_small_h"] = int(round(meta["hero_h"] * 900 / 1536))
        else:
            # 대표 이미지가 없는 글(예: 노래)은 카드에서 색 카드로 대신한다.
            meta["hero"] = None
            meta["hero_small"] = None
            meta["hero_w"] = meta["hero_h"] = meta["hero_small_w"] = meta["hero_small_h"] = 0
        meta["audio"] = next(
            (f"/assets/audio/{s['name']}" for s in sections if s["kind"] == "audio"), None
        )
        if meta["audio"]:
            audio_file = ROOT / meta["audio"].lstrip("/")
            meta["audio_size"] = audio_file.stat().st_size if audio_file.exists() else 0
        meta["url"] = f"/posts/{folder.name}/"
        meta["abs_url"] = CONFIG["base_url"] + meta["url"]
        posts.append(meta)
    posts = [p for p in posts if not p["draft"]]
    posts.sort(key=lambda p: p["dt"], reverse=True)
    return posts


def setup_env():
    env = Environment(
        loader=FileSystemLoader(str(ROOT / "templates")),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.globals["C"] = CONFIG
    env.globals["now"] = datetime.now(KST)
    return env


def write(rel: str, text: str):
    path = ROOT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"  · {rel}")


def main():
    env = setup_env()
    posts = load_posts()
    if not posts:
        sys.exit("posts/ 에 글이 없습니다.")

    latest = posts[0]

    counts = {}
    for p in posts:
        counts[p["category"]] = counts.get(p["category"], 0) + 1

    # 홈 히어로는 계속 부동산 브리핑이 맡는다.
    estate_posts = [p for p in posts if p["category"] == "부동산 정책·세금"]
    hero_post = estate_posts[0] if estate_posts else latest
    estate_rest = [p for p in estate_posts if p is not hero_post]
    music_posts = [p for p in posts if p["category"] == "노래" and p is not hero_post]
    other_posts = [
        p
        for p in posts
        if p is not hero_post and p["category"] not in ("부동산 정책·세금", "노래")
    ]

    # 글 아래 '목록' 카드와 상하단 이동은 같은 갈래 안에서만 잇는다.
    for p in posts:
        p["list_url"] = "/songs/" if p["category"] == "노래" else "/posts/"
        p["list_label"] = "노래" if p["category"] == "노래" else "부동산 글"

    # 1) 글 페이지
    for i, p in enumerate(posts):
        same = [q for q in posts if q["category"] == p["category"]]
        j = same.index(p)
        newer = same[j - 1] if j > 0 else None
        older = same[j + 1] if j + 1 < len(same) else None
        is_song = p["category"] == "노래"
        html_out = env.get_template("post.html").render(
            page_title=f"{p['title']} | {p['subtitle']} · {CONFIG['site_name']}" if p.get("subtitle") else f"{p['title']} · {CONFIG['site_name']}",
            description=p["description"],
            canonical=p["abs_url"],
            og_type="article",
            og_image=CONFIG["base_url"] + p["og_image"],
            og_w=1200,
            og_h=900,
            published=p["dt"].isoformat(),
            modified=p["dt"].isoformat(),
            nav="songs" if is_song else "posts",
            post=p,
            newer=newer,
            older=older,
            tags=p["tags"],
            jsonld=json.dumps(
                {
                    "@context": "https://schema.org",
                    "@type": "BlogPosting",
                    "headline": p["title"],
                    "description": p["description"],
                    "datePublished": p["dt"].isoformat(),
                    "dateModified": p["dt"].isoformat(),
                    "inLanguage": "ko",
                    "image": CONFIG["base_url"] + p["og_image"],
                    "author": {"@type": "Person", "name": CONFIG["author"]},
                    "publisher": {"@type": "Organization", "name": CONFIG["site_name"]},
                    "mainEntityOfPage": {"@type": "WebPage", "@id": p["abs_url"]},
                    "keywords": ", ".join(p["tags"]),
                    "articleSection": p["category"],
                },
                ensure_ascii=False,
                indent=2,
            ),
        )
        write(f"posts/{p['slug']}/index.html", html_out)

    # 2) 메인
    html_out = env.get_template("index.html").render(
        page_title=f"{CONFIG['site_name']} — {CONFIG['tagline']}",
        description="매주 금요일 정리하는 부동산 정책·세금 1분 브리핑. 서울 집값·전세 시세, 공급 대책, 종부세, 대출 규제를 5컷 만화와 함께 읽습니다.",
        canonical=CONFIG["base_url"] + "/",
        og_type="website",
        og_image=CONFIG["base_url"] + hero_post["og_image"],
        og_w=1200,
        og_h=900,
        nav="home",
        posts=posts,
        latest=latest,
        hero_post=hero_post,
        estate_rest=estate_rest,
        music_posts=music_posts,
        other_posts=other_posts,
        jsonld=json.dumps(
            {
                "@context": "https://schema.org",
                "@type": "Blog",
                "name": CONFIG["site_name"],
                "description": CONFIG["tagline"],
                "url": CONFIG["base_url"] + "/",
                "inLanguage": "ko",
                "author": {"@type": "Person", "name": CONFIG["author"]},
                "blogPost": [{"@type": "BlogPosting", "headline": p["title"], "url": p["abs_url"], "datePublished": p["dt"].isoformat()} for p in posts[:10]],
            },
            ensure_ascii=False,
            indent=2,
        ),
    )
    write("index.html", html_out)

    # 3) 부동산 글 목록 (/posts/)
    html_out = env.get_template("posts.html").render(
        page_title=f"부동산 글 · {CONFIG['site_name']}",
        description="매주 금요일 정리하는 부동산 정책·세금 브리핑 모음. 최신 글이 맨 위에 있습니다.",
        canonical=CONFIG["base_url"] + "/posts/",
        og_type="website",
        og_image=CONFIG["base_url"] + hero_post["og_image"],
        og_w=1200,
        og_h=900,
        nav="posts",
        posts=estate_posts,
    )
    write("posts/index.html", html_out)

    # 3-1) 노래 목록 (/songs/)
    html_out = env.get_template("songs.html").render(
        page_title=f"노래 · {CONFIG['site_name']}",
        description="쿤이 직접 만들고 편곡한 노래 모음. 곡을 눌러 바로 들어 보세요.",
        canonical=CONFIG["base_url"] + "/songs/",
        og_type="website",
        og_image=CONFIG["base_url"] + (music_posts[0]["og_image"] if music_posts else hero_post["og_image"]),
        og_w=1200,
        og_h=900,
        nav="songs",
        posts=music_posts,
    )
    write("songs/index.html", html_out)

    # 4) 소개
    html_out = env.get_template("about.html").render(
        page_title=f"소개 · {CONFIG['site_name']}",
        description="쿤의 라이프로그는 부동산 정책과 세금을 매주 정리해 남기는 기록입니다.",
        canonical=CONFIG["base_url"] + "/about/",
        og_type="website",
        og_image=CONFIG["base_url"] + hero_post["og_image"],
        og_w=1200,
        og_h=900,
        nav="about",
        posts=posts,
    )
    write("about/index.html", html_out)

    # 4-1) 방명록 (/guestbook/)
    html_out = env.get_template("guestbook.html").render(
        page_title=f"방명록 · {CONFIG['site_name']}",
        description="쿤의 라이프로그 방명록. 부동산 이야기든 짧은 인사든 편하게 한 줄 남겨 주세요.",
        canonical=CONFIG["base_url"] + "/guestbook/",
        og_type="website",
        og_image=CONFIG["base_url"] + hero_post["og_image"],
        og_w=1200,
        og_h=900,
        nav="guestbook",
    )
    write("guestbook/index.html", html_out)

    # 5) 404
    html_out = env.get_template("404.html").render(
        page_title=f"페이지를 찾을 수 없습니다 · {CONFIG['site_name']}",
        description="요청한 페이지가 없습니다.",
        canonical=CONFIG["base_url"] + "/404.html",
        og_type="website",
        og_image=CONFIG["base_url"] + hero_post["og_image"],
        og_w=1200,
        og_h=900,
        nav="",
    )
    write("404.html", html_out)

    # 6) sitemap / rss / robots / .nojekyll
    urls = [
        (CONFIG["base_url"] + "/", hero_post["dt"] if hero_post else None, "1.0", "weekly"),
        (CONFIG["base_url"] + "/posts/", estate_posts[0]["dt"] if estate_posts else None, "0.8", "weekly"),
        (
            CONFIG["base_url"] + "/songs/",
            music_posts[0]["dt"] if music_posts else None,
            "0.7",
            "weekly",
        ),
        (CONFIG["base_url"] + "/about/", None, "0.5", "yearly"),
        (CONFIG["base_url"] + "/guestbook/", None, "0.5", "weekly"),
    ]
    for p in posts:
        urls.append((p["abs_url"], p["dt"], "0.9", "monthly"))

    sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, dt, prio, freq in urls:
        sm.append("  <url>")
        sm.append(f"    <loc>{loc}</loc>")
        if dt:
            sm.append(f"    <lastmod>{dt.strftime('%Y-%m-%d')}</lastmod>")
        sm.append(f"    <changefreq>{freq}</changefreq>")
        sm.append(f"    <priority>{prio}</priority>")
        sm.append("  </url>")
    sm.append("</urlset>")
    write("sitemap.xml", "\n".join(sm) + "\n")

    def rfc822(dt):
        return dt.astimezone(timezone(timedelta(hours=9))).strftime("%a, %d %b %Y %H:%M:%S +0900")

    rss = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom" xmlns:content="http://purl.org/rss/1.0/modules/content/">',
        "<channel>",
        f"  <title>{esc(CONFIG['site_name'])}</title>",
        f"  <link>{CONFIG['base_url']}/</link>",
        f"  <description>{esc(CONFIG['tagline'])}</description>",
        "  <language>ko</language>",
        f"  <lastBuildDate>{rfc822(latest['dt'] if latest else datetime.now(KST))}</lastBuildDate>",
        f'  <atom:link href="{CONFIG["base_url"]}/rss.xml" rel="self" type="application/rss+xml"/>',
    ]
    for p in posts:
        rss += [
            "  <item>",
            f"    <title>{esc(p['title'])}</title>",
            f"    <link>{p['abs_url']}</link>",
            f'    <guid isPermaLink="true">{p["abs_url"]}</guid>',
            f"    <pubDate>{rfc822(p['dt'])}</pubDate>",
            f"    <category>{esc(p['category'])}</category>",
            f"    <description>{esc(p['description'])}</description>",
        ]
        if p.get("audio"):
            rss.append(
                f'    <enclosure url="{CONFIG["base_url"]}{p["audio"]}" type="audio/mpeg" length="{p["audio_size"]}"/>'
            )
        rss += [
            "  </item>",
        ]
    rss += ["</channel>", "</rss>"]
    write("rss.xml", "\n".join(rss) + "\n")

    robots = f"""User-agent: *
Allow: /

User-agent: Yeti
Allow: /

User-agent: Googlebot
Allow: /

Sitemap: {CONFIG['base_url']}/sitemap.xml
"""
    write("robots.txt", robots)

    (ROOT / ".nojekyll").write_text("", encoding="utf-8")
    print("  · .nojekyll")

    if (ROOT / "static").exists():
        print("결과: https://hsyun0083-bot.github.io/ (글 %d개)" % len(posts))


if __name__ == "__main__":
    main()
