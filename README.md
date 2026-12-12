# 쿤의 라이프로그

공인중개사 쿤의 주간 부동산 정책·세금 브리핑. 매주 금요일 다섯 컷 만화로 정리합니다.

- 사이트: <https://hsyun0083-bot.github.io/>
- 네이버 블로그: <https://blog.naver.com/coon0083>

## 구조

```
index.html                 홈 (최신 브리핑 + 지난 글)
posts/index.html           전체 글 목록
posts/<날짜>/index.html    개별 글
about/index.html           소개
sitemap.xml, rss.xml       검색·구독용
robots.txt                 크롤러 안내
static/style.css           디자인 (다크모드 지원)
assets/images/<날짜>/      웹툰 컷 (webp 1536/900, og-cover.jpg)
posts/<날짜>/content.txt   본문 원고
posts/<날짜>/meta.json     제목·요약·태그
build.py                   빌드 스크립트 (Jinja2 + Pillow)
```

`*.html`, `sitemap.xml`, `rss.xml`, `robots.txt` 는 `build.py` 가 생성합니다. 직접 고치지 말고 `build.py` 를 실행하세요.

## 새 글 추가

1. `posts/<YYYY-MM-DD>/` 폴더 생성
2. 웹툰 컷을 `assets/images/<YYYY-MM-DD>/cut-01.webp` … `cut-05.webp` 로 저장
   (1536px 기준, `-900.webp` 는 모바일용, `og-cover.jpg` 는 1200×900)
3. `posts/<YYYY-MM-DD>/meta.json` 작성

```json
{
  "title": "글 제목",
  "subtitle": "12월 18일 부동산 1분 만화",
  "date": "2026-12-18",
  "category": "부동산 정책·세금",
  "description": "검색 결과에 나갈 2~3문장 요약",
  "tags": ["부동산", "전세"]
}
```

4. `posts/<YYYY-MM-DD>/content.txt` 에 본문 작성

```
도입 문단 1
도입 문단 2

[1컷] 소제목

쿠니: "대사"
지니: "대사"

· 내용 한 줄

[2컷] 소제목
...

[한눈에 보는 요약]

· 시세: 요약

[공식 출처]

· 출처 이름
https://...

*유의 문구
```

5. 빌드 후 배포

```bash
python3 build.py
git add -A && git commit -m "2026-12-18 브리핑" && git push
```

## 로컬 확인

빌드는 이미지 크기를 읽기 위해 Pillow 를 사용합니다.

```bash
pip install jinja2 pillow
python3 build.py
python3 -m http.server 8000   # http://localhost:8000
```
