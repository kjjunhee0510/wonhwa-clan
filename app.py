import streamlit as st
import gspread
from google.oauth2.service_account import Credentials
import pandas as pd
import numpy as np
from PIL import Image, ImageOps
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

# 한 줄씩 닉네임 칸만 분리해 '띄어쓰기 없는 단일 단어(--psm 8)'로 직접 인식하는 함수
def extract_nicks_from_screenshot(file):
    img = Image.open(file).convert("RGB")
    w, h = img.size
    # 상단 재화·검색창, 좌측 메뉴, 우측 상세정보, 하단 인원수 제외
    cropped = img.crop((int(w * 0.21), int(h * 0.22), int(w * 0.64), int(h * 0.91)))
    
    # 3배 확대 후 얇은 획(섀 등)까지 살리면서 초록색 '클랜원'과 어두운 배경 제거
    upscaled = cropped.resize(
        (int(cropped.width * 3), int(cropped.height * 3)),
        Image.Resampling.LANCZOS
    )
    arr = np.array(upscaled)
    r = arr[:, :, 0].astype(int)
    g = arr[:, :, 1].astype(int)
    b = arr[:, :, 2].astype(int)
    is_white = (r > 135) & (g > 135) & (b > 130) & ((g - r) < 35)
    binary = np.where(is_white, 0, 255).astype(np.uint8)
    
    padded_clean = ImageOps.expand(Image.fromarray(binary, mode="L"), border=30, fill=255)
    bin_arr = np.array(padded_clean)

    # 'Lv.숫자' 끝나는 위치를 찾고 그 오른쪽 빈 여백 이후의 닉네임 열만 분리
    lv_data = pytesseract.image_to_data(
        padded_clean, lang="eng", config="--psm 6", output_type=pytesseract.Output.DICT
    )
    lv_rights = []
    words = lv_data["text"]
    for i, word in enumerate(words):
        w_str = word.strip()
        if re.match(r'^[Ll1][Vv][\.\,\:]?\d+$', w_str):
            lv_rights.append(lv_data["left"][i] + lv_data["width"][i])
        elif re.match(r'^[Ll1][Vv][\.\,\:]?$', w_str):
            if i + 1 < len(words) and re.match(r'^\d+$', words[i + 1].strip()):
                lv_rights.append(lv_data["left"][i + 1] + lv_data["width"][i + 1])
            else:
                lv_rights.append(lv_data["left"][i] + lv_data["width"][i] + 35)

    col_ink = np.sum(bin_arr == 0, axis=0)
    if lv_rights:
        scan_x = int(np.median(lv_rights))
        # Lv. 뒤의 빈 공간(ink == 0)이 나오는 지점까지 이동
        while scan_x < bin_arr.shape[1] - 10 and col_ink[scan_x] > 2:
            scan_x += 1
        nick_start_x = max(0, scan_x - 2)
    else:
        # Lv.를 못 찾은 경우에도 첫 번째 열(Lv.)과 두 번째 열(닉네임) 사이 빈 간격으로 분리
        in_cluster = False
        clusters = []
        c_start = 0
        for x in range(bin_arr.shape[1]):
            if col_ink[x] > 2 and not in_cluster:
                in_cluster = True
                c_start = x
            elif col_ink[x] <= 2 and in_cluster:
                in_cluster = False
                if x - c_start > 10:
                    clusters.append((c_start, x))
        nick_start_x = max(0, clusters[1][0] - 5) if len(clusters) >= 2 else 0

    nick_area = bin_arr[:, nick_start_x:]
    if nick_area.shape[1] < 20:
        return []

    # 가로 픽셀 분포를 이용해 클랜원 1명씩 가로 줄 단위로 분리
    row_has_ink = np.sum(nick_area == 0, axis=1) > 0
    # 글자 위아래 점·기호(~ 등)가 끊어지지 않도록 세로 9px 연결
    smoothed_rows = np.convolve(row_has_ink.astype(int), np.ones(9, dtype=int), mode="same") > 0

    segments = []
    in_seg = False
    y_start = 0
    for y, val in enumerate(smoothed_rows):
        if val and not in_seg:
            in_seg = True
            y_start = y
        elif not val and in_seg:
            in_seg = False
            segments.append((y_start, y))
    if in_seg:
        segments.append((y_start, len(smoothed_rows)))

    ui_ignore = {"클랜원", "클랜장", "부클랜장", "직위순", "클랜원검색", "클랜정보", "클랜원명단"}
    results = []
    total_h = nick_area.shape[0]

    for y0, y1 in segments:
        seg_h = y1 - y0
        # 15px 미만 먼지 노이즈 제외
        if seg_h < 15:
            continue
        # 화면 맨 위/아래 스크롤 경계에 걸려 절반만 잘린 줄만 제외
        if (y0 <= 32 or y1 >= total_h - 32) and seg_h < 34:
            continue

        row_strip = nick_area[max(0, y0 - 6):min(total_h, y1 + 6), :]
        strip_col_ink = np.sum(row_strip == 0, axis=0)
        xs = np.where(strip_col_ink > 0)[0]
        if len(xs) == 0:
            continue

        word_crop = row_strip[:, max(0, xs[0] - 4):min(row_strip.shape[1], xs[-1] + 5)]
        word_img = ImageOps.expand(Image.fromarray(word_crop, mode="L"), border=35, fill=255)

        # --psm 8 (단일 단어 모드) + 공백 분할 차단을 통해 처음부터 띄어쓰기 없이 인식
        raw_text = pytesseract.image_to_string(
            word_img,
            lang="kor+eng",
            config="--psm 8 -c tosp_min_sane_kn_sp=100"
        )
        cleaned = "".join(raw_text.split())
        cleaned = re.sub(r'^[Ll1][Vv][\.\,\:]?\d+', '', cleaned)

        if not cleaned or cleaned in ui_ignore:
            continue
        if re.fullmatch(r'\d+/\d+명?', cleaned):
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
            with st.spinner("닉네임을 한 줄씩 정밀 인식해 대조하는 중..."):
                extracted_lines = []
                for file in uploaded_files:
                    extracted_lines.extend(extract_nicks_from_screenshot(file))
                
                unique_lines = list(dict.fromkeys(extracted_lines))
                st.session_state["ocr_result"] = "\n".join(unique_lines)

    if "ocr_result" in st.session_state:
        with st.expander("인식된 닉네임 원본 확인 및 직접 수정"):
            edited_ocr = st.text_area(
                "인식 결과", value=st.session_state["ocr_result"], height=180
            )

        def clean_for_match(text):
            return re.sub(r'[^가-힣ㄱ-ㅎㅏ-ㅣa-zA-Z0-9]', '', text).lower()

        ocr_lines = ["".join(line.split()) for line in edited_ocr.splitlines() if "".join(line.split())]
        ocr_lines_clean = [clean_for_match(line) for line in ocr_lines]
        
        used_ocr_indices = set()
        matched_member_indices = set()
        auto_corrected_logs = []

        # [1단계] 완전 일치 먼저 1:1 매칭
        for m_idx, row in df_members.iterrows():
            nick = "".join(row["닉네임"].split())
            nick_c = clean_for_match(nick)
            if not nick_c:
                continue
            for o_idx, line_c in enumerate(ocr_lines_clean):
                if o_idx in used_ocr_indices or not line_c:
                    continue
                if nick_c == line_c:
                    used_ocr_indices.add(o_idx)
                    matched_member_indices.add(m_idx)
                    if ocr_lines[o_idx] != nick:
                        auto_corrected_logs.append(f"`{ocr_lines[o_idx]}` → **{row['닉네임']}** (기호 보정)")
                    break

        # [2단계] 남은 인원끼리 유사도(오타 보정) 1:1 최적 매칭
        for m_idx, row in df_members.iterrows():
            if m_idx in matched_member_indices:
                continue
            nick = "".join(row["닉네임"].split())
            nick_c = clean_for_match(nick)
            if not nick_c:
                continue

            best_o_idx = None
            best_score = 0.0
            best_reason = ""

            for o_idx, line_c in enumerate(ocr_lines_clean):
                if o_idx in used_ocr_indices or not line_c:
                    continue
                if (len(nick_c) >= 2 and len(line_c) >= 2) and (nick_c in line_c or line_c in nick_c):
                    score = 0.85
                    reason = "부분 일치 보정"
                else:
                    ratio = SequenceMatcher(None, nick_c, line_c).ratio()
                    threshold = 0.5 if len(nick_c) <= 2 else 0.6
                    if ratio >= threshold:
                        score = ratio
                        reason = f"유사도 {int(ratio * 100)}%"
                    else:
                        continue

                if score > best_score:
                    best_score = score
                    best_o_idx = o_idx
                    best_reason = reason

            if best_o_idx is not None:
                used_ocr_indices.add(best_o_idx)
                matched_member_indices.add(m_idx)
                auto_corrected_logs.append(f"`{ocr_lines[best_o_idx]}` → **{row['닉네임']}** ({best_reason})")

        # [3단계] 최종 미매칭 결과 집계
        missing_in_game = []
        for m_idx, row in df_members.iterrows():
            if m_idx not in matched_member_indices:
                missing_in_game.append(f"**{row['닉네임']}** ({row.get('전형', '-')})")

        unregistered_in_sheet = [
            ocr_lines[o_idx]
            for o_idx in range(len(ocr_lines))
            if o_idx not in used_ocr_indices and ocr_lines_clean[o_idx]
        ]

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

        if auto_corrected_logs:
            with st.expander(f"✨ 자동 오타 보정 내역 ({len(auto_corrected_logs)}건) — 잘못 짝지어진 게 없는지 확인하세요", expanded=True):
                for log in auto_corrected_logs:
                    st.write(f"- {log}")

# --- TAB 2: 명단 수정 및 열람 ---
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

# --- TAB 3: 변경 이력 ---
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
