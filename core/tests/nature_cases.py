"""소식 성격 판정 시험 문항(I6). (글, 기대 성격, 기대 출처 이름 | None | ANY).
사용자 실제 브리핑 2번의 7개 항목(전부 '(풍문)'이 붙었던 것)과 같은 유형: 언론 기사, 회사 발표(임상 예비 분석 공개·연구시설 개소),
기관·의원 발표(서한), 세미나 개최, 임상 발표. 그리고 진짜 미확인 글, 리서치, 판단하지 않을 글, 공시.
"""
ANY = object()

PRESS = [
    ("[한국경제] 한빛전자, 북미 데이터센터용 전력모듈 증설 검토", "press", "한국경제"),
    ("한국경제에 따르면 세종바이오는 내년 상반기 미국 법인 설립을 추진 중이다.", "press", "한국경제"),
    ("매일경제 보도: 누리배터리, 유럽 공장 가동률 60%대로 하락", "press", "매일경제"),
    ("[단독] 가람조선, 카타르 LNG선 4척 추가 수주 협상 막바지 - 서울경제", "press", "서울경제"),
    ("연합뉴스) 정부, 반도체 보조금 3조 원 추가 편성 검토", "press", "연합뉴스"),
    ("https://www.hankyung.com/article/2026120412345 삼성전자 HBM4 퀄 테스트 통과 임박", "press", "한국경제"),
    ("이데일리 단독: 동해소재 고체전해질 양산 라인 착공", "press", "이데일리"),
    ("블룸버그는 TSMC가 미국 애리조나 3공장 착공을 앞당긴다고 보도했다.", "press", "블룸버그"),
    ("로이터 통신에 따르면 OPEC+는 감산 연장에 합의했다.", "press", "로이터"),
    ("머니투데이) 한결화학 양극재 판가 협상, 고객사와 이견", "press", "머니투데이"),
    ("조선비즈 기사 — 은하게임즈 신작 사전예약 200만 명 돌파", "press", "조선비즈"),
    ("한경 보도에 따르면 미래반도체는 HBM4 시제품을 고객사에 보냈다.", "press", "한국경제"),
    ("더벨: 대한전력기기 IPO 주관사 선정 착수", "press", "더벨"),
    ("WSJ reported that Nvidia is in talks to invest in a Korean memory startup.", "press", "WSJ"),
    ("세종바이오 미국 법인 설립 https://n.news.naver.com/mnews/article/015/0005012345", "press", None),
]

ANNOUNCE_COMPANY = [
    ("세종바이오, SJ-201 임상 2상 예비 분석 결과 공개. 1차 평가변수 충족.", "announcement", None),
    ("한빛전자, 화성 R&D 연구시설 개소", "announcement", None),
    ("누리배터리는 차세대 46파이 원통형 배터리를 출시했다고 밝혔다.", "announcement", None),
    ("가람조선, 공식 블로그 통해 2027년 수주 목표 15조 원 제시", "announcement", None),
    ("대한전력기기 기업설명회(IR) 12/09 개최 예정", "announcement", None),
    ("삼한테크는 보도자료를 내고 TC본더 신규 고객 확보를 알렸다.", "announcement", None),
    ("동해소재, 미국 법인 설립하고 현지 생산 개시한다고 발표했다.", "announcement", None),
    ("은하게임즈 신작 '스타폴' 글로벌 출시. 회사는 첫 주 매출 120억 원이라고 밝혔다.", "announcement", None),
    ("한결화학, 포스코퓨처엠과 양극재 장기 공급 MOU 체결", "announcement", None),
    ("세종바이오 대표 기자간담회: 내년 기술수출 2건 목표", "announcement", None),
    ("미래반도체, 컨퍼런스콜에서 HBM 매출 비중 40% 언급", "announcement", None),
    ("백두에너지 해상풍력 단지 준공식 개최", "announcement", None),
    ("태성중공업, 무인수상정 시연회를 열었다", "announcement", None),
    ("가람조선 수주 임박설 관련, 회사 측은 '협상 중이나 확정된 바 없다'고 답변", "announcement", None),
]

ANNOUNCE_AGENCY = [
    ("김민수 의원, 반도체특별법 개정안 대표 발의", "announcement", "김민수 의원"),
    ("이정훈 의원실은 금융위에 공매도 전산화 지연 사유를 묻는 서한을 보냈다.", "announcement", "이정훈 의원"),
    ("금융위원회는 밸류업 공시 의무화 방안을 발표했다.", "announcement", "금융위원회"),
    ("산업부, 2차전지 수출 지원 1조 원 정책금융 공급 발표", "announcement", "산업통상자원부"),
    ("한국은행, 기준금리 2.50% 동결 결정", "announcement", "한국은행"),
    ("FDA, 세종바이오 SJ-201 희귀의약품 지정", "announcement", "FDA"),
    ("식약처는 동해바이오 패치형 인슐린 품목허가를 승인했다.", "announcement", "식품의약품안전처"),
    ("국토부, 1기 신도시 재건축 선도지구 발표", "announcement", "국토교통부"),
    ("공정위는 가람조선-태성중공업 합병을 조건부 승인했다.", "announcement", "공정거래위원회"),
    ("기재부 차관 브리핑: 내년 성장률 전망 1.8%", "announcement", "기획재정부"),
    ("미 상무부, 중국산 배터리 소재 관세 25% 부과 발표", "announcement", "미 상무부"),
    ("백악관은 반도체 수출 통제 완화 방안을 공개했다.", "announcement", "백악관"),
    ("연준 FOMC 성명: 기준금리 동결", "announcement", "연준"),
]

EVENT = [
    ("한국배터리산업협회, 12/10 전고체 배터리 세미나 개최", "announcement", None),
    ("세종바이오, ESMO 2026 위성 심포지엄 개최", "announcement", None),
    ("반도체공학회 추계 학술대회 개최 — 11/28", "announcement", None),
    ("대한전력기기 신제품 설명회를 12/12 서울 코엑스에서 연다", "announcement", None),
    ("한국거래소, 코스닥 IR 컨퍼런스 개최", "announcement", "한국거래소"),
    ("누리배터리 기술 포럼 개최, 차세대 음극재 로드맵 공개", "announcement", None),
    ("은하게임즈 지스타 부스 운영, 신작 시연회 진행", "announcement", None),
    ("한빛전자, 북미 고객사 대상 기술 데모데이 개최", "announcement", None),
    ("조선해양플랜트협회, 친환경 선박 포럼 열어", "announcement", None),
    ("미래반도체 투자설명회 12/15 개최", "announcement", None),
    ("동해소재 고객사 초청 기술 세미나를 진행했다", "announcement", None),
]

CLINICAL = [
    ("세종바이오, 미국암학회(AACR)에서 SJ-301 전임상 데이터 발표", "announcement", None),
    ("동해바이오 임상 1상 톱라인 결과 공개: 안전성 확인", "announcement", None),
    ("한미약품, ADA 학회에서 비만 신약 2상 결과 발표", "announcement", None),
    ("세종바이오는 SJ-201 2상 예비 분석에서 1차 평가변수를 충족했다고 밝혔다.", "announcement", None),
    ("바이오텍 A사, ASCO에서 구두 발표 확정", "announcement", None),
    ("임상 3상 중간 결과 발표: ORR 42%", "announcement", None),
    ("에이비엘바이오 ESMO 포스터 발표 예정", "announcement", None),
    ("세종바이오 SJ-201 2상 톱라인 발표 — 주가 +15%", "announcement", None),
    ("유한양행, 렉라자 병용 OS 데이터 학회에서 공개", "announcement", None),
    ("알테오젠 임상 결과 데이터 공개", "announcement", None),
    ("HLB, 간암 신약 3상 최종 결과 발표했다", "announcement", None),
]

UNVERIFIED = [
    ("가람조선 카타르 LNG선 수주 임박설. 확인 필요.", "unverified", None),
    ("업계 얘기로는 한빛전자 북미 2차 물량 협의 중이라고.", "unverified", None),
    ("받글) 누리배터리 유증 철회 검토 중", "unverified", None),
    ("지라시: 세종바이오 기술수출 계약 다음 주 발표", "unverified", None),
    ("시장에서는 대한전력기기 매각설이 돌고 있다.", "unverified", None),
    ("동해소재 대형 고객사 확보했다는 얘기가 돈다", "unverified", None),
    ("카더라: 미래반도체 HBM4 퀄 탈락", "unverified", None),
    ("은하게임즈 피인수설, 중국 게임사 접촉 중이라는 소문", "unverified", None),
    ("삼한테크 대규모 수주 확정이라고 함.", "unverified", None),
    ("업계에 따르면 한결화학이 양극재 라인 일부 가동을 멈춘 것으로 전해진다.", "unverified", None),
    ("태성중공업 경영권 매각 추진설", "unverified", None),
    ("소식통에 따르면 백두에너지 해상풍력 인허가 지연", "unverified", None),
    ("확인되지 않은 루머지만 가람조선 대표 교체 가능성", "unverified", None),
    ("한빛전자 자사주 소각 검토 썰 있음", "unverified", None),
    ("주식 카톡방에 도는 얘기: 누리배터리 유증 가격 하향", "unverified", None),
    ("12/03 한빛전자, 북미 서버 고객과 공급 협상 막바지라는 업계 얘기.", "unverified", None),
]

RESEARCH = [
    ("가람증권: 미래반도체 목표주가 120,000원 유지, 투자의견 매수", "research", "가람증권"),
    ("NH투자증권은 한빛전자 목표가를 52,000원으로 상향했다.", "research", "NH투자증권"),
    ("한국투자증권 반도체 데일리 — HBM 공급 부족 지속", "research", "한국투자증권"),
    ("삼성증권 리포트: 2차전지 업종 비중확대", "research", "삼성증권"),
    ("모건스탠리, SK하이닉스 투자의견 Overweight 유지", "research", "모건스탠리"),
    ("KB증권 연구원은 누리배터리 4분기 영업적자를 200억 원으로 추정했다.", "research", "KB증권"),
    ("키움증권 코멘트) 조선 업종 수주 모멘텀 유효", "research", "키움증권"),
    ("메리츠증권, 은하게임즈 커버리지 개시", "research", "메리츠증권"),
    ("골드만삭스 보고서: 메모리 업황 내년 상반기 정점", "research", "골드만삭스"),
    ("DB금융투자: 한결화학 실적 컨센서스 하회 전망", "research", "DB금융투자"),
    ("iM증권 탐방 노트 — 대한전력기기 수주잔고 4조 원", "research", "iM증권"),
]

NONE = [
    ("코스피 2,512.3 (+0.8%), 외국인 3,200억 원 순매수", None, None),
    ("원/달러 1,388.5원, 미 10년물 4.18%", None, None),
    ("어제 기관 순매수 상위: 한빛전자 380억 원, 대한전력기기 210억 원", None, None),
    ("[속보] 한빛전자, 북미 고객과 4,820억 원 공급계약", None, None),
    ("비트코인 9만 8천 달러 회복.", None, None),
    ("반도체 업종 오늘 강세, 장비주 동반 상승", None, None),
    ("세종바이오 톱라인 발표일(12/10) 앞두고 거래량 평소의 2.3배", None, None),
    ("미 CPI 오늘 밤 22:30, 예상치 3.1%", None, None),
    ("개인 신용융자 잔고 19조 원 돌파.", None, None),
    ("장 시작 전 체크리스트\n1) 한빛전자 공급계약 4,820억 원\n2) 미국 CPI 오늘 밤", None, None),
    ("한국경제 성장률 2%대 회복 전망", None, None),
    ("FOMC 개최를 앞두고 관망세", None, None),
    ("수상한 거래량 급증, 장 막판 동시호가에서 5% 상승", None, None),
    ("증권가에서는 반도체 업종 실적 개선 기대", None, None),
]

DISCLOSURE = [
    ("[한빛전자] 단일판매·공급계약 체결: 서버 전력모듈, 4,820억 원", "disclosure", None),
    ("[누리배터리] 주요사항보고서(유상증자결정) 1,800억 원", "disclosure", None),
    ("한빛전자는 오늘 장 마감 후 4,820억 원 규모 공급계약을 공시했다.", "disclosure", None),
    ("[가람조선] 조회공시 요구(풍문 또는 보도) — 유럽 선사 LNG선 수주설", "inquiry", None),
    ("[파랑소재] 풍문 또는 보도에 대한 해명(미확정): 현재 검토 중이나 확정된 사항 없음", "inquiry", None),
]

GROUPS = {"press": PRESS, "announce_company": ANNOUNCE_COMPANY, "announce_agency": ANNOUNCE_AGENCY, "event": EVENT,
          "clinical": CLINICAL, "unverified": UNVERIFIED, "research": RESEARCH, "none": NONE, "disclosure": DISCLOSURE}
