const documents = {
  terms: {
    title: '이용약관',
    intro: '이 약관은 Moon Builder Cloud에서 계정을 만들고 앱을 생성·수정·배포할 때 적용됩니다.',
    sections: [
      ['목적', '이 약관은 Moon Builder Cloud(이하 “서비스”)의 운영자와 회원 간의 권리와 의무를 정하고, 앱 생성 도구와 호스팅을 이용하는 데 필요한 사항을 안내합니다.'],
      ['계정', '회원은 본인이 사용할 수 있는 이메일로 가입하고 계정 정보를 최신 상태로 유지해야 합니다. 비밀번호를 다른 사람과 공유하거나 계정을 양도해서는 안 됩니다. 무단 사용을 발견하면 비밀번호를 변경하고 운영자에게 알려 주세요.'],
      ['크레딧·결제·환불', '가입 시 5크레딧이 지급됩니다. 앱 생성에 필요한 크레딧은 요청 전에 확인할 수 있으며, 생성에 실패하면 차감된 크레딧이 자동으로 반환됩니다. 생성이 완료된 후 내용을 바꾸기 위해 다시 요청하는 경우에는 크레딧이 추가로 사용될 수 있습니다.',
        '유료 상품의 금액과 이용 조건은 결제 화면에서 안내합니다. 결제 취소나 환불을 요청하면 구매 내역과 사용량을 확인한 뒤 결제 시 안내한 조건과 관련 법령에 따라 처리합니다. 무료로 지급된 크레딧은 현금으로 교환할 수 없습니다.'],
      ['고객이 만든 앱의 책임', '회원은 직접 입력한 자료를 사용할 권한이 있어야 합니다. 생성된 앱을 공개하기 전에 기능과 콘텐츠의 정확성, 접근 권한, 개인정보 노출 여부를 확인해 주세요. 앱을 통해 이용자 정보를 수집하는 회원은 수집 목적과 보관 기간을 안내하고 필요한 동의를 받아야 합니다.'],
      ['금지행위', '타인의 계정 도용, 저작권이나 개인정보 침해, 사기성 페이지 제작, 악성코드 배포, 서비스에 과도한 부하를 주는 행위는 금지됩니다. 위반이 확인되면 피해를 막기 위해 해당 앱의 공개 또는 계정 이용을 제한할 수 있습니다.'],
      ['서비스 변경·중단', '기능 개선이나 설비 점검으로 서비스가 변경되거나 일시 중단될 수 있습니다. 이용에 큰 영향을 주는 변경은 적용 시점과 함께 미리 안내합니다. 장애나 긴급한 보안 조치로 사전 안내가 어려운 경우에는 조치 후에 안내합니다.'],
      ['책임 제한', '생성된 코드와 콘텐츠에는 오류가 있을 수 있으며 특정 목적에 맞는 결과를 보장하지 않습니다. 운영자는 회원의 귀책사유나 운영자가 합리적으로 통제할 수 없는 사유로 발생한 손해에 대해 관련 법령이 허용하는 범위에서만 책임을 제한합니다. 운영자의 고의 또는 중대한 과실에 따른 책임은 제외되지 않습니다.'],
      ['준거법', '이 약관은 대한민국 법률에 따라 해석합니다. 서비스 이용과 관련해 분쟁이 발생하면 당사자 간 협의를 우선하며, 협의로 해결되지 않는 경우 관련 법령에 따른 관할 법원에서 해결합니다.']
    ]
  },
  privacy: {
    title: '개인정보처리방침',
    intro: 'Moon Builder Cloud는 계정 관리와 앱 생성·배포 과정에서 다음과 같이 개인정보를 처리합니다.',
    sections: [
      ['수집 항목', '회원가입 시 이메일과 이름을 수집하고 비밀번호는 해시값으로 저장합니다. 서비스에 접속하면 접속 IP와 이용 시각이 기록될 수 있습니다. 앱을 만들거나 수정할 때 입력한 생성 프롬프트와 작업 내역도 처리합니다. 프롬프트에는 비밀번호나 다른 사람의 개인정보를 입력하지 마세요.'],
      ['이용 목적', '이메일과 비밀번호 해시는 회원 식별과 로그인에, 이름은 계정 표시에 사용합니다. 접속 IP와 이용 기록은 부정 이용 방지와 장애 분석에 사용합니다. 생성 프롬프트와 작업 내역은 요청한 앱을 생성·수정하고 크레딧 사용량을 관리하는 데 사용합니다.'],
      ['보관 기간', '계정 정보는 회원 탈퇴 시까지, 생성 프롬프트와 작업 내역은 해당 프로젝트 삭제 또는 회원 탈퇴 시까지 보관합니다. 접속 기록은 보안 점검과 장애 대응에 필요한 기간 동안 보관합니다. 처리 목적을 달성한 정보는 지체 없이 파기합니다.',
        '관련 법령에 따라 보존해야 하는 거래 기록 등은 해당 법령이 정한 기간 동안 별도로 보관한 뒤 파기합니다.'],
      ['제3자 제공 없음', '회원의 개인정보를 제3자의 독자적인 이용 목적으로 제공하지 않습니다. 다만 법령에 따라 제공할 의무가 있는 경우에는 필요한 범위에서만 제공합니다.'],
      ['처리 위탁', '서버 운영과 데이터 보관을 위해 호스팅 업무를 외부 전문 업체에 위탁합니다. 위탁 업무에 필요한 범위에서만 개인정보를 처리하도록 하고, 목적 외 이용을 제한합니다.'],
      ['이용자 권리', '회원은 본인의 개인정보에 대한 열람, 정정, 삭제, 처리 정지 또는 동의 철회를 요청할 수 있습니다. 아래 이메일로 요청하면 본인 확인을 거쳐 처리 결과를 안내합니다. 법령에 따라 요청을 이행하기 어려운 경우에는 그 사유를 알려 드립니다.'],
      ['쿠키', '로그인 상태를 유지하기 위해 세션 쿠키를 사용하고, 위조된 요청을 방지하기 위해 CSRF 쿠키를 사용합니다. 브라우저 설정에서 쿠키를 삭제하거나 차단할 수 있습니다. 쿠키를 차단하면 로그인과 앱 저장 등 일부 기능이 제한될 수 있습니다.'],
      ['개인정보 관련 문의', '개인정보 처리에 관한 문의와 권리 행사 요청은 아래 이메일로 보내 주세요. 문의할 때 비밀번호는 보내지 마세요.']
    ]
  }
}

export default async function render(root, ctx) {
  const { logo, state, esc } = ctx
  const privacy = ctx.options.doc === 'privacy'
  const doc = privacy ? documents.privacy : documents.terms
  const mark = typeof logo === 'function' ? logo() : logo
  const brand = /^\s*<a\b/i.test(mark) ? mark : `<a class="brand" href="/" aria-label="Moon Builder Cloud 홈">${mark}</a>`
  const id = index => 'section-' + (index + 1)

  root.innerHTML = `
    <div class="site">
      <nav class="site-nav" aria-label="주 메뉴">
        <div class="container site-nav-inner">
          ${brand}
          <div class="row">
            <a href="/pricing">요금제</a>
            <a href="/explore">둘러보기</a>
          </div>
          <div class="site-actions">
            ${state.user ? '<a class="btn btn-primary" href="/app">대시보드</a>' :
              '<a href="/login">로그인</a><a class="btn btn-primary" href="/signup">무료로 시작하기</a>'}
          </div>
        </div>
      </nav>
      <main class="site-main">
        <article class="container legal">
          <header class="section-head">
            <h1>${esc(doc.title)}</h1>
            <p class="muted"><time datetime="2026-12-14">시행일: 2026년 12월 14일</time></p>
          </header>
          <div class="prose">
            <p>${esc(doc.intro)}</p>
            <nav class="panel" aria-label="목차">
              <h2>목차</h2>
              <ol>
                ${doc.sections.map(([heading], i) =>
                  `<li><a class="link" href="#${id(i)}">${esc(heading)}</a></li>`).join('')}
              </ol>
            </nav>
            ${doc.sections.map(([heading, ...paragraphs], i) => `
              <section aria-labelledby="${id(i)}">
                <h2 id="${id(i)}" style="scroll-margin-top:6rem">${i + 1}. ${esc(heading)}</h2>
                ${paragraphs.map(text => `<p>${esc(text)}</p>`).join('')}
                ${privacy && i === doc.sections.length - 1
                  ? '<p><a class="link" href="mailto:privacy@moonbuilder.cloud">privacy@moonbuilder.cloud</a></p>' : ''}
              </section>`).join('')}
          </div>
        </article>
      </main>
      <footer class="site-footer">
        <div class="container row-between">
          <span>© 2026 Moon Builder Cloud</span>
          <a class="link" href="${privacy ? '/terms' : '/privacy'}">${privacy ? '이용약관' : '개인정보처리방침'}</a>
        </div>
      </footer>
    </div>`
}
