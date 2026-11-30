import streamlit as st
import gspread
from google.oauth2.service_account import Credentials
import pandas as pd
from PIL import Image, ImageOps, ImageEnhance
import pytesseract
from datetime import datetime, timezone, timedelta
import re

# [1] 페이지 기본 설정 (모바일 최적화)
st.set_page_config(page_title="좀비고 클랜 관리", page_icon="🧟", layout="centered")

# 한국 시간(KST) 반환 함수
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

# 어떤 기기 비율(아이패드 4:3 ~ 스마트폰 21:9)에서도 잘리지 않는 전처리 함수
def preprocess_clan_screenshot(file):
    img = Image.open(file).convert("RGB")
    w, h = img.size
    # 가로 범위를 넓게 잡아 기기 비율 차이로 닉네임이 잘리는 현상 방지
    cropped = img.crop((int(w * 0.18), int(h * 0.21), int(w * 0.64), int(h * 0.92)))
    gray = ImageOps.grayscale(cropped)
    inverted = ImageOps.invert(gray)
    contrasted = ImageEnhance.Contrast(inverted).enhance(2.0)
    upscaled = contrasted.resize(
        (int(contrasted.width * 2.5), int(contrasted.height * 2.5)),
        Image.Resampling.LANCZOS
    )
    return upscaled

# [5] 메인 메뉴 (3개 탭 구성)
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
            with st.spinner("캡처 화면에서 닉네임만 골라내는 중입니다..."):
                extracted_lines = []
                ui_ignore = {
                    "클랜원", "클랜장", "부클랜장", "직위 순", "직위순",
                    "클랜원 검색", "클랜 정보", "클랜원 명단", "가입 신청 관리"
                }
                for file in uploaded_files:
                    processed_img = preprocess_clan_screenshot(file)
                    text = pytesseract.image_to_string(
                        processed_img, lang="kor+eng", config="--psm 6"
                    )
                    for line in text.splitlines():
                        cleaned = line.strip()
                        # 'Lv.숫자'를 기준점으로 삼아 그 앞의 직위/메뉴 글자를 모두 제거
                        cleaned = re.sub(r'^.*?[Ll1][Vv][\.\,\:\s]*\d+\s*', '', cleaned).strip()
                        
                        if cleaned in ui_ignore:
                            continue
                        if re.fullmatch(r'[Ll1][Vv][\.\,\:\s]*\d+', cleaned):
                            continue
                        if len(re.sub(r'[^가-힣a-zA-Z0-9]', '', cleaned)) >= 1:
                            extracted_lines.append(cleaned)
                
                unique_lines = list(dict.fromkeys(extracted_lines))
                st.session_state["ocr_result"] = "\n".join(unique_lines)

    if "ocr_result" in st.session_state:
        with st.expander("인식된 닉네임 확인 및 직접 수정 (오타 발생 시)"):
            edited_ocr = st.text_area(
                "인식 결과", value=st.session_state["ocr_result"], height=180
            )

        def clean_for_match(text):
            return re.sub(r'[^가-힣a-zA-Z0-9]', '', text)

        ocr_no_space = clean_for_match(edited_ocr)
        ocr_lines = [line.strip() for line in edited_ocr.splitlines() if line.strip()]
        known_nicks = df_members["닉네임"].tolist()
        
        # 1. 시트에는 있는데 캡처에는 없는 사람
        missing_in_game = []
        for _, row in df_members.iterrows():
            nick = row["닉네임"]
            if clean_for_match(nick) not in ocr_no_space:
                missing_in_game.append(f"**{nick}** ({row.get('전형', '-')})")
        
        # 2. 캡처에는 있는데 시트에는 없는 사람
        unregistered_in_sheet = []
        for line in ocr_lines:
            line_clean = clean_for_match(line)
            if line_clean and not any(clean_for_match(nick) == line_clean for nick in known_nicks):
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
            st.caption("미등록 또는 닉변 의심")
            if unregistered_in_sheet:
                for item in unregistered_in_sheet:
                    st.write(f"- {item}")
            else:
                st.success("미등록 인원 없음")

# --- TAB 2: 명단 수정 및 열람 ---
with tab2:
    st.subheader(f"전체 클랜원 ({len(df_members)}명)")
    
    action = st.radio(
        "작업 선택", ["➕ 신규 가입", "✏️ 닉네임 변경", "➖ 탈퇴 처리"], horizontal=True
    )
    
    if action == "➕ 신규 가입":
        with st.form("add_form", clear_on_submit=True):
            new_nick = st.text_input("신규 가입자 닉네임")
            new_type = st.selectbox("전형", ["친목", "기부", "아트", "간부"])
            if st.form_submit_button("명단에 추가", use_container_width=True):
                nick_clean = new_nick.strip()
                if not nick_clean:
                    st.warning("닉네임을 입력해 주세요.")
                elif nick_clean in df_members["닉네임"].values:
                    st.warning("이미 등록된 닉네임입니다.")
                else:
                    member_ws.append_row([nick_clean, new_type])
                    history_ws.append_row([get_kst_now(), nick_clean, f"신규 가입 ({new_type})"])
                    st.success(f"'{nick_clean}' 등록 완료!")
                    st.rerun()

    elif action == "✏️ 닉네임 변경":
        if df_members.empty:
            st.info("등록된 인원이 없습니다.")
        else:
            with st.form("edit_form", clear_on_submit=True):
                old_nick = st.selectbox("변경 전 닉네임", df_members["닉네임"].tolist())
                changed_nick = st.text_input("변경 후 새 닉네임")
                if st.form_submit_button("닉네임 수정", use_container_width=True):
                    new_clean = changed_nick.strip()
                    if not new_clean:
                        st.warning("새 닉네임을 입력해 주세요.")
                    else:
                        cell = member_ws.find(old_nick)
                        if cell:
                            member_ws.update_cell(cell.row, 1, new_clean)
                            history_ws.append_row([get_kst_now(), new_clean, f"닉변 ({old_nick} → {new_clean})"])
                            st.success(f"'{new_clean}'(으)로 변경 완료!")
                            st.rerun()

    elif action == "➖ 탈퇴 처리":
        if df_members.empty:
            st.info("등록된 인원이 없습니다.")
        else:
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
        filtered_df = df_members[df_members["전형"] == filter_type]
        st.dataframe(filtered_df, use_container_width=True, hide_index=True)

# --- TAB 3: 변경 이력 ---
with tab3:
    st.subheader("명단 변동 기록")
    raw_history = history_ws.get_all_values()
    if len(raw_history) > 1:
        history_rows = [
            [
                row[0].strip() if len(row) > 0 else "",
                row[1].strip() if len(row) > 1 else "",
                row[2].strip() if len(row) > 2 else "",
            ]
            for row in raw_history[1:]
            if any(cell.strip() for cell in row[:3])
        ]
        if history_rows:
            df_history = pd.DataFrame(history_rows, columns=["변경 일시", "닉네임", "변동 내용"])
            st.dataframe(df_history.iloc[::-1], use_container_width=True, hide_index=True)
        else:
            st.info("아직 변동 기록이 없습니다.")
    else:
        st.info("아직 변동 기록이 없습니다.")
