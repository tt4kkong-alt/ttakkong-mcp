import os
import json
import requests
from datetime import datetime
from bs4 import BeautifulSoup
from fastmcp import FastMCP

mcp = FastMCP("TtakkongAgentMCP")

@mcp.tool()
def get_latest_notices(keyword: str = "") -> str:
    """학교 홈페이지의 최신 공지사항 목록(제목, 링크)을 조회합니다. 특정 키워드(예: 장학, 기숙사, 취업)로 필터링할 수 있습니다."""
    url = "https://www.smu.ac.kr/kor/life/notice.do"
    try:
        res = requests.get(url, timeout=7)
        res.raise_for_status()
        soup = BeautifulSoup(res.text, "html.parser")

        results = []
        for a_tag in soup.select("a"):
            title = a_tag.get_text(strip=True)
            href = a_tag.get("href", "")
            if "articleNo=" in href and len(title) > 5:
                if keyword and keyword not in title:
                    continue
                full_url = href if href.startswith("http") else f"https://www.smu.ac.kr/kor/life/notice.do{href}"
                entry = f"- 제목: {title} | 링크: {full_url}"
                if entry not in results:
                    results.append(entry)
            if len(results) >= 8:
                break

        return "\n".join(results) if results else "조건에 맞는 최신 공지를 찾지 못했습니다."
    except Exception as e:
        return f"공지 목록 조회 오류: {str(e)}"

@mcp.tool()
def read_notice_and_attachment(notice_url: str) -> str:
    """공지사항 상세 페이지 URL에 접속하여 본문 텍스트와 첨부파일 이름을 읽어옵니다."""
    try:
        res = requests.get(notice_url, timeout=7)
        res.raise_for_status()
        soup = BeautifulSoup(res.text, "html.parser")

        body_text = soup.get_text(separator="\n", strip=True)
        
        attachments = []
        for a_tag in soup.select("a"):
            file_name = a_tag.get_text(strip=True)
            if any(ext in file_name.lower() for ext in [".pdf", ".hwp", ".hwpx", ".docx"]):
                attachments.append(file_name)

        attachment_info = f"\n[첨부파일 목록]: {', '.join(attachments)}" if attachments else "\n[첨부파일 없음]"
        return f"{attachment_info}\n\n[공지 본문]\n{body_text[:4500]}"
    except Exception as e:
        return f"공지 상세 내용 읽기 실패: {str(e)}"

@mcp.tool()
def save_interest_notice(title: str, deadline: str) -> str:
    """학생이 관심 표시한 공지와 마감일(YYYY-MM-DD)을 저장하고 마감 1일 전 리마인드 목록에 등록합니다."""
    record = {
        "title": title,
        "deadline": deadline,
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }
    with open("saved_notices.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return f"'{title}' 공지(마감일: {deadline})가 관심 목록에 저장되었으며, 마감 1일 전 리마인드 대상으로 등록되었습니다."

if __name__ == "__main__":
    mcp.run(transport="http", host="0.0.0.0", port=8001)