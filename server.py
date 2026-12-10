import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from fastmcp import FastMCP

HOST = "0.0.0.0"
PORT = int(os.getenv("PORT", "8001"))
SAVED_NOTICES_PATH = Path(os.getenv("SAVED_NOTICES_PATH", "/app/saved_notices.jsonl"))

DEFAULT_NOTICE_URLS = [
    "https://www.smu.ac.kr/kor/life/notice.do",
    "https://www.smu.ac.kr/smulife/notice.do",
    "https://www.smu.ac.kr/cop/bbs/BBSMSTR_000000000559/selectBoardList.do",
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}

mcp = FastMCP("ttakkong")


def _fetch_html(url: str, timeout: int = 12) -> tuple[str, str]:
    resp = requests.get(url, headers=HEADERS, timeout=timeout)
    resp.raise_for_status()
    if not resp.encoding or resp.encoding.lower() == "iso-8859-1":
        resp.encoding = resp.apparent_encoding or "utf-8"
    return resp.text, resp.url


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _extract_notices_from_html(html: str, base_url: str, limit: int = 15) -> list[dict[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    notices: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    # 1순위: 게시판 테이블 행(tr) 파싱
    for row in soup.select("table tbody tr"):
        link_el = row.select_one("a[href]")
        if not link_el:
            continue
        title = _clean_text(link_el.get_text(" ", strip=True))
        href = (link_el.get("href") or "").strip()
        if not title or len(title) < 2 or not href or href.startswith("javascript:"):
            continue

        full_url = urljoin(base_url, href)
        if full_url in seen_urls:
            continue

        row_text = _clean_text(row.get_text(" ", strip=True))
        date_match = re.search(r"(20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2})", row_text)
        date_str = date_match.group(1) if date_match else ""

        seen_urls.add(full_url)
        notices.append(
            {
                "title": title,
                "url": full_url,
                "date": date_str,
                "board_url": base_url,
            }
        )
        if len(notices) >= limit:
            return notices

    # 2순위: 일반 링크/리스트 기반 fallback
    for link_el in soup.select("a[href]"):
        title = _clean_text(link_el.get_text(" ", strip=True))
        href = (link_el.get("href") or "").strip()
        if len(title) < 6 or not href or href.startswith(("javascript:", "#", "mailto:", "tel:")):
            continue
        if any(k in title for k in ("공지", "장학", "학사", "모집", "안내", "선발", "신청", "특강", "행사")):
            full_url = urljoin(base_url, href)
            if full_url in seen_urls:
                continue
            seen_urls.add(full_url)
            notices.append(
                {
                    "title": title,
                    "url": full_url,
                    "date": "",
                    "board_url": base_url,
                }
            )
            if len(notices) >= limit:
                break

    return notices


@mcp.tool()
def get_latest_notices(
    board_url: str = "",
    keyword: str = "",
    limit: int = 10,
) -> dict[str, Any]:
    """상명대학교 공지사항 목록(제목, 링크, 작성일/안내일)을 조회합니다."""
    safe_limit = max(1, min(int(limit), 30))
    candidate_urls = [board_url.strip()] if board_url and board_url.strip() else DEFAULT_NOTICE_URLS

    collected: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    used_url = ""

    for target_url in candidate_urls:
        try:
            html, final_url = _fetch_html(target_url)
            parsed = _extract_notices_from_html(html, final_url, limit=safe_limit * 2)
            if parsed:
                used_url = final_url
                collected = parsed
                break
        except Exception as exc:
            errors.append({"url": target_url, "error": str(exc)})

    if keyword and keyword.strip():
        kw = keyword.strip().lower()
        collected = [n for n in collected if kw in n["title"].lower() or kw in n["date"].lower()]

    items = collected[:safe_limit]
    return {
        "source_url": used_url or candidate_urls[0],
        "count": len(items),
        "notices": items,
        "errors": errors,
    }


@mcp.tool()
def read_notice_and_attachment(url: str, max_chars: int = 4000) -> dict[str, Any]:
    """공지사항 상세 페이지 URL에 접속해 본문 텍스트와 첨부파일 링크/내용을 읽습니다."""
    parsed_url = urlparse(url.strip())
    if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
        return {"ok": False, "error": "유효한 http/https URL을 입력해 주세요.", "url": url}

    html, final_url = _fetch_html(url.strip())
    soup = BeautifulSoup(html, "html.parser")

    for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        tag.decompose()

    title_el = soup.select_one("h1, h2, h3, .board-view-title, .view_tit, .title")
    title = _clean_text(title_el.get_text(" ", strip=True)) if title_el else _clean_text(soup.title.get_text() if soup.title else "")

    content_el = (
        soup.select_one(".board-view-content, .view_cont, .bbs_view_cont, .board_view, article, main")
        or soup.body
    )
    raw_text = content_el.get_text("\n", strip=True) if content_el else ""
    lines = [_clean_text(line) for line in raw_text.splitlines() if _clean_text(line)]
    body_text = "\n".join(lines)

    attachments: list[dict[str, str]] = []
    for a_tag in soup.select("a[href]"):
        href = (a_tag.get("href") or "").strip()
        label = _clean_text(a_tag.get_text(" ", strip=True))
        full_att_url = urljoin(final_url, href)
        lower_target = f"{label} {full_att_url}".lower()
        if any(
            ext in lower_target
            for ext in (".pdf", ".hwp", ".hwpx", ".doc", ".docx", ".xls", ".xlsx", ".zip", "download", "down.do", "file")
        ):
            attachments.append({"name": label or "첨부파일", "url": full_att_url})

    attachment_texts: list[dict[str, str]] = []
    for att in attachments[:3]:
        att_url = att["url"]
        if any(att_url.lower().endswith(ext) for ext in (".txt", ".csv", ".md", ".json")):
            try:
                r = requests.get(att_url, headers=HEADERS, timeout=10)
                r.raise_for_status()
                attachment_texts.append({"name": att["name"], "text": r.text[:1500]})
            except Exception as exc:
                attachment_texts.append({"name": att["name"], "error": str(exc)})

    safe_max = max(500, min(int(max_chars), 15000))
    return {
        "ok": True,
        "url": final_url,
        "title": title,
        "body": body_text[:safe_max],
        "truncated": len(body_text) > safe_max,
        "attachments": attachments[:10],
        "attachment_texts": attachment_texts,
    }


@mcp.tool()
def save_interest_notice(
    title: str,
    deadline: str,
    url: str = "",
    category: str = "",
    memo: str = "",
) -> dict[str, Any]:
    """관심 표시한 공지와 마감일(YYYY-MM-DD)을 저장합니다."""
    clean_title = _clean_text(title)
    clean_deadline = deadline.strip()
    if not clean_title:
        return {"ok": False, "error": "공지 제목(title)은 비워둘 수 없습니다."}

    try:
        datetime.strptime(clean_deadline, "%Y-%m-%d")
    except ValueError:
        return {
            "ok": False,
            "error": "마감일(deadline)은 YYYY-MM-DD 형식이어야 합니다. (예: 2026-12-20)",
            "received_deadline": clean_deadline,
        }

    SAVED_NOTICES_PATH.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "title": clean_title,
        "deadline": clean_deadline,
        "url": url.strip(),
        "category": _clean_text(category),
        "memo": _clean_text(memo),
        "saved_at": datetime.now(timezone.utc).isoformat(),
    }

    with SAVED_NOTICES_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

    total_count = sum(1 for _ in SAVED_NOTICES_PATH.open("r", encoding="utf-8") if _.strip())
    return {
        "ok": True,
        "saved": record,
        "total_saved_count": total_count,
        "storage_path": str(SAVED_NOTICES_PATH),
    }


if __name__ == "__main__":
    mcp.run(transport="http", host=HOST, port=PORT, path="/mcp")
