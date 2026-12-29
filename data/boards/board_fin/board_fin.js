    const REPORT_API_URL = "/api/report/restaurants";
    const REPORT_DATA = {
      categories: [],
      restaurants: []
    };

    const viewState = {
      category: "전체",
      headcount: "2-4인",
      keyword: "",
      selectedStoreId: null,
      likedIds: new Set()
    };

    const SCORE_FIELD_BY_HEADCOUNT = {
      "1인": "solo_score",
      "2-4인": "two_person_score",
      "5인+": "multi_person_score"
    };

    function formatScore(value) {
      return value == null || value === "" ? "분석 대기" : Number(value).toFixed(1);
    }

    function escapeHTML(value) {
      return String(value ?? "").replace(/[&<>"']/g, (character) => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
      })[character]);
    }

    function getSelectedStoreScore(store) {
      return store[SCORE_FIELD_BY_HEADCOUNT[viewState.headcount]];
    }

    function getFilteredRestaurants() {
      const keyword = viewState.keyword.toLocaleLowerCase();
      return REPORT_DATA.restaurants
        .filter((restaurant) => {
          const category = restaurant.category || "미분류";
          const matchesCategory =
            viewState.category === "전체" || category === viewState.category;
          const searchableText = [
            restaurant.name,
            restaurant.category,
            restaurant.address,
            restaurant.menu_names
          ].filter(Boolean).join(" ").toLocaleLowerCase();
          return matchesCategory && searchableText.includes(keyword);
        })
        .sort((left, right) => {
          const leftScore = getSelectedStoreScore(left);
          const rightScore = getSelectedStoreScore(right);
          if (leftScore == null) return rightScore == null ? 0 : 1;
          if (rightScore == null) return -1;
          return Number(rightScore) - Number(leftScore);
        });
    }

    /* =====================================================================
       [렌더링 함수] 각 구역별 상태 반영
       ===================================================================== */
    function renderCategories() {
      const wrap = document.getElementById("category-chips");
      wrap.innerHTML = "";
      ["전체", ...REPORT_DATA.categories].forEach((cat) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `chip-btn ${viewState.category === cat ? "is-active" : ""}`;
        btn.textContent = cat;
        btn.addEventListener("click", () => {
          viewState.category = cat;
          document.getElementById("preference-select").value = cat;
          renderCategories();
          renderFeed();
          renderRightAnalytics();
        });
        wrap.appendChild(btn);
      });
    }

    function renderCarousel() {
      const thumbs = document.getElementById("carousel-thumbs");
      const dots = document.getElementById("carousel-dots");
      thumbs.innerHTML = '<div class="carousel-thumb"><span>DB 이미지 데이터 없음</span></div>';
      dots.innerHTML = "";
    }

    function renderFeed() {
      const list = document.getElementById("feed-list");
      const items = getFilteredRestaurants();
      if (!items.some((restaurant) => String(restaurant.restaurant_id) === viewState.selectedStoreId)) {
        viewState.selectedStoreId = items.length ? String(items[0].restaurant_id) : null;
      }

      list.innerHTML = "";
      if (!items.length) {
        list.textContent = "조건에 맞는 식당 데이터가 없습니다.";
        return;
      }

      items.forEach((store) => {
        const storeId = String(store.restaurant_id);
        const card = document.createElement("article");
        card.className = `store-card ${storeId === viewState.selectedStoreId ? "is-selected" : ""}`;
        const isLiked = viewState.likedIds.has(storeId);

        card.innerHTML = `
          <div>
            <div class="store-head">
              <h3 class="store-name">${escapeHTML(store.name)}</h3>
              <button type="button" class="wishlist-btn" data-like="${storeId}" aria-label="찜하기">
                ${isLiked ? "♥" : "♡"}
              </button>
            </div>
            <p class="store-lines">
              메뉴: ${escapeHTML(store.menu_names || "메뉴 데이터 없음")}<br />
              카테고리: ${escapeHTML(store.category || "미분류")}<br />
              가격대: ${escapeHTML(store.price_range || "정보 없음")}
            </p>
            <div class="store-foot">
              <span>★ <strong>${escapeHTML(formatScore(store.average_rating))}</strong> (리뷰 ${escapeHTML(store.review_count ?? 0)})</span>
              <span class="tag-pill">${escapeHTML(viewState.headcount)} 점수: ${escapeHTML(formatScore(getSelectedStoreScore(store)))}</span>
            </div>
          </div>
          <div class="store-thumb">
            <span>${escapeHTML(store.address || "주소 정보 없음")}</span>
          </div>
        `;

        card.addEventListener("click", (e) => {
          if (e.target.closest("[data-like]")) {
            const id = e.target.closest("[data-like]").dataset.like;
            if (viewState.likedIds.has(id)) viewState.likedIds.delete(id);
            else viewState.likedIds.add(id);
            renderFeed();
            return;
          }
          viewState.selectedStoreId = storeId;
          renderFeed();
          renderRightAnalytics();
        });

        list.appendChild(card);
      });
    }

    function renderRightAnalytics() {
      const store =
        REPORT_DATA.restaurants.find(
          (restaurant) => String(restaurant.restaurant_id) === viewState.selectedStoreId
        );
      if (!store) {
        document.getElementById("kpi-grid").innerHTML =
          '<div class="kpi-card"><span class="kpi-label">분석 상태</span><span class="kpi-value">분석 대기</span></div>';
        document.getElementById("summary-rows").textContent = "표시할 분석 데이터가 없습니다.";
        document.getElementById("meta-strip").innerHTML = "";
        document.getElementById("map-title").textContent = "선택된 식당 없음";
        return;
      }

      // [구역 3-1a] 4 KPI 카드
      document.getElementById("kpi-grid").innerHTML = `
        <div class="kpi-card"><span class="kpi-label">${escapeHTML(viewState.headcount)} 적합도</span><span class="kpi-value">${escapeHTML(formatScore(getSelectedStoreScore(store)))}</span></div>
        <div class="kpi-card"><span class="kpi-label">리뷰 평점 평균</span><span class="kpi-value">${escapeHTML(formatScore(store.average_rating))}</span></div>
        <div class="kpi-card"><span class="kpi-label">리뷰 건수</span><span class="kpi-value">${escapeHTML(store.review_count ?? 0)}건</span></div>
        <div class="kpi-card"><span class="kpi-label">가격 적합도</span><span class="kpi-value">${escapeHTML(formatScore(store.price_score))}</span></div>
      `;

      // [구역 3-1b] 유사 업종 리뷰 분석 요약
      document.getElementById("summary-rows").innerHTML = `
        <div><strong>혼밥 적합도</strong>${escapeHTML(formatScore(store.solo_score))}</div>
        <div><strong>2인 식사 적합도</strong>${escapeHTML(formatScore(store.two_person_score))}</div>
        <div><strong>다인 식사 적합도</strong>${escapeHTML(formatScore(store.multi_person_score))}</div>
        <div><strong>서비스 평가</strong>${escapeHTML(formatScore(store.service_score))}</div>
      `;

      // [구역 3-2] 메타 바
      document.getElementById("meta-strip").innerHTML = `
        <div class="meta-item"><strong>가격대</strong><span>${escapeHTML(store.price_range || "정보 없음")}</span></div>
        <div class="meta-item"><strong>카테고리</strong><span>${escapeHTML(store.category || "미분류")}</span></div>
        <div class="meta-item"><strong>대표 메뉴</strong><span>${escapeHTML(store.menu_names || "정보 없음")}</span></div>
      `;

      // [구역 3-3] 지도 연동 훅
      document.getElementById("map-title").textContent = `선택 매장: ${store.name}`;
    }

    async function loadReportData() {
      /*
       * The Python API reads database credentials from .env. Keep SQL and
       * schema changes in data/report_api.py; never expose DB credentials here.
       */
      const response = await fetch(REPORT_API_URL, {
        headers: { Accept: "application/json" }
      });
      if (!response.ok) {
        throw new Error(`리포트 데이터 조회 실패: HTTP ${response.status}`);
      }

      const result = await response.json();
      if (!Array.isArray(result.restaurants)) {
        throw new Error("리포트 API 응답에 restaurants 배열이 없습니다.");
      }

      REPORT_DATA.restaurants = result.restaurants;
      REPORT_DATA.categories = [...new Set(
        result.restaurants.map((restaurant) => restaurant.category || "미분류")
      )];

      const categorySelect = document.getElementById("preference-select");
      categorySelect.innerHTML = '<option value="전체">전체 카테고리</option>';
      REPORT_DATA.categories.forEach((category) => {
        const option = document.createElement("option");
        option.value = category;
        option.textContent = category;
        categorySelect.appendChild(option);
      });

      renderCategories();
      renderFeed();
      renderRightAnalytics();
    }

    // [이벤트 훅] 공유 / 투표 / 필터 적용
    document.getElementById("share-btn").addEventListener("click", () => {
      // TODO: 공유 링크 복사 또는 Web Share API 연결
      console.log("공유하기 클릭:", viewState.selectedStoreId);
    });

    document.getElementById("vote-btn").addEventListener("click", () => {
      // TODO: 그룹 투표 모달 오픈 로직 연결
      console.log("투표하기 클릭:", viewState.selectedStoreId);
    });

    document.getElementById("filter-apply-btn").addEventListener("click", () => {
      viewState.headcount = document.getElementById("headcount-select").value;
      viewState.category = document.getElementById("preference-select").value;
      viewState.keyword = document.getElementById("keyword-input").value.trim();
      renderCategories();
      renderFeed();
      renderRightAnalytics();
    });

    renderCarousel();
    loadReportData().catch((error) => {
      console.error("리포트 데이터 로드 오류:", error);
      document.getElementById("feed-list").textContent =
        "DB 데이터를 불러오지 못했습니다. 백엔드 API 설정을 확인하세요.";
      renderRightAnalytics();
    });
