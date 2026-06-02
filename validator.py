import json
import re
from database import NarrativeDB
from llm import OllamaLLM

class Validator:
    def __init__(self, db_instance):
        self.db = db_instance
        self.llm = OllamaLLM()

    def validate(self, character_name: str, scene: str) -> dict:
        """
        추상화된 DB 메서드를 호출하여 설정 모순 검증 진행
        """
        results = {"status": "pass", "reason": "", "failed_at": None}

        # 1. W 검증
        w_docs = self.db.search("world", scene)
        w_context = w_docs if w_docs else "등록된 특별한 세계관 규칙 없음"

        if w_docs:
            prompt = f"다음 장면이 세계관 설정과 논리적으로 모순되는지 판단해줘.\n세계관 설정: {w_context}\n장면: {scene}\n모순이 있으면 '비정합', 없으면 '정합' 으로만 답해줘."
            result = self.llm.generate(prompt)
            if "비정합" in result:
                results.update({"status": "fail", "reason": result, "failed_at": "W"})
                return results

        if character_name not in self.db.character_registry:
            return results

        # 2. K(지식) 검증
        k_docs = self.db.search_with_filter("characters", scene, char_name=character_name, attr_type="K")
        if k_docs:
            prompt = f"다음 장면이 캐릭터의 기존 지식과 논리적으로 모순되는지 판단해줘.\n지식: {k_docs}\n장면: {scene}\n모순이 있으면 '비정합', 없으면 '정합' 으로만 답해줘."
            result = self.llm.generate(prompt)
            if "비정합" in result:
                results.update({"status": "fail", "reason": result, "failed_at": "K"})
                return results

        # 3. P(성격), B(신념) 검증
        for attr in ["P", "B"]:
            docs = self.db.search_with_filter("characters", scene, char_name=character_name, attr_type=attr)
            if docs:
                prompt = f"다음 장면이 캐릭터 설정과 논리적으로 모순되는지 판단해줘.\n캐릭터 설정: {docs}\n장면: {scene}\n모순이 있으면 '비정합', 없으면 '정합' 으로만 답해줘."
                result = self.llm.generate(prompt)
                if "비정합" in result:
                    results.update({"status": "fail", "reason": result, "failed_at": attr})
                    return results

        return results

    def _parse_role_guide(self, sentence: str, entity: str) -> str:
        """
        [4단계 기믹] 한국어 조사 파싱을 통한 역할 가이드 추출 (주체/대상/관련)
        """
        subject_pattern = re.compile(rf"{re.escape(entity)}(가|이|는|은)\b")
        object_pattern = re.compile(rf"{re.escape(entity)}(를|을|에게|한테)\b")

        if subject_pattern.search(sentence):
            return "주체"
        elif object_pattern.search(sentence):
            return "대상"
        return "관련"

    def _infer_narrative_attribute(self, sentence: str, entity: str) -> str:
        """
        🧠 [신규 가로축 매킹 알고리즘] 
        문장의 서술어와 어조를 분석해 P, B, K, D 중 가장 어울리는 속성을 추천 가이드로 추출
        """
        # 욕망/목적(D) 추적 패턴
        if any(keyword in sentence for keyword in ["싶다", "위해", "바란다", "목적", "노린다", "쫓는다"]):
            return "D"
        # 지식/인지(K) 추적 패턴
        if any(keyword in sentence for keyword in ["알고", "기억", "깨달았다", "배웠다", "이해", "발견"]):
            return "K"
        # 신념/가치관(B) 추적 패턴
        if any(keyword in sentence for keyword in ["정의", "맹세", "결코", "인간은", "의무", "운명"]):
            return "B"
        
        # 기본값은 성격/행동 특성(P)으로 수렴
        return "P"

    def classify(self, scene: str, char_info: dict) -> str:
        """
        🎯 다중 엔티티 분할(세로 Explode) + 속성 매핑(가로 Column 추가) 전처리 엔진
        """
        sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', scene) if s.strip()]
        character_names = list(char_info.keys())
        
        final_data = []

        for sent in sentences:
            detected_entities = []

            # 2단계: 사전 기반 키워드 스캔
            for name in character_names:
                if name in sent:
                    if name not in detected_entities:
                        detected_entities.append(name)
                    continue
                
                aliases = char_info.get(name, [])
                for alias in aliases:
                    if alias in sent:
                        if name not in detected_entities:
                            detected_entities.append(name)
                        break

            match_count = len(detected_entities)

            # 3단계 & 가로 컬럼 확장 가공
            if match_count >= 2:
                # 💥 조건 B: 다중 엔티티 검출 시 인물 수만큼 세로 복제(Clone)
                for entity in detected_entities:
                    role_guide = self._parse_role_guide(sent, entity)
                    attr_guide = self._infer_narrative_attribute(sent, entity) # 가로 칸에 넣을 P/B/K/D 추출
                    
                    final_data.append({
                        "문장": sent,
                        "연동인물": entity,
                        "역할가이드": role_guide,
                        "서사속성": attr_guide,  # 👈 가로로 새로 파인 P, B, K, D 칸
                        "분류": f"{entity}_{role_guide}_{attr_guide}"  # UI 컴포넌트 맵핑용 해시 태그
                    })
            
            elif match_count == 1:
                # 조건 A-1: 단일 인물 검출
                entity = detected_entities[0]
                role_guide = self._parse_role_guide(sent, entity)
                attr_guide = self._infer_narrative_attribute(sent, entity)
                
                final_data.append({
                    "문장": sent,
                    "연동인물": entity,
                    "역할가이드": role_guide,
                    "서사속성": attr_guide,  # 👈 가로로 새로 파인 P, B, K, D 칸
                    "분류": f"{entity}_{role_guide}_{attr_guide}"
                })
            
            else:
                # 조건 A-2: 미검출 시 세계관 레이어 배치
                final_data.append({
                    "문장": sent,
                    "연동인물": "None",
                    "역할가이드": "None",
                    "서사속성": "W",       # 세계관은 속성 칸 자체가 W로 수렴
                    "분류": "W"
                })

        return json.dumps(final_data, ensure_ascii=False)