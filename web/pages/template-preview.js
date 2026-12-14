/* Moon Builder Cloud — 템플릿 예시 미리보기
   · 퍼블리시된 라이브 예시가 있는 템플릿은 실제 앱을 iframe으로 보여 준다.
   · 나머지는 템플릿의 title·desc·kind에 맞춘 한국어 예시 데이터로 화면을 그린다.
   외부 의존성 없음. templates.js · dashboard.js가 함께 쓴다. */

const e = value => String(value ?? '').replace(/[&<>"']/g, char =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));

export const KIND_LABEL = {
  dashboard: '대시보드', list: '목록', kanban: '칸반', form: '입력 폼', calendar: '캘린더',
  gallery: '갤러리', landing: '랜딩', pricing: '요금제', quiz: '퀴즈', table: '표',
  timeline: '타임라인', calculator: '계산기', chat: '채팅', links: '링크',
};

/* ── 예시 데이터 ─────────────────────────────────────────────────────── */

const S = {
  'budget-tracker': {
    brand: '월간 가계부', sub: '2026년 12월 · 순액 기준',
    kpis: [['이번 달 수입', '3,200,000원'], ['이번 달 지출', '2,145,800원'], ['남은 돈', '1,054,200원']],
    bars: [['식비', 38], ['주거', 26], ['교통', 12], ['취미', 16], ['기타', 8]],
    cols: ['날짜', '분류', '내용', '금액'],
    rows: [['12-14', '식비', '방배동 김밥', '-7,500'], ['12-13', '교통', '지하철 충전', '-55,000'],
      ['12-12', '주거', '관리비 자동이체', '-186,400'], ['12-11', '수입', '블로그 정산', '+214,000']],
  },
  'todo-planner': {
    brand: '오늘의 할 일', sub: '12월 15일 화요일 · 밀린 일 2개',
    items: [['장보기 목록 정리', '오늘 · 높음', '오늘'], ['세법 2장 요약 노트', '오늘 · 보통', '오늘'],
      ['한능검 오답 복습', '밀린 일 2일', '밀림'], ['관리비 자동이체 확인', '12-16 예정', '예정'],
      ['블로그 글 초안', '12-17 예정', '예정']],
  },
  'habit-tracker': {
    brand: '습관 체크', sub: '운동 연속 6일 · 독서 3일',
    ym: '2026-12',
    events: [['1', '운동'], ['2', '독서'], ['3', '물 2L'], ['5', '운동'], ['6', '독서'], ['8', '운동'],
      ['9', '산책'], ['11', '운동'], ['12', '독서'], ['14', '운동'], ['15', '운동']],
  },
  'pomodoro-focus': {
    brand: '뽀모도로 타이머', sub: '25분 집중 · 5분 휴식',
    fields: [['집중 시간(분)', '25'], ['휴식 시간(분)', '5']],
    out: [['오늘 집중', '2시간 30분'], ['완료 세션', '6회']], unit: '분',
  },
  'reading-log': {
    brand: '독서 기록장', sub: '올해 24권 · 완독 19권',
    items: [['아몬드', '손원평 · 완독'], ['세법 입문', '12월 셋째 주 · 읽는 중'],
      ['회계원리', '완독 · 별 5'], ['어린 왕자', '완독 · 문장 12개']],
  },
  'meal-planner': {
    brand: '주간 식단표', sub: '12월 3주차 · 장보기 8개',
    ym: '2026-12',
    events: [['15', '된장찌개'], ['16', '닭가슴살 샐러드'], ['17', '김치볶음밥'], ['18', '외식'], ['19', '파스타']],
  },
  'simple-crm': {
    brand: '고객 영업 관리', sub: '진행 중 5건 · 이번 주 2건',
    lanes: ['상담', '견적', '계약'],
    items: [['방배동 카페 온날', '9월 상담 · 김사장', 0], ['살롱 도담 리뉴얼', '견적 발송 12-12', 1],
      ['필라테스 결', '계약 완료 12-09', 2], ['이자카야 소반', '메뉴판 견적', 1], ['스튜디오 무늬', '1차 미팅 예정', 0]],
  },
  'project-board': {
    brand: '프로젝트 보드', sub: '이번 주 마감 3건',
    lanes: ['할 일', '진행', '검토'],
    items: [['랜딩 카피 정리', '민지 · 12-16', 0], ['결제 화면 QA', '재명 · 12-15', 1],
      ['요금제 표 수정', '유진 · 12-14', 2], ['후기 섹션 이미지', '민지 · 12-18', 0], ['가입 흐름 점검', '재명 · 12-17', 1]],
  },
  'quote-builder': {
    brand: '견적서·인보이스', sub: '최근 발행 6건 · 이번 달 3건',
    fields: ['거래처', '품목', '수량', '단가'], submit: '견적서 발행',
    out: [['공급가액', '1,200,000원'], ['부가세', '120,000원'], ['합계', '1,320,000원']], done: '견적서를 저장했습니다.',
  },
  'inventory-ledger': {
    brand: '재고 수불부', sub: '이번 달 입출고 96건',
    cols: ['품목', '입고', '출고', '현재고'],
    rows: [['원두 1kg', '24', '21', '3'], ['우유 1L', '60', '54', '6'],
      ['컵 12oz', '500', '318', '182'], ['시럽 750ml', '12', '9', '3']],
  },
  'booking-requests': {
    brand: '예약 요청 관리', sub: '확정 8건 · 대기 2건',
    ym: '2026-12',
    events: [['15', '김민지 14:00'], ['16', '박우진 11:00'], ['18', '이서연 16:30'], ['19', '정지혜 10:00']],
  },
  'landing-page': {
    brand: '서비스 랜딩', sub: '한 페이지 · 전환 3.4%',
    hero: ['서비스 랜딩', '말로 쓰면, 앱이 됩니다.', '3분이면 링크가 생기고 결제와 로그인까지 붙습니다.'],
    cta: ['무료로 시작', '데모 보기'],
    items: [['프롬프트 한 줄', '필요한 화면을 문장으로 적으면 앱이 만들어집니다.'],
      ['DB·로그인 기본 제공', '표와 계정을 따로 만들지 않아도 됩니다.'],
      ['퍼블리시 한 번', '주소가 생기고 그대로 공유할 수 있습니다.']],
  },
  'saas-pricing': {
    brand: '요금제 비교', sub: '월간 결제 기준 · VAT 별도',
    plans: [['Free', '0원', '앱 3개 · 크레딧 20'], ['Pro', '29,000원', '앱 30개 · 크레딧 300'],
      ['Studio', '99,000원', '앱 무제한 · 크레딧 1,500']],
    feats: ['DB·로그인 포함', '커스텀 주소', '팀 초대'],
  },
  'support-desk': {
    brand: '고객 문의함', sub: '열린 문의 3건 · 오늘 답변 5건',
    items: [['결제가 두 번 됐어요', '#1042 · 김민지 · 12-14', '답변 필요'],
      ['로그인이 안 됩니다', '#1041 · 박우진 · 12-14', '진행'],
      ['요금제 변경 문의', '#1038 · 이서연 · 12-13', '완료'],
      ['앱 주소를 바꾸고 싶어요', '#1035 · 정지혜 · 12-12', '완료']],
  },
  'feature-requests': {
    brand: '기능 요청 보드', sub: '누적 요청 32건 · 반영 9건',
    lanes: ['접수', '검토', '반영'],
    items: [['엑셀 내보내기', '추천 24', 0], ['다크 모드', '추천 18', 1],
      ['팀 권한 세분화', '추천 11', 1], ['주간 요약 메일', '추천 9', 2]],
  },
  'portfolio': {
    brand: '포트폴리오', sub: '최근 작업 4개 · 문의 2건',
    items: [['스튜디오 무늬', '브랜드 사이트 · 2026'], ['온날 카페', '메뉴·스탬프 앱'],
      ['공간집 인테리어', '사례 갤러리'], ['모아 초대장', '모바일 초대장']],
  },
  'linktree': {
    brand: '링크 모음', sub: '이번 주 클릭 214회',
    items: [['인스타그램', '@moon.note'], ['네이버 블로그', '세무·리뷰 1,200편'],
      ['유튜브', '먹거리 리뷰'], ['이메일', '문의하기']],
  },
  'ai-chat': {
    brand: 'AI 챗 화면', sub: '대화 3개 · 토큰 1,240',
    msgs: [['bot', '무엇을 도와드릴까요?'], ['me', '이번 달 지출 요약해 줘'],
      ['bot', '12월 지출은 2,145,800원입니다. 식비가 지난달보다 18% 늘었어요.']],
    chips: ['이번 주 내역', '고정비 목록', '저장하기'],
  },
  'survey-form': {
    brand: '설문·피드백', sub: '응답 42건 · 평균 4.3점',
    fields: ['이름', '만족도 (1~5)', '가장 좋았던 점', '개선할 점'], submit: '응답 보내기',
    done: '응답을 저장했습니다. 감사합니다.', out: [['응답', '42건'], ['평균', '4.3점']],
  },
  'shop-orders': {
    brand: '상품 주문 폼', sub: '오늘 주문 18건 · 준비 4건',
    items: [['시그니처 원두 200g', '12,000원 · 재고 24'], ['드립백 5개입', '9,000원 · 재고 8'],
      ['머그컵', '15,000원 · 품절'], ['선물 포장', '2,000원']],
  },
  'quiz-builder': {
    brand: '퀴즈 게임', sub: '10문항 · 평균 7.4점',
    q: '부가세 신고 기한은 언제일까요?',
    options: ['매월 10일', '분기 다음 달 25일', '6월 30일', '12월 31일'], answer: 1,
    why: '일반과세자는 분기마다 다음 달 25일까지 신고합니다.',
  },
  'vocab-cards': {
    brand: '단어 복습 카드', sub: '오늘 12장 · 헷갈린 카드 4장',
    q: 'consider', options: ['고려하다', '건설하다', '소비하다', '확인하다'], answer: 0,
    why: 'consider = 고려하다. 헷갈린 카드는 3일 뒤 다시 나옵니다.',
  },
  'study-planner': {
    brand: '공부 계획표', sub: '계획 6시간 · 실제 4시간 20분',
    ym: '2026-12',
    events: [['15', '세법 2장'], ['16', '회계 1장'], ['17', '세법 문제'], ['18', '모의고사']],
  },
  'course-tracker': {
    brand: '강의 진도표', sub: '전체 36% · 이번 주 3단원',
    items: [['세법 1강 · 총칙', '완료 8/8', '완료'], ['세법 2강 · 소득세', '4/9 진행', '진행'],
      ['회계 1강 · 재무제표', '2/6 진행', '진행'], ['부동산학개론', '0/12', '대기']],
  },
  'guestbook': {
    brand: '방명록', sub: '글 48개 · 오늘 3개',
    items: [['민지', '오늘도 화이팅! 🍀', '12-14'], ['우진', '블로그 잘 보고 갑니다', '12-13'],
      ['지혜', '사진이 너무 좋아요', '12-11'], ['인호', '다음 글도 기대할게요', '12-10']],
  },
  'meetup-rsvp': {
    brand: '모임 참석 관리', sub: '12월 20일 토요일 7시 · 정원 8명',
    hero: ['모임 참석', '12월 20일 토요일 7시', '합정 소반 · 8명 정원 · 참석 5명'],
    items: [['김민지', '참석 · 동반 1'], ['박우진', '참석'], ['이서연', '대기 1번']],
  },
  'club-board': {
    brand: '동호회 게시판', sub: '글 76개 · 새 댓글 4개',
    items: [['12월 정기 모임 공지', '공지 · 12-12', '고정'], ['러닝 코스 후기', '후기 · 12-10', ''],
      ['회비 납부 안내', '공지 · 12-05', ''], ['새 회원 인사', '인사 · 12-03', '']],
  },
  'club-polls': {
    brand: '모임 투표', sub: '진행 중 1개 · 참여 9명',
    fields: ['안건', '후보 날짜', '마감일'], submit: '투표 만들기', done: '투표를 만들었습니다.',
    out: [['12-20 토요일', '6표'], ['12-21 일요일', '3표'], ['미정', '1표']],
  },
  'tax-calculator': {
    brand: '세무 계산기', sub: '부가세 · 원천세 · 간이소득세',
    fields: [['공급가액', '1000000'], ['부가세율(%)', '10']],
    out: [['부가세', '100,000원'], ['합계', '1,100,000원']], unit: '원',
  },
  'work-hours': {
    brand: '근무시간 계산기', sub: '이번 주 32시간 · 예상 급여 1,024,000원',
    ym: '2026-12',
    events: [['15', '09:00–18:00'], ['16', '09:00–18:00'], ['17', '10:00–19:00'], ['18', '휴가']],
  },
  'split-expenses': {
    brand: '모임 비용 정산', sub: '4명 · 총 90,000원',
    items: [['김민지', '58,000원 결제', '받을 돈'], ['박우진', '32,000원 결제', '낼 돈 8,000원'],
      ['이서연', '0원', '낼 돈 14,000원'], ['정지혜', '0원', '낼 돈 12,000원']],
  },
  'trip-itinerary': {
    brand: '여행 일정표', sub: '12월 20~22일 · 예산 32만원',
    items: [['09:20', '방배역 출발', '2호선 → KTX'], ['12:40', '강릉 도착', '렌터카 인수'],
      ['14:00', '점심 · 초당순두부', '예산 32,000'], ['16:30', '경포 해변', '숙소 체크인 17:00']],
  },
  'unit-converter': {
    brand: '단위 환산', sub: '길이 · 무게 · 평수 · 온도',
    fields: [['값', '32'], ['기준', '평']],
    out: [['제곱미터', '105.8㎡'], ['평', '32평']], unit: '평',
  },
  'income-tax-estimator': {
    brand: '종합소득세 경비방식 비교', sub: '2026년 귀속 · 5월 신고',
    fields: [['연 매출', '48000000'], ['업종경비율(%)', '18']],
    out: [['업종경비율 방식', '3,120,000원'], ['장부 방식', '5,480,000원']], unit: '원',
  },
  'freelance-withholding': {
    brand: '프리랜서 원천세 정산장', sub: '12월 4건 · 원천세 합계 161,700원',
    cols: ['거래처', '지급액', '원천세 3.3%', '실지급'],
    rows: [['온날 카페', '1,200,000', '39,600', '1,160,400'], ['살롱 도담', '800,000', '26,400', '773,600'],
      ['공간집', '2,500,000', '82,500', '2,417,500'], ['스튜디오 무늬', '400,000', '13,200', '386,800']],
  },
  'rental-yield': {
    brand: '실질 임대수익률 비교', sub: '보증금·공실·대출이자 반영',
    fields: [['보증금', '300000000'], ['월세', '1200000'], ['대출이자', '320000']],
    out: [['실질 수익률', '3.1%'], ['연 순수익', '9,760,000원']], unit: '원',
  },
  'loan-repayment': {
    brand: '대출 상환 비교표', sub: '원리금균등 vs 원금균등',
    fields: [['대출금', '320000000'], ['금리(%)', '4.2'], ['기간(년)', '30']],
    out: [['원리금균등 월', '1,565,000원'], ['원금균등 첫 달', '1,842,000원']], unit: '원',
  },
  'subscription-score': {
    brand: '청약 가점 나침반', sub: '84점 만점 · 무주택 8년',
    fields: [['무주택 기간(년)', '8'], ['부양가족(명)', '2'], ['통장 가입(년)', '12']],
    out: [['예상 가점', '44점'], ['84점까지', '6년']], unit: '점',
  },
  'acquisition-cost': {
    brand: '주택 매수 총비용', sub: '취득세·농특세·등기비 포함',
    fields: [['매매가', '620000000'], ['전용면적(㎡)', '59']],
    out: [['취득세', '12,400,000원'], ['총비용', '638,900,000원']], unit: '원',
  },
  'capital-gains-tax': {
    brand: '주택 양도세 미리보기', sub: '1세대1주택 비과세 판정',
    fields: [['양도가', '780000000'], ['취득가', '520000000'], ['보유 기간(년)', '6']],
    out: [['1세대1주택', '비과세 검토'], ['예상 양도세', '0원']], unit: '원',
  },
  'vat-checklist': {
    brand: '부가세 신고 준비표', sub: '1기 확정신고 · 마감 D-10',
    items: [['매출·매입 세금계산서 합계', '마감 D-10', '진행'], ['신용카드 매출전표 정리', '마감 D-10', '진행'],
      ['현금영수증 발급 내역', '완료', '완료'], ['간이과세자 여부 확인', '갱신 필요', '확인']],
  },
  'payroll-deduction': {
    brand: '월급 실수령액 명세서', sub: '부양가족 2명 · 4대보험 반영',
    fields: [['월 급여', '3200000'], ['부양가족(명)', '2']],
    out: [['4대보험', '286,000원'], ['실수령액', '2,782,000원']], unit: '원',
  },
  'yearend-refund': {
    brand: '연말정산 환급 미리보기', sub: '총급여 3,840만원 · 3건 입력',
    fields: ['총급여', '소득공제 항목', '세액공제 항목'], submit: '예상 환급 계산',
    out: [['예상 환급액', '412,000원'], ['미비 서류', '1건']], done: '예상 환급액 412,000원입니다.',
  },
  'freelance-milestones': {
    brand: '외주 검수·수금 보드', sub: '진행 5건 · 미수 320만원',
    lanes: ['계약금', '중도금', '잔금'],
    items: [['온날 카페 메뉴판', '계약금 입금 12-02', 0], ['필라테스 시간표', '검수 요청 12-13', 1],
      ['스튜디오 무늬', '잔금 청구 12-11', 2], ['이자카야 소반', '검수 대기', 1], ['모아 초대장', '계약금 청구', 0]],
  },
  'mrr-churn': {
    brand: '구독 매출·해지 분석실', sub: '12월 · MRR 428만원',
    kpis: [['MRR', '4,280,000원'], ['해지율', '2.1%'], ['신규', '18건']],
    bars: [['신규', 64], ['확장', 38], ['축소', 22], ['해지', 14]],
    cols: ['고객', '요금제', 'MRR', '상태'],
    rows: [['온날 카페', 'Pro', '48,000', '유지'], ['살롱 도담', 'Studio', '99,000', '확장'],
      ['이자카야 소반', 'Pro', '48,000', '해지 예정'], ['공간집', 'Free', '0', '전환 대기']],
  },
  'receivable-dunning': {
    brand: '미수금 독촉 대장', sub: '미수 4건 · 456만원',
    cols: ['거래처', '금액', '연체일', '단계'],
    rows: [['온날 카페', '1,200,000', '32일', '2차 독촉'], ['브릿지 어학원', '640,000', '12일', '1차 안내'],
      ['공간집', '2,400,000', '7일', '입금 확인'], ['이자카야 소반', '320,000', '61일', '내용증명']],
  },
  'tax-invoice-ledger': {
    brand: '세금계산서 발행·입금 대장', sub: '12월 4건 · 미입금 1건',
    cols: ['발행일', '거래처', '금액', '입금'],
    rows: [['12-10', '온날 카페', '1,200,000', '일치'], ['12-05', '살롱 도담', '800,000', '미입금'],
      ['11-28', '공간집', '2,400,000', '일치'], ['11-20', '브릿지 어학원', '640,000', '부분']],
  },
  'rate-card': {
    brand: '프리랜서 단가 설계기', sub: '월 80시간 · 간접비 40만원',
    fields: [['월 가용시간', '80'], ['월 간접비', '400000'], ['목표 마진(%)', '35']],
    out: [['시간 단가', '68,000원'], ['8시간 견적', '544,000원']], unit: '원',
  },
  'vendor-compare': {
    brand: '협력사 견적 비교표', sub: '견적·납기·품질 가중 점수',
    cols: ['협력사', '견적', '납기', '점수'],
    rows: [['한빛인쇄', '1,240,000', '7일', '84'], ['대성기획', '1,180,000', '12일', '79'],
      ['모아디자인', '1,420,000', '5일', '88'], ['공간집', '1,300,000', '9일', '81']],
  },
  'contract-expiry': {
    brand: '계약 갱신 캘린더', sub: '해지 통보 기한 포함',
    ym: '2026-12',
    events: [['15', '서버 계약 해지 통보'], ['20', '사무실 임대 만료'], ['28', '보험 갱신'], ['31', '도메인 자동갱신']],
  },
  'expense-claims': {
    brand: '팀 경비 승인 보드', sub: '이번 달 12건 · 반려 2건',
    lanes: ['제출', '승인', '반려'],
    items: [['택시비 24,000', '한도 초과 · 김민지', 0], ['팀 회식 268,000', '영수증 첨부', 1],
      ['문구 32,000', '승인 완료', 2], ['숙박 180,000', '한도 초과', 0]],
  },
  'meeting-actions': {
    brand: '회의 후속 액션 노트', sub: '12-14 회의 · 액션 4개',
    items: [['결제 화면 다음 주 화요일 배포', '재명 · 12-16', '진행'],
      ['요금제 문구 민지가 수정', '민지 · 12-15', '진행'],
      ['후기 섹션 이미지 교체', '유진 · 12-18', '대기'],
      ['다음 안건: 가입 흐름', '12-22 회의', '제안']],
  },
  'proposal-tracker': {
    brand: '제안서 회신 트래커', sub: '발송 4건 · 회신 1건',
    items: [['온날 카페 제안서', '회신 없음 · 3일 경과', '후속'], ['브릿지 어학원', '회신 완료 · 12-12', '완료'],
      ['공간집', '자료 요청', '진행'], ['살롱 도담', '발송 12-14', '대기']],
  },
  'class-enrollment': {
    brand: '클래스 정원·대기 관리실', sub: '오늘 4개 클래스',
    items: [['기구 필라테스 5:1 · 오전', '정원 8 · 신청 8 · 대기 2', '마감'],
      ['영어 회화 중급', '신청 6/8', '모집'], ['세법 스터디', '신청 9/12', '모집'],
      ['필라테스 입문', '신청 5/8', '모집']],
  },
  'waitlist-board': {
    brand: '홀 웨이팅 보드', sub: '대기 3팀 · 평균 20분',
    lanes: ['대기', '호출', '착석'],
    items: [['3명 · 18:20 접수', '예상 25분', 0], ['2명 · 18:32 접수', '예상 15분', 0],
      ['4명 · 18:05 접수', '호출함', 1], ['2명 · 17:50', '착석 완료', 2]],
  },
  'treatment-history': {
    brand: '살롱 시술 기록부', sub: '이번 주 18명 · 재방문 12명',
    items: [['김민지', '발레아쥬 · 12-10 · 6주 후', '완료'], ['박우진', '커트 · 12-02 · 4주 후', '완료'],
      ['이서연', '펌 · 11-21 · 8주 후', '예정'], ['정지혜', '네일 · 12-13 · 4주 후', '완료']],
  },
  'reorder-alert': {
    brand: '안전재고 발주 알리미', sub: '오늘 발주 2건',
    cols: ['품목', '현재고', '소진 예상', '발주'],
    rows: [['원두 1kg', '3', '2일 후', '오늘'], ['우유 1L', '6', '3일 후', '오늘'],
      ['컵 12oz', '182', '21일 후', '-'], ['시럽 750ml', '3', '5일 후', '-']],
  },
  'daily-close': {
    brand: '매장 일일 마감장', sub: '12월 14일 · 현금 차액 0원',
    fields: ['현금 매출', '카드 매출', '현금 시재'], submit: '마감 저장',
    out: [['현금 차액', '0원'], ['총 매출', '842,000원']], done: '차액 0원 · 마감 완료했습니다.',
  },
  'channel-mix': {
    brand: '배달·홀 실매출 비교', sub: '12월 14일 · 실매출 84만원',
    kpis: [['오늘 실매출', '842,000원'], ['배달 비중', '38%'], ['수수료', '64,200원']],
    bars: [['홀', 62], ['배달', 38], ['포장', 12], ['예약', 8]],
    cols: ['채널', '매출', '수수료', '실매출'],
    rows: [['홀', '520,000', '0', '520,000'], ['배달', '320,000', '64,200', '255,800'],
      ['포장', '66,200', '0', '66,200'], ['예약', '-', '-', '-']],
  },
  'custom-order': {
    brand: '주문제작 접수대', sub: '이번 주 6건 · 제작 3건',
    fields: ['주문자', '옵션', '희망 수령일', '요청 사항'], submit: '주문 접수',
    out: [['추가금', '12,000원'], ['제작 가능일', '12-22']], done: '제작 가능일 12-22로 접수했습니다.',
  },
  'returns-desk': {
    brand: '반품·교환 데스크', sub: '이번 주 7건 · 환불 2건',
    lanes: ['접수', '회수', '환불'],
    items: [['사이즈 교환 · 온날', '12-14 접수', 0], ['파손 · 살롱', '사진 확인 중', 0],
      ['단순 변심', '회수 예정 12-16', 1], ['환불 완료 · 공간집', '12-12', 2]],
  },
  'popup-checklist': {
    brand: '팝업스토어 오픈 플래너', sub: '오픈 D-12 · 예산 62% 집행',
    items: [['장소 계약', '완료 · 12-01', '완료'], ['간판·집기 발주', '진행 · 12-16', '진행'],
      ['재고 120개 준비', '대기', '대기'], ['SNS 공지', '오픈 D-5', '대기']],
  },
  'loyalty-rfm': {
    brand: '단골 고객 리텐션 보드', sub: '12월 · 단골 418명',
    kpis: [['단골', '418명'], ['30일 재방문', '62%'], ['이탈 위험', '27명']],
    bars: [['VIP', 18], ['충성', 34], ['신규', 28], ['이탈', 20]],
    cols: ['고객', '등급', '최근 방문', '다음 방문'],
    rows: [['김민지', 'VIP', '12-13', '12-27'], ['박우진', '충성', '12-08', '12-22'],
      ['이서연', '신규', '12-14', '-'], ['정지혜', '이탈 위험', '10-30', '연락']],
  },
  'shorts-script': {
    brand: '숏폼 대본 타임라인', sub: '30초 · 쇼츠 1편',
    items: [['0–3초', '훅 · “템플릿 93개, 다 눌러보세요”', '훅'], ['3–12초', '화면 녹화 · 예시 미리보기', '본문'],
      ['12–25초', '비교 · 라이브 예시 10개', '본문'], ['25–30초', 'CTA · 지금 만들어 보기', 'CTA']],
  },
  'sponsor-deal': {
    brand: '협찬 단가·정산 노트', sub: '12월 4건 · 실수령 1,199,000원',
    cols: ['브랜드', '노출 단가', '2차 사용', '실수령'],
    rows: [['온날 카페', '450,000', '90,000', '327,000'], ['살롱 도담', '380,000', '76,000', '276,000'],
      ['이자카야 소반', '520,000', '104,000', '378,000'], ['공간집', '300,000', '60,000', '218,000']],
  },
  'newsletter-ab': {
    brand: '뉴스레터 A/B 실험실', sub: '12월 2주차 · 발송 2,400명',
    lanes: ['A안', 'B안', '결과'],
    items: [['제목: “템플릿 93개”', '오픈율 41%', 0], ['제목: “3분이면 링크”', '오픈율 48%', 1],
      ['승자 B안', '클릭 12.4%', 2]],
  },
  'content-calendar': {
    brand: '채널별 발행 캘린더', sub: '12월 · 목표 16편',
    ym: '2026-12',
    events: [['15', '블로그 · 세법'], ['16', '인스타 · 카페'], ['18', '유튜브 · 쇼츠'], ['20', '블로그 · 후기']],
  },
  'ad-creative': {
    brand: '광고 소재 성과판', sub: '이번 주 4개 소재 · ROAS 3.2',
    cols: ['소재', 'CTR', 'CPC', '판정'],
    rows: [['메뉴판 A', '3.8%', '180', '유지'], ['초대장 B', '2.1%', '240', '교체'],
      ['인테리어 C', '4.6%', '150', '증액'], ['치과 D', '1.4%', '310', '중단']],
  },
  'utm-builder': {
    brand: 'UTM 캠페인 링크 대장', sub: '이번 달 12개 링크',
    fields: ['캠페인', '매체', '소재'], submit: '링크 만들기',
    out: [['생성 링크', 'utm_source=instagram'], ['전환', '18건']],
    done: 'utm_source=instagram&utm_medium=post&utm_campaign=dec 링크를 만들었습니다.',
  },
  'influencer-crm': {
    brand: '크리에이터 협업 보드', sub: '진행 4건 · 이번 달 정산 2건',
    lanes: ['섭외', '납품', '정산'],
    items: [['민지 · 뷰티', '섭외 확정 12-12', 0], ['우진 · 먹거리', '시안 검수', 1],
      ['지혜 · 일상', '납품 완료', 2], ['인호 · 리뷰', '회신 대기', 0]],
  },
  'prompt-library': {
    brand: '프롬프트 보관실', sub: '자산 18개 · 이번 주 4개 수정',
    items: [['가계부 생성 프롬프트', 'v4 · 점수 4.6', '자산'], ['랜딩 카피 프롬프트', 'v2 · 점수 4.1', '자산'],
      ['세법 문제 생성', 'v7 · 점수 4.8', '자산'], ['보고서 요약', 'v1 · 점수 3.4', '초안']],
  },
  'ai-eval-board': {
    brand: 'AI 블라인드 채점 보드', sub: '4축 · 블라인드 12개',
    cols: ['모델', '정확도', '톤', '판정'],
    rows: [['A 모델', '4.5', '4.2', '채택'], ['B 모델', '4.1', '4.6', '보류'],
      ['C 모델', '3.8', '3.4', '제외'], ['D 모델', '4.4', '4.0', '비교']],
  },
  'shot-list': {
    brand: '컷플랜 촬영 콘티', sub: '컷 4개 · 촬영 12-16',
    items: [['01', '외관 · 24mm · 오전', '장소'], ['02', '메뉴 클로즈업 · 50mm', '음식'],
      ['03', '손님 인터뷰 · 35mm', '인터뷰'], ['04', '마감 인사 · 24mm', '엔딩']],
  },
  'ats-pipeline': {
    brand: '채용 파이프라인', sub: '지원 24명 · 통과율 21%',
    lanes: ['서류', '면접', '최종'],
    items: [['김민지 · 프론트', '3일 체류', 0], ['박우진 · 백엔드', '면접 12-16', 1],
      ['이서연 · 디자인', '과제 검토', 1], ['정지혜 · PM', '처우 협의', 2]],
  },
  'wrong-answer-note': {
    brand: '3회 복습 오답노트', sub: '오답 24개 · 오늘 복습 5개',
    items: [['부가세 신고 기한', '개념 혼동 · 1일차', '복습'], ['원천세 3.3% 계산', '계산 실수 · 3일차', '복습'],
      ['양도세 비과세 요건', '조건 누락 · 7일차', '완료'], ['4대보험 요율', '암기 부족 · 1일차', '복습']],
  },
  'changelog-page': {
    brand: '제품 업데이트 소식', sub: '구독자 214명',
    items: [['v0.9', '템플릿 예시 미리보기 · 12-15', '신규'], ['v0.8', '1단계 파트너·리퍼럴 · 12-12', ''],
      ['v0.7', '요금제·크레딧 화면 개편 · 12-06', '']],
  },
  'onboarding-checklist': {
    brand: '입사 첫 달 온보딩', sub: '진행률 62% · 남은 항목 4개',
    items: [['계정·메일 생성', '완료 · 12-01', '완료'], ['노트북 지급', '완료 · 12-01', '완료'],
      ['팀 워크숍 안내', '진행 · 12-16', '진행'], ['첫 배포', '대기', '대기']],
  },
  'retro-board': {
    brand: '스프린트 회고 보드', sub: '12월 2주차 · 참여 5명',
    lanes: ['유지', '문제', '시도'],
    items: [['배포 자동화', '유지 · 4표', 0], ['QA 시간 부족', '문제 · 6표', 1],
      ['주간 데모', '시도 · 3표', 2], ['문서 최신화', '문제 · 2표', 1]],
  },
  'study-attendance': {
    brand: '스터디 출석·벌금 장부', sub: '8회차 · 벌금 9,000원',
    cols: ['이름', '출석', '지각', '벌금'],
    rows: [['김민지', '8', '0', '0원'], ['박우진', '7', '1', '3,000원'],
      ['이서연', '6', '0', '6,000원'], ['정지혜', '8', '0', '0원']],
  },
  'club-dues': {
    brand: '동아리 회비 수납장', sub: '12월 · 4명 중 2명 미납',
    cols: ['이름', '12월', '11월', '미납'],
    rows: [['김민지', '납부', '납부', '0원'], ['박우진', '납부', '미납', '20,000원'],
      ['이서연', '미납', '미납', '40,000원'], ['정지혜', '납부', '납부', '0원']],
  },
  'reading-club': {
    brand: '북클럽 이달의 책', sub: '12월 · 참여 9명',
    items: [['12월 · 아몬드', '발제 김민지 · 한줄평 12개', '이달'], ['1월 후보 · 세법 입문', '투표 9표', '투표'],
      ['2월 후보 · 어린 왕자', '투표 6표', '투표'], ['3월 후보 · 회계원리', '투표 4표', '투표']],
  },
  'glossary': {
    brand: '브랜드 번역 용어집', sub: '용어 128개 · 승인 96개',
    cols: ['원어', '권장 표기', '금지 표현'],
    rows: [['dashboard', '대시보드', '대쉬보드'], ['template', '템플릿', '템플렛'],
      ['publish', '퍼블리시', '배포하기'], ['credit', '크레딧', '포인트']],
  },
  'one-on-one': {
    brand: '팀원별 1:1 면담 노트', sub: '이번 달 4명 · 다음 주 1명',
    items: [['김민지 · 12-09', '약속 3/3 이행 · 다음 1-06', '완료'], ['박우진 · 12-11', '약속 2/3 · 다음 12-24', '진행'],
      ['이서연 · 12-13', '일정 조정 필요', '대기'], ['정지혜 · 12-20 예정', '안건: 이직 준비', '예정']],
  },

  /* 업종 템플릿 — 라이브 예시가 있어 썸네일·설명에만 쓴다. */
  'cafe-landing': {
    brand: '온날 카페', sub: '방배동 스페셜티 로스터리',
    items: [['에스프레소', '4,500원'], ['핸드드립', '6,500원'], ['시그니처 라떼', '6,800원']],
  },
  'salon-landing': {
    brand: '살롱 도담', sub: '헤어 · 네일 예약',
    items: [['컷', '35,000원'], ['펌', '120,000원'], ['네일', '45,000원']],
  },
  'tax-office': {
    brand: '한결 세무회계', sub: '세무사 사무소 · 상담 예약',
    items: [['부가세 신고 상담', '예약'], ['종합소득세 기장', '문의'], ['세금 계산기', '바로가기']],
  },
  'pilates-studio': {
    brand: '필라테스 결', sub: '기구 필라테스 스튜디오',
    items: [['그룹 5:1', '30만원 / 8회'], ['개인 PT', '8만원 / 회'], ['체험 수업', '신청']],
  },
  'dental-clinic': {
    brand: '온유치과', sub: '동네 치과 · 초진 예약',
    items: [['충치 치료', '80,000원~'], ['스케일링', '40,000원'], ['초진 예약', '신청']],
  },
  'academy-page': {
    brand: '브릿지 어학원', sub: '초중등 영어 · 상담 신청',
    items: [['초등부 커리큘럼', '보기'], ['중등부 내신', '보기'], ['상담 신청', '신청']],
  },
  'studio-portfolio': {
    brand: '스튜디오 무늬', sub: '브랜드 · 웹 디자이너',
    items: [['브랜드 아이덴티티', '6주'], ['웹사이트 디자인', '4주'], ['견적 문의', '문의']],
  },
  'izakaya-page': {
    brand: '이자카야 소반', sub: '모바일 메뉴판 · 단체 예약',
    items: [['모둠 사시미', '32,000원'], ['소반 사케 세트', '28,000원'], ['단체 예약', '8~16인']],
  },
  'interior-page': {
    brand: '공간집 인테리어', sub: '리모델링 · 실측 상담',
    items: [['아파트 전체', '3,200만원~'], ['주방 교체', '850만원~'], ['실측 상담', '신청']],
  },
  'invitation-page': {
    brand: '모아 초대장', sub: '모바일 초대장 · RSVP',
    items: [['참석 여부', '답변'], ['동반 인원', '선택'], ['축하 메시지', '남기기']],
  },
};

/* ── 공통 조각 ───────────────────────────────────────────────────────── */

const CAT_TINT = new Set(['life', 'work', 'product', 'learn', 'community', 'tool', 'industry']);

const catOf = template => {
  const raw = String(template?.category?.id ?? template?.category ?? '');
  return CAT_TINT.has(raw) ? raw : 'tool';
};

const glyphOf = template => String(template?.icon || '◇');

const livePath = template => {
  const value = String(template?.liveUrl || '');
  return /^\/p\/[a-z0-9-]+\/$/i.test(value) ? value : '';
};

function lines(template) {
  const s = S[template.id] || {};
  if (s.kpis) return s.kpis.map(([k, v]) => [k, v]);
  if (s.rows) return s.rows.slice(0, 3).map(row => [row[0], row[row.length - 1]]);
  if (s.items) return s.items.slice(0, 3).map(item => Array.isArray(item) ? [item[0], item[1] || ''] : [item, '']);
  if (s.plans) return s.plans.map(([name, price]) => [name, price]);
  return [[template.title, template.desc]];
}

/* 카드 썸네일 — 실제 예시 데이터 3줄 + 로고 */
export function thumbMarkup(template, label = '') {
  const live = livePath(template);
  const rows = lines(template).map(([left, right]) =>
    `<span class="tp-row"><b>${e(left)}</b><i>${e(right)}</i></span>`).join('');
  return `<div class="tp-thumb" data-cat="${catOf(template)}" aria-hidden="true">
    <div class="tp-brand">
      <span class="tp-logo">${e(glyphOf(template))}</span>
      <div><strong>${e(template.title)}</strong><span>${e(label || KIND_LABEL[template.kind] || '앱')}</span></div>
      ${live ? '<span class="tp-live">라이브</span>' : ''}
    </div>
    <div class="tp-rows">${rows}</div>
  </div>`;
}

/* ── 예시 화면 ───────────────────────────────────────────────────────── */

function bar(template, live) {
  const url = live
    ? `mooncloudbuilder.onrender.com${live}`
    : `예시 화면 · ${template.title}`;
  return `<div class="pv-bar">
    <span class="pv-dots" aria-hidden="true"><i></i><i></i><i></i></span>
    <span class="pv-url">${e(url)}</span>
    <span class="pv-tag">${live ? '실제 앱' : '예시'}</span>
  </div>`;
}

function top(template, right = '') {
  return `<div class="pv-top">
    <span class="pv-logo">${e(glyphOf(template))}</span>
    <div class="pv-id"><strong>${e(S[template.id]?.brand || template.title)}</strong>
      <span>${e(S[template.id]?.sub || template.desc)}</span></div>
    ${right ? `<span class="pv-chip">${e(right)}</span>` : ''}
  </div>`;
}

function table(cols = [], rows = []) {
  if (!rows.length) return '';
  const head = cols.length ? `<thead><tr>${cols.map(c => `<th>${e(c)}</th>`).join('')}</tr></thead>` : '';
  const body = rows.map(row => `<tr>${row.map((cell, i) => {
    const text = String(cell ?? '');
    const tone = /완료|일치|유지|채택|납부|비과세|모집/.test(text) ? 'ok'
      : /해지|미납|반려|한도|중단|교체|위험|내용증명|마감/.test(text) ? 'bad'
      : /진행|검토|대기|부분|보류|미입금/.test(text) ? 'warn' : '';
    const isDate = /^\d{2,4}[-./]\d{1,2}/.test(text);
    const align = !isDate && (/^[-+]?[\d,]+(\.\d+)?%?$/.test(text) || /^[-+]\d/.test(text)) ? ' is-num' : '';
    return `<td class="${tone}${align}"${i === row.length - 1 ? ' data-last' : ''}>${e(text)}</td>`;
  }).join('')}</tr>`).join('');
  return `<div class="pv-table-wrap"><table class="pv-table">${head}<tbody>${body}</tbody></table></div>`;
}

function screenDashboard(template) {
  const s = S[template.id] || {};
  const values = (s.bars || []).map(([, pct]) => Number(pct) || 0);
  const peak = Math.max(1, ...values);
  const bars = (s.bars || []).map(([label, pct]) =>
    `<span class="pv-barcell"><i style="height:${Math.max(14, Math.round((Number(pct) || 0) / peak * 100))}%"></i><b>${e(label)}</b></span>`).join('');
  return `${top(template, '이번 달')}
    ${s.kpis ? `<div class="pv-kpis">${s.kpis.map(([k, v]) =>
      `<div class="pv-kpi"><span>${e(k)}</span><strong>${e(v)}</strong></div>`).join('')}</div>` : ''}
    ${bars ? `<div class="pv-card"><div class="pv-card-head"><strong>${e(s.barsTitle || '구성')}</strong><span>이번 달</span></div>
      <div class="pv-bars">${bars}</div></div>` : ''}
    ${table(s.cols, s.rows)}`;
}

function screenList(template) {
  const s = S[template.id] || {};
  const items = s.items || [];
  const rows = items.map(([title, meta, tag], i) =>
    `<label class="pv-item" data-scope="${i < 2 ? 'today' : 'later'}">
      <input type="checkbox"${i === items.length - 1 ? ' checked' : ''}>
      <span class="pv-item-main"><b>${e(title)}</b><i>${e(meta || '')}</i></span>
      ${tag ? `<span class="pv-tagchip">${e(tag)}</span>` : ''}
    </label>`).join('');
  return `${top(template, `전체 ${items.length}개`)}
    <div class="pv-tabs2" role="group" aria-label="필터">
      <button type="button" class="is-on" data-pv-filter="all">전체</button>
      <button type="button" data-pv-filter="today">오늘</button>
    </div>
    <div class="pv-list">${rows || '<div class="pv-empty">항목이 없습니다.</div>'}</div>
    <div class="pv-add">＋ 항목 추가</div>`;
}

function screenKanban(template) {
  const s = S[template.id] || {};
  const lanes = (s.lanes || ['할 일', '진행', '완료']).slice(0, 3);
  const items = s.items || [];
  const columns = lanes.map((lane, index) => {
    const cards = items.filter(item => Number(item[2]) === index).map(([title, meta]) =>
      `<button type="button" class="pv-kcard" data-pv-card><b>${e(title)}</b><span>${e(meta || '')}</span></button>`).join('');
    return `<div class="pv-lane" data-lane="${index}"><h4>${e(lane)} <span data-pv-count>${items.filter(item => Number(item[2]) === index).length}</span></h4>
      <div class="pv-cards">${cards}</div></div>`;
  }).join('');
  return `${top(template, '이번 주')}
    <div class="pv-lanes">${columns}</div>
    <p class="pv-hint">카드를 누르면 다음 단계로 옮겨집니다.</p>`;
}

function screenTable(template) {
  const s = S[template.id] || {};
  return `${top(template, `${(s.rows || []).length}건`)}${table(s.cols, s.rows)}
    <div class="pv-sum">${(s.rows || []).slice(0, 2).map(row =>
      `<span><b>${e(row[0])}</b> ${e(row[row.length - 1])}</span>`).join('')}</div>`;
}

function screenCalendar(template) {
  const s = S[template.id] || {};
  const [year, month] = String(s.ym || '2026-12').split('-').map(Number);
  const first = new Date(year, month - 1, 1).getDay();
  const days = new Date(year, month, 0).getDate();
  const events = {};
  for (const [day, label] of s.events || []) (events[Number(day)] = events[Number(day)] || []).push(label);
  let cells = '';
  for (let i = 0; i < first; i += 1) cells += '<span class="pv-day is-out"></span>';
  for (let day = 1; day <= days; day += 1) {
    const has = events[day] || [];
    cells += `<button type="button" class="pv-day${has.length ? ' has' : ''}" data-pv-day="${day}" aria-label="${month}월 ${day}일${has.length ? ` · ${e(has.join(', '))}` : ''}">
      <span>${day}</span>${has.length ? '<i></i>' : ''}</button>`;
  }
  const firstDay = Object.keys(events).map(Number)[0] || 1;
  return `${top(template, `${month}월`)}
    <div class="pv-card">
      <div class="pv-dow" aria-hidden="true">${['일', '월', '화', '수', '목', '금', '토'].map(d => `<span>${d}</span>`).join('')}</div>
      <div class="pv-cal" data-pv-events="${e(JSON.stringify(events))}">${cells}</div>
    </div>
    <div class="pv-daypanel" data-pv-daypanel><b>${month}월 ${firstDay}일</b>
      <span>${e((events[firstDay] || ['일정 없음']).join(' · '))}</span></div>`;
}

function screenGallery(template) {
  const s = S[template.id] || {};
  const items = s.items || [];
  return `${top(template, `${items.length}개`)}
    <div class="pv-gal">${items.map(([title, meta], i) =>
      `<figure class="pv-galitem"><div class="pv-tile" data-tile="${i % 4}">${e(glyphOf(template))}</div>
        <figcaption><b>${e(title)}</b><span>${e(meta || '')}</span></figcaption></figure>`).join('')}</div>`;
}

function screenLanding(template) {
  const s = S[template.id] || {};
  const [eyebrow, headline, sub] = s.hero || ['', s.brand || template.title, s.sub || template.desc];
  return `<div class="pv-hero">
      <span class="pv-eyebrow">${e(eyebrow)}</span>
      <h3>${e(headline)}</h3><p>${e(sub)}</p>
      <div class="pv-hero-actions">${(s.cta || ['예약·문의', '메뉴 보기']).map((label, i) =>
        `<span class="pv-btn${i ? ' is-quiet' : ''}">${e(label)}</span>`).join('')}</div>
    </div>
    <div class="pv-feats">${(s.items || []).map(([title, desc]) =>
      `<div class="pv-feat"><span class="pv-feat-ic">${e(glyphOf(template))}</span><div><b>${e(title)}</b><span>${e(desc || '')}</span></div></div>`).join('')}</div>
    <div class="pv-footline">${e(s.brand || template.title)} · ${e(s.sub || '')} · 02-123-4567</div>`;
}

function screenPricing(template) {
  const s = S[template.id] || {};
  const plans = s.plans || [['Free', '0원', '앱 3개'], ['Pro', '29,000원', '앱 30개'], ['Studio', '99,000원', '무제한']];
  return `${top(template, '월간')}
    <div class="pv-plans">${plans.map(([name, price, note], i) =>
      `<div class="pv-plan${i === 1 ? ' is-on' : ''}"><b>${e(name)}</b><strong>${e(price)}</strong>
        <span>${e(note)}</span><ul>${(s.feats || []).map(f => `<li>${e(f)}</li>`).join('')}</ul>
        <i class="pv-btn${i === 1 ? '' : ' is-quiet'}">${i === 1 ? '시작하기' : '선택'}</i></div>`).join('')}</div>`;
}

function screenQuiz(template) {
  const s = S[template.id] || {};
  const options = (s.options || []).map((option, i) =>
    `<button type="button" class="pv-option" data-pv-option="${i}">${e(option)}</button>`).join('');
  return `${top(template, '1 / 10')}
    <div class="pv-progress"><i style="width:12%"></i></div>
    <div class="pv-card"><div class="pv-quiz"><h3>${e(s.q || '문제를 불러오는 중입니다.')}</h3>
      <div class="pv-options" data-pv-answer="${Number(s.answer) || 0}">${options}</div>
      <p class="pv-why" data-pv-why>${e(s.why || '')}</p></div></div>`;
}

function screenTimeline(template) {
  const s = S[template.id] || {};
  return `${top(template, `${(s.items || []).length}개 일정`)}
    <div class="pv-rail">${(s.items || []).map(([time, title, meta]) =>
      `<div class="pv-stop"><span class="pv-time">${e(time)}</span>
        <div class="pv-stop-body"><b>${e(title)}</b><span>${e(meta || '')}</span></div></div>`).join('')}</div>`;
}

function screenCalculator(template) {
  const s = S[template.id] || {};
  const fields = s.fields || [];
  const out = s.out || [];
  const base = fields.reduce((sum, [, value]) => sum + (Number(String(value).replace(/[^\d.-]/g, '')) || 0), 0) || 1;
  return `${top(template, '계산')}
    <div class="pv-card pv-calc" data-pv-base="${base}">
      <div class="pv-fields">${fields.map(([label, value], i) =>
        `<label><span>${e(label)}</span><input type="number" inputmode="decimal" value="${e(String(value).replace(/[^\d.-]/g, ''))}" data-pv-in="${i}"></label>`).join('')}</div>
      <div class="pv-out">${out.map(([label, value]) =>
        `<div><span>${e(label)}</span><strong data-pv-out data-base="${e(value)}">${e(value)}</strong></div>`).join('')}</div>
    </div>
    <p class="pv-hint">값을 바꾸면 결과가 바로 다시 계산됩니다.</p>`;
}

function screenChat(template) {
  const s = S[template.id] || {};
  return `${top(template, '대화 1')}
    <div class="pv-card pv-chat"><div class="pv-msgs" data-pv-msgs>
      ${(s.msgs || []).map(([who, text]) =>
        `<div class="pv-msg ${who === 'me' ? 'is-me' : 'is-bot'}"><span>${e(text)}</span></div>`).join('')}
    </div>
    <div class="pv-chips">${(s.chips || []).map(chip => `<button type="button" class="pv-chipbtn" data-pv-chip>${e(chip)}</button>`).join('')}</div>
    <form class="pv-send" data-pv-send><input type="text" placeholder="메시지를 입력하세요" aria-label="메시지"><button type="submit" class="pv-btn">보내기</button></form>
    </div>`;
}

function screenForm(template) {
  const s = S[template.id] || {};
  const fields = s.fields || ['이름', '연락처', '문의 내용'];
  return `${top(template, '입력')}
    <form class="pv-card pv-form" data-pv-form novalidate>
      <div class="pv-fields">${fields.map((label, i) =>
        `<label class="pv-field${i === fields.length - 1 && fields.length % 2 ? ' is-wide' : ''}"><span>${e(label)}</span>
          <input type="text" placeholder="${e(label)}" value="${i === 0 ? '김민지' : ''}"></label>`).join('')}</div>
      ${(s.out || []).length ? `<div class="pv-out">${s.out.map(([label, value]) =>
        `<div><span>${e(label)}</span><strong>${e(value)}</strong></div>`).join('')}</div>` : ''}
      <button type="submit" class="pv-btn is-full">${e(s.submit || '보내기')}</button>
      <p class="pv-done" data-pv-done hidden>${e(s.done || '저장했습니다.')}</p>
    </form>`;
}

function screenLinks(template) {
  const s = S[template.id] || {};
  return `${top(template, '')}
    <div class="pv-links">${(s.items || []).map(([label, hint], i) =>
      `<button type="button" class="pv-link"><b>${e(label)}</b><span>${e(hint || '')}</span>
        <i>${i + 1}</i></button>`).join('')}</div>
    <p class="pv-hint">버튼을 누르면 이동합니다.</p>`;
}

function screen(template) {
  switch (template.kind) {
    case 'dashboard': return screenDashboard(template);
    case 'list': return screenList(template);
    case 'kanban': return screenKanban(template);
    case 'table': return screenTable(template);
    case 'calendar': return screenCalendar(template);
    case 'gallery': return screenGallery(template);
    case 'landing': return screenLanding(template);
    case 'pricing': return screenPricing(template);
    case 'quiz': return screenQuiz(template);
    case 'timeline': return screenTimeline(template);
    case 'calculator': return screenCalculator(template);
    case 'chat': return screenChat(template);
    case 'form': return screenForm(template);
    case 'links': return screenLinks(template);
    default: return screenList(template);
  }
}

export function previewMarkup(template) {
  const live = livePath(template);
  if (live) {
    return `<div class="pv" data-cat="${catOf(template)}">${bar(template, live)}
      <iframe class="pv-frame" src="${e(live)}" title="${e(template.title)} 라이브 예시" loading="lazy"></iframe>
    </div>`;
  }
  return `<div class="pv" data-cat="${catOf(template)}">${bar(template, '')}
    <div class="pv-screen">${screen(template)}</div></div>`;
}

export function infoMarkup(template) {
  const collections = (template.collections || []).filter(Boolean);
  const live = livePath(template);
  return `<div class="pv-info">
    ${live ? `<div class="pv-info-row"><span>라이브 예시</span><a href="${e(live)}" target="_blank" rel="noopener noreferrer">${e(live)} 새 창으로 열기</a></div>` : ''}
    <div class="pv-info-row"><span>화면 유형</span><b>${e(KIND_LABEL[template.kind] || template.kind || '앱')}</b></div>
    <div class="pv-info-row"><span>설명</span><b>${e(template.desc || '')}</b></div>
    ${collections.length ? `<div class="pv-info-row"><span>저장 항목</span><b>${collections.map(c => e(c)).join(' · ')}</b></div>` : ''}
    ${template.prompt ? `<div class="pv-info-row"><span>시작 프롬프트</span><p>${e(template.prompt)}</p></div>` : ''}
  </div>`;
}

/* ── 상호작용 ────────────────────────────────────────────────────────── */

export function wirePreview(scope) {
  if (!scope || scope.dataset.pvWired) return;
  scope.dataset.pvWired = '1';

  scope.addEventListener('click', event => {
    const filter = event.target.closest('[data-pv-filter]');
    if (filter) {
      scope.querySelectorAll('[data-pv-filter]').forEach(button =>
        button.classList.toggle('is-on', button === filter));
      const mode = filter.dataset.pvFilter;
      scope.querySelectorAll('[data-scope]').forEach(row => {
        row.hidden = mode === 'today' && row.dataset.scope !== 'today';
      });
      return;
    }

    const card = event.target.closest('[data-pv-card]');
    if (card) {
      const lane = card.closest('[data-lane]');
      const next = lane?.nextElementSibling;
      if (lane && next?.classList.contains('pv-lane')) {
        next.querySelector('.pv-cards')?.appendChild(card);
        for (const column of [lane, next]) {
          const count = column.querySelector('[data-pv-count]');
          if (count) count.textContent = String(column.querySelectorAll('[data-pv-card]').length);
        }
      }
      return;
    }

    const day = event.target.closest('[data-pv-day]');
    if (day) {
      const panel = scope.querySelector('[data-pv-daypanel]');
      const box = scope.querySelector('[data-pv-events]');
      if (!panel || !box) return;
      let events = {};
      try { events = JSON.parse(box.dataset.pvEvents || '{}'); } catch { events = {}; }
      const list = events[day.dataset.pvDay] || ['일정 없음'];
      panel.innerHTML = `<b>${day.getAttribute('aria-label')?.split(' · ')[0] || `${day.dataset.pvDay}일`}</b>
        <span>${list.map(item => e(item)).join(' · ')}</span>`;
      scope.querySelectorAll('[data-pv-day]').forEach(button =>
        button.classList.toggle('is-on', button === day));
      return;
    }

    const option = event.target.closest('[data-pv-option]');
    if (option) {
      const group = option.closest('[data-pv-answer]');
      if (!group) return;
      const answer = Number(group.dataset.pvAnswer);
      group.querySelectorAll('[data-pv-option]').forEach((button, i) => {
        button.classList.toggle('is-on', i === answer);
        button.classList.toggle('is-bad', i === Number(option.dataset.pvOption) && i !== answer);
      });
      group.querySelector('[data-pv-why]')?.removeAttribute('hidden');
      const why = scope.querySelector('[data-pv-why]');
      if (why) why.hidden = false;
      return;
    }

    const chip = event.target.closest('[data-pv-chip]');
    if (chip) {
      const form = scope.querySelector('[data-pv-send]');
      if (form?.elements[0]) {
        form.elements[0].value = chip.textContent.trim();
        form.elements[0].focus();
      }
    }
  });

  scope.addEventListener('input', event => {
    const input = event.target.closest('[data-pv-in]');
    if (!input) return;
    const calc = input.closest('[data-pv-base]');
    if (!calc) return;
    const base = Number(calc.dataset.pvBase) || 1;
    const total = [...calc.querySelectorAll('[data-pv-in]')]
      .reduce((sum, node) => sum + (Number(node.value) || 0), 0) || 1;
    calc.querySelectorAll('[data-pv-out]').forEach(node => {
      const raw = String(node.dataset.base || '');
      const digits = Number(raw.replace(/[^\d.-]/g, ''));
      if (!Number.isFinite(digits) || !digits) { node.textContent = raw; return; }
      const scaled = Math.round(digits * (total / base));
      const suffix = raw.replace(/^[-+]?[\d,]+(\.\d+)?/, '');
      node.textContent = `${scaled.toLocaleString('ko-KR')}${suffix}`;
    });
  });

  scope.addEventListener('submit', event => {
    const form = event.target.closest('[data-pv-form], [data-pv-send]');
    if (!form) return;
    event.preventDefault();
    if (form.hasAttribute('data-pv-send')) {
      const input = form.elements[0];
      const text = String(input?.value || '').trim();
      if (!text) return;
      const list = scope.querySelector('[data-pv-msgs]');
      list?.insertAdjacentHTML('beforeend', `<div class="pv-msg is-me"><span>${e(text)}</span></div>`);
      input.value = '';
      window.setTimeout(() => {
        list?.insertAdjacentHTML('beforeend',
          '<div class="pv-msg is-bot"><span>확인했습니다. 예시 화면이라 저장되지는 않아요.</span></div>');
        list?.scrollTo?.({ top: list.scrollHeight });
      }, 420);
      return;
    }
    const done = form.querySelector('[data-pv-done]');
    if (done) {
      done.hidden = false;
      form.querySelectorAll('input').forEach(input => { input.readOnly = true; });
      const submit = form.querySelector('[type="submit"]');
      if (submit) { submit.textContent = '저장됨'; submit.disabled = true; }
    }
  });
}
