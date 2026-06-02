import hashlib
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct, Filter, FieldCondition, MatchValue
from embedder import SentenceTransformerEmbedder

class NarrativeDB:
    def __init__(self, storage_path=None):
        print("[NarrativeDB] Qdrant 클라이언트 초기화 시작...")
        # storage_path가 있으면 로컬 디스크 저장, 없으면 테스트용 인메모리(:memory:)로 동작
        if storage_path:
            self.client = QdrantClient(path=storage_path)
        else:
            self.client = QdrantClient(":memory:")
            
        self.embedder = SentenceTransformerEmbedder()
        # all-MiniLM-L6-v2 모델의 아웃풋 규격인 384 차원 세팅
        self.vector_config = VectorParams(size=384, distance=Distance.COSINE)
        
        # 💡 [핵심 변혁] 컬렉션 파편화 지옥을 막기 위해 딱 2개 마스터 컬렉션만 운용
        print("[NarrativeDB] 마스터 컬렉션 세팅 중...")
        for col_name in ["world", "characters"]:
            if not self.client.collection_exists(col_name):
                self.client.create_collection(
                    collection_name=col_name,
                    vectors_config=self.vector_config
                )
                
        self.character_registry = set()  # 시스템에 등록된 캐릭터 본명셋
        self.aliases = {}  # 캐릭터별 호칭/별명 매핑 테이블
        print("[NarrativeDB] 초기화 완료!")

    def add(self, collection_name: str, text: str, doc_id: str, payload: dict = None):
        """
        데이터 저장 시, 엔티티 분할 엔진이 쪼개놓은 메타데이터(char_name, role 등)를
        큐드란트 Payload에 함께 묶어서 저장함.
        """
        vector = self.embedder.embed(text)
        
        # Qdrant 내부 충돌 방지를 위해 doc_id 기반으로 안전한 정수형 포인트 ID 생성
        point_id = int(hashlib.md5(doc_id.encode('utf-8')).hexdigest(), 16) % (10**15)
        
        # 기본 텍스트 데이터 적재
        final_payload = {"text": text, "original_id": doc_id}
        # 💥 [핵심] 조사 파싱 엔진이 보낸 엔티티 전처리 정보(payload) 병합
        if payload:
            final_payload.update(payload)
        
        self.client.upsert(
            collection_name=collection_name,
            points=[
                PointStruct(
                    id=point_id,
                    vector=vector,
                    payload=final_payload
                )
            ]
        )

    def search(self, collection_name: str, query: str, top_k=3, query_filter: Filter = None):
        """
        💡 크로마처럼 무식하게 다 불러와서 거르는 게 아님.
        큐드란트 내장 HNSW 인그래프 필터(query_filter)를 장착하여 메모리 단에서 초고속 매칭.
        """
        vector = self.embedder.embed(query)
        
        results = self.client.search(
            collection_name=collection_name,
            query_vector=vector,
            query_filter=query_filter,  # 👈 특정 인물, 특정 역할 세그먼트만 콕 집어서 탐색
            limit=top_k
        )
        
        if results:
            return [hit.payload["text"] for hit in results if hit.payload]
        return []

    def add_character(self, name: str, aliases: list = None):
        """
        [1단계 마스터 사전 연동] 
        인물 추가 시 컬렉션을 새로 파는 멍청한 짓거리는 이제 끝내고, 레지스트리와 사전에만 등록함.
        """
        if name in self.character_registry:
            return
        
        self.character_registry.add(name)
        self.aliases[name] = aliases if aliases else []

    def update_aliases(self, name: str, aliases: list):
        if name in self.character_registry:
            self.aliases[name] = aliases

    def get_aliases(self, name: str) -> list:
        return self.aliases.get(name, [])

    @property
    def characters(self):
        """
        기존 main.py의 구조(db.characters.keys() 등)가 백엔드 갈아엎었다고 
        에러 뿜으며 터지는 걸 방지하기 위한 하위 호환성 인터페이스
        """
        return {name: {"p": "P", "b": "B", "k": "K", "d": "D"} for name in self.character_registry}