import streamlit as pd_stream
import json
import pandas as pd
from database import NarrativeDB
from validator import Validator
import hashlib

# 1. 스트림릿 기본 페이지 레이아웃 세팅
pd_stream.set_page_config(page_title="하드보일드 세계관 데이터 전처리 작업대", layout="wide")

# 2. 시스템 컴포넌트 싱글톤 초기화 (세션 상태 보존)
if "db" not in pd_stream.session_state:
    pd_stream.session_state.db = NarrativeDB()
    # 테스트용 기본 캐릭터 마스터 사전 등록
    pd_stream.session_state.db.add_character("지크프리트", ["지크", "기사단장"])
    pd_stream.session_state.db.add_character("시그룬", ["시그", "그림자"])

if "validator" not in pd_stream.session_state:
    pd_stream.session_state.validator = Validator(pd_stream.session_state.db)

if "table_data" not in pd_stream.session_state:
    pd_stream.session_state.table_data = []

db = pd_stream.session_state.db
validator = pd_stream.session_state.validator

# 3. 사이드바 - 세계관 및 마스터 사전 관리 공간
with pd_stream.sidebar:
    pd_stream.header("⚙️ 엔티티 마스터 사전")
    pd_stream.subheader("현재 등록된 인물")
    pd_stream.write(list(db.character_registry))
    
    new_char = pd_stream.text_input("새 인물 추가")
    new_aliases = pd_stream.text_input("별명/호칭 (쉼표 분리)")
    if pd_stream.button("캐릭터 등록"):
        if new_char:
            aliases_list = [a.strip() for a in new_aliases.split(",") if a.strip()]
            db.add_character(new_char, aliases_list)
            pd_stream.rerun()

# 4. 메인 대시보드 화면 구성
pd_stream.title("⚙️ 다중 엔티티 분할(Entity-Explode) 전처리 작업대")
pd_stream.caption("원고 문장을 인물별(세로)로 분할하고 서사 속성(가로 P/B/K/D)을 동적으로 매핑하는 백엔드 엔진 연동 UI")

# 5. 원고 입력란
raw_scene = pd_stream.text_area(
    "스캔할 소설 원고 단락을 입력하세요",
    placeholder="지크프리트가 시그룬을 위해 마석을 기억해냈다. 바르토는 기사단 규율을 읊조렸다.",
    height=150
)

if pd_stream.button("⚡ 백엔드 전처리 엔진 가동", type="primary"):
    if raw_scene:
        # validator.classify 가 뱉는 JSON 페이로드 로드
        char_info = {name: db.get_aliases(name) for name in db.character_registry}
        parsed_json = validator.classify(raw_scene, char_info)
        pd_stream.session_state.table_data = json.loads(parsed_json)
    else:
        pd_stream.warning("원고를 입력해주세요.")

# 6. 가로·세로 확장 작업대 (인간 검수 보드)
if pd_stream.session_state.table_data:
    pd_stream.subheader("📊 데이터프레임 적재 형태 (최종 작업대)")
    pd_stream.info("💡 기계가 1차 추천한 역할과 서사 속성을 확인하고 필요한 부분만 딸깍 고쳐서 확정하세요.")
    
    # 딕셔너리 리스트를 판다스 데이터프레임으로 변환
    df = pd.DataFrame(pd_stream.session_state.table_data)
    
    # 컬럼 순서 및 네이밍 정리
    df = df[["문장", "연동인물", "역할가이드", "서사속성", "분류"]]
    df.columns = ["소설 원문 (보존)", "연동 엔티티", "역할 가이드 (조사)", "서사 속성 (가로 칸)", "내부 해시 태그"]
    
    # 💥 스트림릿 대화형 데이터 에디터 구동 (드롭다운 가로 매핑 구현)
    edited_df = pd_stream.data_editor(
        df,
        column_config={
            "연동 엔티티": pd_stream.column_config.TextColumn(disabled=True),
            "소설 원문 (보존)": pd_stream.column_config.TextColumn(disabled=True),
            "역할 가이드 (조사)": pd_stream.column_config.SelectboxColumn(
                options=["주체", "대상", "관련", "None"],
                required=True
            ),
            # 💡 네가 요구한 가로 P, B, K, D 속성 칸 마우스 딸깍 셀렉트박스화
            "서사 속성 (가로 칸)": pd_stream.column_config.SelectboxColumn(
                options=["P", "B", "K", "D", "W"],
                required=True
            ),
            "내부 해시 태그": pd_stream.column_config.TextColumn(disabled=True)
        },
        hide_index=True,
        use_container_width=True
    )
    
    # 7. 검수 완료 및 Qdrant DB 적재 액션
    if pd_stream.button("💾 검수 완료 데이터 Qdrant DB에 최종 적재", type="secondary"):
        for _, row in edited_df.iterrows():
            text = row["소설 원문 (보존)"]
            entity = row["연동 엔티티"]
            role = row["역할 가이드 (조사)"]
            attr = row["서사 속성 (가로 칸)"]
            
            # 유니크 문서 ID 생성 (문장 텍스트와 엔티티 조합)
            doc_id = f"doc_{hashlib.md5((text + entity).encode('utf-8')).hexdigest()[:10]}"
            
            # 큐드란트 단일 컬렉션 페이로드 규격에 맞게 적재
            col_target = "world" if attr == "W" else "characters"
            payload_data = {
                "char_name": entity,
                "role": role,
                "attribute": attr
            }
            
            db.add(collection_name=col_target, text=text, doc_id=doc_id, payload=payload_data)
            
        pd_stream.success("🔥 검수된 다중 레이어 벡터 데이터가 Qdrant 하드웨어 공간에 인덱싱 완료되었습니다!")