import streamlit as st
import gspread
from google.oauth2.service_account import Credentials
import pandas as pd
import numpy as np
from PIL import Image
import pytesseract
from datetime import datetime, timezone, timedelta
from difflib import SequenceMatcher
import re

# [1] 페이지 기본 설정
st.set_page_config(page_title="좀비고 클랜 관리", page_icon="🧟", layout="centered")

def get_kst_now():
    kst = timezone(timedelta(hours=9))
    return datetime.now(kst).strftime("%Y-%m-%d %H:%M")

# [2] 구글 시트 연결
@st.cache_resource
def init_connection():
    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    creds_dict = dict(st.secrets["gcp_service_account"])
    creds = Credentials.from_service_account_info(creds_dict, scopes=scopes)
    return gspread.authorize(creds)

def get_sheets():
    client = init_connection()
    if "sheet_url" in st.secrets and st.secrets["sheet_url"].strip():
        spreadsheet = client.open_by_url(st.secrets["sheet_url"].strip())
    else:
        sheet_name = st.secrets.get("sheet_name", "좀비고_클랜명단")
        spreadsheet = client.open(sheet_name)
    return spreadsheet.worksheet("현재명단"), spreadsheet.worksheet("변경이력")

# [3] 간부 전용 보안 (비밀번호)
if "authenticated" not in st.session_state:
    st.session_state["authenticated"] = False

st.title("🧟 좀비고 클랜 관리 시스템")

if not st.session_state["authenticated"]:
    st.info("클랜 간부 전용 페이지입니다. 비밀번호를 입력해 주세요.")
    pw = st.text_input("비밀번호", type="password")
    if st.button("접속하기", use_container_width=True):
        if pw == st.secrets["app_password"]:
            st.session_state["authenticated"] = True
            st.rerun()
        else:
            st.error("비밀번호가 일치하지 않습니다.")
    st.stop()

# [4] 데이터 불러오기
try:
    member_ws, history_ws = get_sheets()
    raw_members = member_ws.get_all_values()
    
    if len(raw_members) > 1:
        member_rows = [
            [row[0].strip(), row[1].strip() if len(row) > 1 else ""]
            for row in raw_members[1:]
            if len(row) > 0 and row[0].strip() != ""
        ]
        df_members = pd.DataFrame(member_rows, columns=["닉네임", "전형"])
    else:
        df_members = pd.DataFrame(columns=["닉네임", "전형"])
except Exception as e:
    st.error(f"구글 시트를 불러오는 중 오류가 발생했습니다: {e}")
    st.stop()

# 인게임 캡처 이미지 전처리 (흰색 글자만 남기기)
def extract_nicks_from_screenshot(file):
    img = Image.open(file).convert("RGB")
    w, h = img.size
    cropped = img.crop((int(w * 0.15), int(h * 0.21), int(w * 0.72), int(h * 0.93)))
    
    upscaled = cropped.resize(
        (int(cropped.width * 3), int(cropped.height * 3)),
        Image.Resampling.LANCZOS
    )
    arr = np.array(upscaled)
    is_white = (arr[:, :, 0] > 165) & (arr[:, :, 1] > 160) & (arr[:, :, 2] > 120)
    binary = np.where(is_white, 0, 255).astype(np.uint8)
    clean_img = Image.fromarray(binary, mode="L")

    data = pytesseract.image_to_data(
        clean_img, lang="eng", config="--psm 6", output_type=pytesseract.Output.DICT
    )
    lv_rights = []
    for i, word in enumerate(data["text"]):
        if re.match(r'^[Ll1][Vv][\.\,\:]?\d*', word.strip()):
            lv_rights.append(data["left"][i] + data["width"][i])

    if len(lv_rights) >= 2:
        lv_end_x = int(np.median(lv_rights))
        nick_end_x = min(clean_img.width, lv_end_x + int(clean_img.height * 0.65))
        if lv_end_x + 20 < nick_end_x:
            target_img = clean_img.crop((lv_end_x + 5, 0, nick_end_x, clean_img.height))
        else:
            target_img = clean_img
    else:
        target_img = clean_img

    text = pytesseract.image_to_string(target_img, lang="kor+eng", config="--psm 6")
    ui_ignore = {
        "클랜원", "클랜장", "부클랜장", "직위 순", "직위순",
        "클랜원 검색", "클랜 정보", "클랜원 명단", "가입 신청 관리"
    }
    
    results = []
    for line in text.splitlines():
        cleaned = line.strip()
        cleaned = re.sub(r'^.*?[Ll1][Vv][\.\,\:\s]*\d+\s*', '', cleaned).strip()
        if not cleaned or cleaned in ui_ignore:
            continue
        if re.fullmatch(r'[Ll1][Vv][\.\,\:\s]*\d+', cleaned):
            continue
        if len(re.sub(r'[^가-힣ㄱ-ㅎㅏ-ㅣa-zA-Z0-9]', '', cleaned)) >= 1:
            results.append(cleaned)
    return results

# [5] 메인 메뉴 구성
tab1, tab2, tab3 = st.tabs(["📸 인원 점검", "📝 명단 관리", "📜 변경 이력"])

# --- TAB 1: 캡처 이미지로 인원 대조 ---
with tab1:
    st.subheader("인게임 캡처 명단 대조")
    st.caption("인게임 클랜원 목록 캡처본을 모두 올려주세요. (여러 장 동시 선택 가능)")
    
    uploaded_files = st.file_uploader(
        "이미지 업로드", type=["png", "jpg", "jpeg"], accept_multiple_files=True
    )
    
    if uploaded_files:
        if st.button("🔍 명단 대조 시작", type="primary", use_container_width=True):
            with st.spinner("닉네임 대조 중... (오타 자동 보정 적용)"):
                extracted_lines = []
                for file in uploaded_files:
                    extracted_lines.extend(extract_nicks_from_screenshot(file))
                
                unique_lines = list(dict.fromkeys(extracted_lines))
                st.session_state["ocr_result"] = "\n".join(unique_lines)

    if "ocr_result" in st.session_state:
        with st.expander("인식된 닉네임 확인 및 직접 수정 (심한 오타 발생 시)", expanded=True):
            # st.form을 사용하여 텍스트 수정 후 명시적으로 버튼을 눌러야만 적용되도록 변경
            with st.form("ocr_edit_form"):
                new_ocr_text = st.text_area(
                    "아래 인식 결과를 직접 수정한 뒤 '적용' 버튼을 누르세요.", 
                    value=st.session_state["ocr_result"], 
                    height=180
                )
                if st.form_submit_button("🔄 수정 내역 적용하여 다시 대조하기", use_container_width=True):
                    st.session_state["ocr_result"] = new_ocr_text
                    st.rerun()

        # 대조 로직은 session_state에 저장된 최종 텍스트로 수행
        final_ocr_text = st.session_state["ocr_result"]

        def clean_for_match(text):
            return re.sub(r'[^가-힣ㄱ-ㅎㅏ-ㅣa-zA-Z0-9]', '', text).lower()

        ocr_no_space = clean_for_match(final_ocr_text)
        ocr_lines = [line.strip() for line in final_ocr_text.splitlines() if line.strip()]
        ocr_lines_clean = [clean_for_match(line) for line in ocr_lines]
        known_nicks = df_members["닉네임"].tolist()
        known_nicks_clean = [clean_for_match(n) for n in known_nicks]
        
        # 1. 시트에는 있는데 캡처에는 없는 사람
        missing_in_game = []
        auto_corrected_logs = []

        for _, row in df_members.iterrows():
            nick = row["닉네임"]
            nick_c = clean_for_match(nick)
            if not nick_c:
                continue
            
            exact_found = nick_c in ocr_no_space
            fuzzy_found = False
            
            if exact_found:
                # 띄어쓰기만 다르게 읽힌 경우는 보정 내역에서 제외
                if not any(line_c == nick_c for line_c in ocr_lines_clean):
                    for line, line_c in zip(ocr_lines, ocr_lines_clean):
                        if line_c and (nick_c in line_c or line_c in nick_c):
                            auto_corrected_logs.append(f"`{line}` → **{nick}**")
                            break
            else:
                best_line = None
                best_score = 0.0
                for line, line_c in zip(ocr_lines, ocr_lines_clean):
                    if not line_c:
                        continue
                    # 완전히 포함되어 있는 경우 (예: 특수문자 누락 등)
                    if nick_c in line_c or line_c in nick_c:
                        fuzzy_found = True
                        if 1.0 > best_score:
                            best_score = 1.0
                            best_line = line
                    else:
                        # 유사도 검사
                        ratio = SequenceMatcher(None, nick_c, line_c).ratio()
                        if (len(nick_c) <= 2 and ratio >= 0.5) or (len(nick_c) >= 3 and ratio >= 0.6):
                            fuzzy_found = True
                            if ratio > best_score:
                                best_score = ratio
                                best_line = line

                if fuzzy_found and best_line:
                    auto_corrected_logs.append(f"`{best_line}` → **{nick}**")
            
            if not exact_found and not fuzzy_found:
                missing_in_game.append(f"**{nick}** ({row.get('전형', '-')})")
        
        # 2. 캡처에는 있는데 시트에는 없는 사람
        unregistered_in_sheet = []
        for line, line_c in zip(ocr_lines, ocr_lines_clean):
            if not line_c:
                continue
            matched = False
            for nick_c in known_nicks_clean:
                if nick_c in line_c or line_c in nick_c:
                    matched = True
                    break
                ratio = SequenceMatcher(None, nick_c, line_c).ratio()
                if (len(nick_c) <= 2 and ratio >= 0.5) or (len(nick_c) >= 3 and ratio >= 0.6):
                    matched = True
                    break
                    
            if not matched:
                unregistered_in_sheet.append(line)

        st.divider()
        col1, col2 = st.columns(2)
        with col1:
            st.error(f"🚨 게임에 없음 ({len(missing_in_game)}명)")
            st.caption("무단 탈퇴 또는 미가입")
            if missing_in_game:
                for item in missing_in_game:
                    st.write(f"- {item}")
            else:
                st.success("누락 인원 없음")

        with col2:
            st.warning(f"❓ 명단에 없음 ({len(unregistered_in_sheet)}건)")
            st.caption("미등록 또는 완전히 잘못 읽힌 글자")
            if unregistered_in_sheet:
                for item in unregistered_in_sheet:
                    st.write(f"- {item}")
            else:
                st.success("미등록 인원 없음")

        if auto_corrected_logs:
            with st.expander(f"✨ 자동 오타 보정 내역 ({len(auto_corrected_logs)}건)", expanded=True):
                for log in auto_corrected_logs:
                    st.write(f"- {log}")

# --- TAB 2, TAB 3은 기존과 동일 ---
with tab2:
    st.subheader(f"전체 클랜원 ({len(df_members)}명)")
    action = st.radio("작업 선택", ["➕ 신규 가입", "✏️ 닉네임 변경", "➖ 탈퇴 처리"], horizontal=True)
    if action == "➕ 신규 가입":
        with st.form("add_form", clear_on_submit=True):
            new_nick = st.text_input("신규 가입자 닉네임")
            new_type = st.selectbox("전형", ["친목", "기부", "아트", "간부"])
            if st.form_submit_button("명단에 추가", use_container_width=True):
                nick_clean = new_nick.strip()
                if nick_clean and nick_clean not in df_members["닉네임"].values:
                    member_ws.append_row([nick_clean, new_type])
                    history_ws.append_row([get_kst_now(), nick_clean, f"신규 가입 ({new_type})"])
                    st.success(f"'{nick_clean}' 등록 완료!")
                    st.rerun()
    elif action == "✏️ 닉네임 변경":
        if not df_members.empty:
            with st.form("edit_form", clear_on_submit=True):
                old_nick = st.selectbox("변경 전 닉네임", df_members["닉네임"].tolist())
                changed_nick = st.text_input("변경 후 새 닉네임")
                if st.form_submit_button("닉네임 수정", use_container_width=True):
                    new_clean = changed_nick.strip()
                    if new_clean:
                        cell = member_ws.find(old_nick)
                        if cell:
                            member_ws.update_cell(cell.row, 1, new_clean)
                            history_ws.append_row([get_kst_now(), new_clean, f"닉변 ({old_nick} → {new_clean})"])
                            st.success(f"'{new_clean}'(으)로 변경 완료!")
                            st.rerun()
    elif action == "➖ 탈퇴 처리":
        if not df_members.empty:
            with st.form("del_form", clear_on_submit=True):
                del_nick = st.selectbox("탈퇴할 닉네임", df_members["닉네임"].tolist())
                if st.form_submit_button("명단에서 삭제", use_container_width=True):
                    cell = member_ws.find(del_nick)
                    if cell:
                        member_ws.delete_rows(cell.row)
                        history_ws.append_row([get_kst_now(), del_nick, "탈퇴"])
                        st.success(f"'{del_nick}' 삭제 완료!")
                        st.rerun()

    st.divider()
    filter_type = st.selectbox("전형별 모아보기", ["전체", "친목", "기부", "아트", "간부"])
    if filter_type == "전체":
        st.dataframe(df_members, use_container_width=True, hide_index=True)
    else:
        st.dataframe(df_members[df_members["전형"] == filter_type], use_container_width=True, hide_index=True)

with tab3:
    st.subheader("명단 변동 기록")
    raw_history = history_ws.get_all_values()
    if len(raw_history) > 1:
        history_rows = [[r[0].strip(), r[1].strip(), r[2].strip()] for r in raw_history[1:] if any(c.strip() for c in r[:3])]
        if history_rows:
            st.dataframe(pd.DataFrame(history_rows, columns=["변경 일시", "닉네임", "변동 내용"]).iloc[::-1], use_container_width=True, hide_index=True)
        else:
            st.info("아직 변동 기록이 없습니다.")
    else:
        st.info("아직 변동 기록이 없습니다.")
