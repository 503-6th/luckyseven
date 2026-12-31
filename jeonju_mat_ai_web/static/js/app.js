/* 전주맛AI · restaurant_db 12개 테이블 연동 프론트엔드 */
(() => {
  "use strict";

  const PARTY_TAG_LABELS = {
    "인원-혼밥": "혼밥 적합도",
    "인원-2인": "2인 식사 적합도",
    "인원-가족": "가족(3~4인) 적합도",
    "인원-단체": "단체(5인+) 적합도",
  };

  const ASPECT_LABELS_BY_COL = {
    "맛": ["전체", "긍정", "부정", "알 수 없음"],
    "가성비": ["전체", "긍정", "부정", "알 수 없음"],
    "위생": ["전체", "긍정", "부정", "알 수 없음"],
    "서비스": ["전체", "긍정", "부정", "알 수 없음"],
    "인원": ["전체", "1인(혼밥)", "2인(연인)", "3~4인(가족)", "5인 이상(동호회)", "알 수 없음"],
    "분위기": ["전체", "조용", "번잡", "알 수 없음"],
  };

  const state = {
    meta: null,
    filters: { party: "전체", tier_mode: "all_assigned", category: "전체", sort: "score", keyword: "" },
    listPage: 1,
    selectedId: null,
    detail: null,
    chartMode: "aspect",
    chartInstance: null,
    revPage: 1,
    rankPage: 1,
  };

  const $ = (id) => document.getElementById(id);

  // xss 방지용 escape
  function escapeHtml(val) {
    if (val === null || val === undefined) return "";
    return String(val)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  // ---------------- Toast ----------------
  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => el.classList.add("hidden"), 2300);
  }

  // ---------------- Local Storage ----------------
  function getSavedIds() {
    try {
      return new Set(JSON.parse(localStorage.getItem("jeonju_mat_ai_saved") || "[]"));
    } catch {
      return new Set();
    }
  }

  function toggleSavedId(id) {
    const s = getSavedIds();
    const key = String(id);
    if (s.has(key)) s.delete(key);
    else s.add(key);
    localStorage.setItem("jeonju_mat_ai_saved", JSON.stringify([...s]));
    return s.has(key);
  }

  // ---------------- Formatters ----------------
  function pct(val) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "-";
    return `${(Number(val) * 100).toFixed(1)}%`;
  }

  function fixed(val, digits = 3) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "-";
    return Number(val).toFixed(digits);
  }

  // ---------------- API ----------------
  async function apiGet(url) {
    const res = await fetch(url);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  // ---------------- Navigation ----------------
  function switchView(viewName) {
    document.querySelectorAll(".nav-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.view === viewName);
    });
    document.querySelectorAll(".view").forEach((v) => {
      v.classList.toggle("active", v.id === `view-${viewName}`);
    });
    if (viewName === "rankings") loadRankings(1);
    if (viewName === "status") loadSystemStatus();
  }

  // ---------------- Meta & Health ----------------
  async function initApp() {
    bindEvents();
    try {
      // DB 연결 상태 확인
      const health = await apiGet("/api/health");
      $("db-status-dot").classList.add(health.ok ? "ok" : "err");
      $("db-status-text").textContent = health.ok
        ? `MySQL 연결됨 (${health.database})`
        : `DB 연결 실패: ${health.error || ""}`;
    } catch (err) {
      $("db-status-dot").classList.add("err");
      $("db-status-text").textContent = `연결 확인 실패: ${err.message}`;
      return;
    }

    try {
      // 메타 정보 로드
      const meta = await apiGet("/api/meta");
      state.meta = meta;
      const st = meta.stats || {};
      $("db-summary-metrics").innerHTML = [
        `<span>전체 매장 <strong>${Number(st.total_restaurants || 0).toLocaleString()}</strong>곳</span>`,
        `<span>예측 완료 매장 <strong>${Number(st.analyzed_restaurants || 0).toLocaleString()}</strong>곳</span>`,
        `<span>원본 리뷰 <strong>${Number(st.total_reviews || 0).toLocaleString()}</strong>건</span>`,
        `<span>감성 분석 리뷰 <strong>${Number(st.predicted_reviews || 0).toLocaleString()}</strong>건</span>`,
        `<span>연동 테이블 <strong>${(meta.tables_present || []).length}/12</strong>개</span>`,
      ].join("");


      // 필터 select box 및 카테고리 칩 렌더링
      populateSelects(meta);
      renderCategoryChips(meta.categories || []);

      // 공유 링크(place_id)로 접근 시 해당 매장 상세 조회
      const params = new URLSearchParams(window.location.search);
      const sharedId = params.get("place_id");
      if (sharedId) {
        state.selectedId = sharedId;
      }

      await loadRestaurants(1, !sharedId);
      if (sharedId) {
        await loadRestaurantDetail(sharedId);
      }
    } catch (err) {
      showToast(`초기 데이터 로드 실패: ${err.message}`);
    }
  }

  function populateSelects(meta) {
    const partySel = $("filter-party");
    partySel.innerHTML = `<option value="전체">구성원수 전체</option>` +
      (meta.party_tags || []).map((p) => `<option value="${escapeHtml(p.tag)}">${escapeHtml(p.label)}</option>`).join("");

    const catOptions = `<option value="전체">전체 카테고리</option>` +
      (meta.categories || []).map((c) => `<option value="${escapeHtml(c.name)}">${escapeHtml(c.name)} (${c.count})</option>`).join("");
    $("filter-category").innerHTML = catOptions;
    $("rank-category").innerHTML = catOptions;
  }

  function renderCategoryChips(categories) {
    const container = $("category-chips");
    const total = categories.reduce((acc, c) => acc + c.count, 0);
    const chips = [{ name: "전체", count: total }, ...categories];
    container.innerHTML = chips
      .map(
        (c) => `
        <button
          type="button"
          class="cat-chip ${state.filters.category === c.name ? "active" : ""}"
          data-cat="${escapeHtml(c.name)}"
        >${escapeHtml(c.name)}<span class="cnt">${c.count}</span></button>`
      )
      .join("");
    container.querySelectorAll(".cat-chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.filters.category = btn.dataset.cat;
        $("filter-category").value = btn.dataset.cat;
        syncCategoryChipActive();
        loadRestaurants(1, true);
      });
    });
  }

  function syncCategoryChipActive() {
    document.querySelectorAll(".cat-chip").forEach((b) => {
      b.classList.toggle("active", b.dataset.cat === state.filters.category);
    });
  }

  // ---------------- Store List ----------------
  async function loadRestaurants(page = 1, autoSelectFirst = false) {
    state.listPage = page;
    const listEl = $("store-list");
    listEl.innerHTML = `<div class="empty-state">불러오는 중...</div>`;

    const qs = new URLSearchParams({
      party: state.filters.party,
      tier_mode: state.filters.tier_mode,
      category: state.filters.category,
      keyword: state.filters.keyword,
      sort: state.filters.sort,
      page: String(page),
      page_size: "20",
    });

    try {
      const data = await apiGet(`/api/restaurants?${qs.toString()}`);
      $("list-count").textContent = `${Number(data.total || 0).toLocaleString()}곳`;

      if (!data.items || data.items.length === 0) {
        listEl.innerHTML = `<div class="empty-state">조건에 맞는 매장이 없습니다.</div>`;
        $("list-pagination").innerHTML = "";
        return;
      }

      listEl.innerHTML = data.items
        .map((s) => {
          const isActive =
            String(state.selectedId) === String(s.place_id) ||
            String(state.selectedId) === String(s.restaurant_id);
          const scoreText = s.composite_score !== null && s.composite_score !== undefined
            ? `★ ${Number(s.composite_score).toFixed(2)}`
            : s.avg_rating ? `별점 ${Number(s.avg_rating).toFixed(1)}` : "-";
          const tagsHtml = (s.assigned_tags || [])
            .slice(0, 4)
            .map((t) => `<span class="tag-mini t-${escapeHtml(t.tier)}">${escapeHtml(t.tag)}</span>`)
            .join("");
          const reasonText = (s.match_reasons || []).length
            ? `<span>· 일치: ${escapeHtml(s.match_reasons.join(","))}</span>`
            : "";
          return `
            <button type="button" class="store-item ${isActive ? "active" : ""}" data-id="${escapeHtml(s.place_id)}">
              <div class="si-top">
                <span class="si-name">${escapeHtml(s.restaurant_name)}</span>
                <span class="si-score">${escapeHtml(scoreText)}</span>
              </div>
              <div class="si-sub">
                <span>${escapeHtml(s.category)}</span>
                <span>· 리뷰 ${Number(s.raw_review_cnt || 0).toLocaleString()}건</span>
                ${s.price_range ? `<span>· ${escapeHtml(s.price_range)}</span>` : ""}
                ${reasonText}
              </div>
              ${tagsHtml ? `<div class="si-tags">${tagsHtml}</div>` : ""}
            </button>
          `;
        })
        .join("");

      listEl.querySelectorAll(".store-item").forEach((btn) => {
        btn.addEventListener("click", () => {
          const id = btn.dataset.id;
          listEl.querySelectorAll(".store-item").forEach((el) => el.classList.remove("active"));
          btn.classList.add("active");
          loadRestaurantDetail(id);
        });
      });

      renderPagination($("list-pagination"), data.page, data.total_pages, (p) => loadRestaurants(p, false));

      if (autoSelectFirst && data.items.length > 0) {
        const firstId = data.items[0].place_id;
        listEl.querySelector(".store-item")?.classList.add("active");
        await loadRestaurantDetail(firstId);
      }
    } catch (err) {
      listEl.innerHTML = `<div class="empty-state">목록 조회 오류: ${escapeHtml(err.message)}</div>`;
    }
  }

  // ---------------- Store Detail ----------------
  async function loadRestaurantDetail(identifier) {
    state.selectedId = identifier;
    const url = new URL(window.location.href);
    url.searchParams.set("place_id", identifier);
    window.history.replaceState({}, "", url.toString());

    try {
      const data = await apiGet(`/api/restaurants/${encodeURIComponent(identifier)}`);
      state.detail = data;
      $("detail-empty").classList.add("hidden");
      $("detail-content").classList.remove("hidden");

      const r = data.restaurant;
      const info = data.information || {};

      // Image
      const imgWrap = $("hero-image-wrap");
      if (r.image_url) {
        imgWrap.innerHTML = `<img src="${escapeHtml(r.image_url)}" alt="${escapeHtml(r.restaurant_name)}" onerror="this.parentElement.innerHTML='<div class=hero-placeholder>이미지 로드 실패</div>'" />`;
      } else {
        imgWrap.innerHTML = `<div class="hero-placeholder">DB 이미지 미등록</div>`;
      }

      $("d-category-badge").textContent = r.category || "미분류";
      $("d-name").textContent = r.restaurant_name;
      $("d-address").textContent = r.address || "주소 정보 없음";

      const extLink = $("d-external-link");
      if (info.url && /^https?:\/\//i.test(info.url)) {
        extLink.href = info.url;
        extLink.classList.remove("hidden");
      } else {
        extLink.classList.add("hidden");
      }

      updateLikeButton();

      // Info pills
      const pills = [];
      if (info.phone) pills.push(`전화: ${info.phone}`);
      if (info.hours) pills.push(`영업: ${info.hours}`);
      if (info.parking) pills.push(`주차: ${info.parking}`);
      if (info.amenities) pills.push(`편의: ${info.amenities}`);
      if (info.visitor_review_count !== undefined) pills.push(`방문자 리뷰: ${Number(info.visitor_review_count).toLocaleString()}`);
      if (info.blog_review_count !== undefined) pills.push(`블로그 리뷰: ${Number(info.blog_review_count).toLocaleString()}`);
      (info.information_items || []).slice(0, 8).forEach((item) => {
        const text = String(item);
        pills.push(text.length > 100 ? `${text.slice(0, 97)}...` : text);
      });
      $("d-info-pills").innerHTML = pills.map((p) => `<span class="info-pill">${escapeHtml(p)}</span>`).join("");

      const descEl = $("d-description");
      if (info.description) {
        descEl.textContent = info.description;
        descEl.classList.remove("hidden");
      } else {
        descEl.classList.add("hidden");
      }

      // KPIs
      $("kpi-keywords").textContent = (data.keywords || []).length ? data.keywords.join(", ") : "데이터 없음";

      const scoreInfo = data.score || {};
      $("kpi-score").textContent = scoreInfo.score !== null && scoreInfo.score !== undefined
        ? `${Number(scoreInfo.score).toFixed(2)}`
        : "-";
      $("kpi-score-sub").textContent = scoreInfo.formula_desc || "5.0 만점";

      $("kpi-reviews").textContent = `${Number(r.raw_review_cnt || 0).toLocaleString()}건`;
      $("kpi-rating-sub").textContent = r.avg_rating !== null && r.avg_rating !== undefined
        ? `평균 별점 ${Number(r.avg_rating).toFixed(2)} · 예측 ${Number(r.pred_review_cnt || 0).toLocaleString()}건`
        : `예측 ${Number(r.pred_review_cnt || 0).toLocaleString()}건`;

      const predMap = {};
      (data.predictions || []).forEach((p) => { predMap[p.tag] = p; });
      const valueRow = predMap["가성비"];
      if (valueRow && Number(valueRow.valid_cnt || 0) > 0) {
        $("kpi-value").innerHTML = `<span class="tier-badge tier-${escapeHtml(valueRow.tier)}">${escapeHtml(valueRow.tier)}</span> 긍정 ${pct(valueRow.pos_ratio)}`;
        $("kpi-value-sub").textContent = `유효 ${valueRow.valid_cnt}건 · w_n=${fixed(valueRow.wilson_n, 3)}`;
      } else {
        $("kpi-value").textContent = "분석 대기";
        $("kpi-value-sub").textContent = "가성비 언급 부족";
      }

      // Aspect summary grid
      renderAspectSummary(predMap);

      // Chart
      renderChart();

      // Price / Category / Menus
      const pr = data.price_range || {};
      $("d-price-range").textContent = pr.text || "미등록";
      $("d-price-source").textContent = pr.source === "menus"
        ? "menus 테이블 실가격 기준"
        : pr.source === "restaurant_information" ? "restaurant_information 기준"
          : pr.source === "restaurants" ? "restaurants 테이블 기준" : "가격 데이터 미등록";
      $("d-category").textContent = r.category || "미분류";

      const cs = data.collection_state;
      if (cs) {
        const summaryStr = Object.entries(cs)
          .filter(([k]) => !["restaurant_id", "place_id"].includes(k))
          .slice(0, 2)
          .map(([k, v]) => `${k}: ${v}`)
          .join(" · ");
        $("d-collection-state").textContent = summaryStr || "수집 이력 존재";
      } else {
        $("d-collection-state").textContent = "";
      }

      const menus = data.menus || [];
      if (menus.length) {
        $("d-menus").innerHTML = menus
          .slice(0, 24)
          .map(
            (m) => `
            <span class="menu-chip ${m.is_representative ? "sig" : ""}" title="${escapeHtml(m.description || "")}">
              <strong>${escapeHtml(m.name)}</strong>${m.price_display ? `<span class="price">${escapeHtml(m.price_display)}</span>` : ""}
            </span>`
          )
          .join("");
      } else {
        $("d-menus").innerHTML = `<span class="muted">menus 테이블에 등록된 메뉴 없음</span>`;
      }

      // Reactions
      const reacts = data.reactions || [];
      if (reacts.length) {
        const maxCnt = Math.max(...reacts.map((x) => Number(x.count || 0)), 1);
        $("d-reactions").innerHTML = reacts
          .map((x) => {
            const w = Math.max(4, Math.round((Number(x.count || 0) / maxCnt) * 100));
            const countText = x.naver_count !== null && x.naver_count !== undefined
              ? `네이버 ${Number(x.naver_count).toLocaleString()} · 리뷰 ${Number(x.review_count || 0).toLocaleString()}`
              : Number(x.count || 0).toLocaleString();
            return `
              <div class="reaction-row">
                <div class="reaction-bar-wrap">
                  <div class="reaction-bar-fill" style="width:${w}%"></div>
                  <span class="reaction-bar-text">${escapeHtml(x.label)}</span>
                </div>
                <span class="reaction-cnt">${escapeHtml(countText)}</span>
              </div>
            `;
          })
          .join("");
      } else {
        $("d-reactions").innerHTML = `<div class="muted">등록된 반응 요약 데이터가 없습니다.</div>`;
      }

      // Recommendations
      const recs = data.recommendations || [];
      $("rec-title").textContent = data.recommendation_mode === "nearby" ? "주변 추천 동선 매장" : "유사 카테고리 · 인원 적합 맛집";
      $("rec-subtitle").textContent = data.recommendation_mode === "nearby"
        ? "좌표 거리순 추천 (클릭 시 이동)"
        : "동일 카테고리·공유 인원 태그 기반 (클릭 시 이동)";
      if (recs.length) {
        $("d-recommendations").innerHTML = recs
          .map(
            (rc) => `
            <button type="button" class="rec-card" data-id="${escapeHtml(rc.place_id)}">
              <div class="rec-name">${escapeHtml(rc.restaurant_name)}</div>
              <div class="rec-meta">${escapeHtml(rc.category)}${rc.distance_km !== null ? ` · ${rc.distance_km}km` : ""}</div>
              <div class="rec-meta">점수 ${rc.composite_score !== null ? Number(rc.composite_score).toFixed(2) : "-"} · 리뷰 ${Number(rc.raw_review_cnt || 0).toLocaleString()}건</div>
            </button>`
          )
          .join("");
        $("d-recommendations").querySelectorAll(".rec-card").forEach((b) => {
          b.addEventListener("click", () => {
            loadRestaurantDetail(b.dataset.id);
            window.scrollTo({ top: 0, behavior: "smooth" });
          });
        });
      } else {
        $("d-recommendations").innerHTML = `<div class="muted">추천 가능한 유사 매장이 없습니다.</div>`;
      }

      // Reviews
      $("rev-aspect").value = "";
      $("rev-label").innerHTML = `<option value="전체">전체 라벨</option>`;
      $("rev-keyword").value = "";
      await loadStoreReviews(1);
    } catch (err) {
      showToast(`상세 조회 오류: ${err.message}`);
    }
  }

  function renderAspectSummary(predMap) {
    const items = [
      { key: "인원-혼밥", title: "혼밥 적합도" },
      { key: "인원-2인", title: "2인 식사 적합도" },
      { key: "인원-가족", title: "가족(3~4인) 적합도" },
      { key: "인원-단체", title: "단체(5인+) 적합도" },
      { key: "맛", title: "맛 평가" },
      { key: "서비스", title: "서비스 평가" },
      { key: "위생", title: "위생 평가" },
      { key: "분위기-조용", title: "분위기(조용) 평가" },
    ];
    $("aspect-summary-grid").innerHTML = items
      .map((it) => {
        const row = predMap[it.key];
        if (!row) {
          return `
            <div class="aspect-box">
              <div class="aspect-box-head">
                <span class="aspect-box-title">${escapeHtml(it.title)}</span>
                <span class="tier-badge tier-미통과">분석 대기</span>
              </div>
              <div class="aspect-box-val">30건 미만 또는 집계 없음</div>
            </div>`;
        }
        return `
          <div class="aspect-box">
            <div class="aspect-box-head">
              <span class="aspect-box-title">${escapeHtml(it.title)}</span>
              <span class="tier-badge tier-${escapeHtml(row.tier)}">${escapeHtml(row.tier)}</span>
            </div>
            <div class="aspect-box-val">
              비율 <strong>${pct(row.pos_ratio)}</strong> (${row.pos_cnt}/${row.valid_cnt}건) · w_n ${fixed(row.wilson_n, 2)}
            </div>
          </div>`;
      })
      .join("");
  }

  function renderChart() {
    if (!state.detail) return;
    const canvas = $("analysis-canvas");
    const fallback = $("chart-fallback");
    const predMap = {};
    (state.detail.predictions || []).forEach((p) => { predMap[p.tag] = p; });

    let labels = [];
    let values = [];
    let colors = [];

    if (state.chartMode === "aspect") {
      $("chart-title").textContent = "속성별 긍정 비율 (%)";
      const tags = ["맛", "서비스", "위생", "가성비", "분위기-조용"];
      labels = ["맛", "서비스", "위생", "가성비", "분위기-조용"];
      values = tags.map((t) => predMap[t] ? Math.round((Number(predMap[t].pos_ratio) || 0) * 1000) / 10 : 0);
      colors = ["#2563eb", "#0ea5e9", "#10b981", "#f59e0b", "#6366f1"];
    } else {
      $("chart-title").textContent = "인원 구성 언급 분포 (건)";
      const pStats = ((state.detail.aspect_stats || {})["인원"] || {}).counts || {};
      const keys = ["1인(혼밥)", "2인(연인)", "3~4인(가족)", "5인 이상(동호회)"];
      labels = keys;
      values = keys.map((k) => Number(pStats[k] || 0));
      colors = ["#f59e0b", "#ec4899", "#2563eb", "#10b981"];
    }

    if (typeof Chart === "undefined") {
      canvas.classList.add("hidden");
      fallback.classList.remove("hidden");
      const maxVal = Math.max(...values, 1);
      fallback.innerHTML = labels
        .map((lbl, i) => {
          const w = Math.round((values[i] / maxVal) * 100);
          const unit = state.chartMode === "aspect" ? "%" : "건";
          return `
            <div class="fb-bar-row">
              <span>${escapeHtml(lbl)}</span>
              <div class="fb-track"><div class="fb-fill" style="width:${w}%;background:${colors[i]}"></div></div>
              <strong>${values[i]}${unit}</strong>
            </div>`;
        })
        .join("");
      return;
    }

    canvas.classList.remove("hidden");
    fallback.classList.add("hidden");

    if (state.chartInstance) {
      state.chartInstance.destroy();
    }

    state.chartInstance = new Chart(canvas.getContext("2d"), {
      type: state.chartMode === "aspect" ? "bar" : "doughnut",
      data: {
        labels,
        datasets: [
          {
            label: state.chartMode === "aspect" ? "긍정 비율(%)" : "언급 건수",
            data: values,
            backgroundColor: colors,
            borderRadius: state.chartMode === "aspect" ? 6 : 0,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            display: state.chartMode === "party",
            position: "bottom",
          },
        },
        scales: state.chartMode === "aspect"
          ? { y: { beginAtZero: true, max: 100, ticks: { callback: (v) => `${v}%` } } }
          : undefined,
      },
    });
  }

  function updateLikeButton() {
    if (!state.selectedId) return;
    const saved = getSavedIds().has(String(state.selectedId));
    const btn = $("btn-like");
    btn.classList.toggle("active", saved);
    btn.textContent = saved ? "♥ 저장됨" : "♥ 저장";
  }

  // ---------------- Reviews ----------------
  async function loadStoreReviews(page = 1) {
    if (!state.selectedId) return;
    state.revPage = page;
    const qs = new URLSearchParams({
      aspect: $("rev-aspect").value,
      label: $("rev-label").value,
      keyword: $("rev-keyword").value.trim(),
      sort: $("rev-sort").value,
      page: String(page),
      page_size: "10",
    });

    try {
      const data = await apiGet(`/api/restaurants/${encodeURIComponent(state.selectedId)}/reviews?${qs.toString()}`);
      $("rev-count").textContent = `${Number(data.total || 0).toLocaleString()}건`;
      const container = $("review-list");
      if (!data.items || !data.items.length) {
        container.innerHTML = `<div class="empty-state">조건에 해당하는 리뷰가 없습니다.</div>`;
        $("review-pagination").innerHTML = "";
        return;
      }

      container.innerHTML = data.items
        .map((rev) => {
          const badges = [];
          Object.entries(rev.aspects || {}).forEach(([asp, lbl]) => {
            if (!lbl || lbl === "알 수 없음") return;
            let cls = "";
            if (lbl === "긍정" || lbl === "조용") cls = "pos";
            else if (lbl === "부정" || lbl === "번잡") cls = "neg";
            else if (asp === "인원") cls = "party";
            badges.push(`<span class="asp-badge ${cls}">${escapeHtml(asp)}: ${escapeHtml(lbl)}</span>`);
          });
          (rev.reactions || []).forEach((rx) => {
            badges.push(`<span class="asp-badge react">#${escapeHtml(rx)}</span>`);
          });
          return `
            <article class="review-card">
              <div class="rev-head">
                <span>${escapeHtml(rev.author || "방문자")} · ${escapeHtml(rev.review_date || "")}</span>
                <span>${rev.rating ? `별점 ${escapeHtml(rev.rating)}` : ""}</span>
              </div>
              <div class="rev-body">${escapeHtml(rev.review_text)}</div>
              ${badges.length ? `<div class="rev-badges">${badges.join("")}</div>` : ""}
            </article>
          `;
        })
        .join("");

      renderPagination($("review-pagination"), data.page, data.total_pages, (p) => loadStoreReviews(p));
    } catch (err) {
      $("review-list").innerHTML = `<div class="empty-state">리뷰 로드 실패: ${escapeHtml(err.message)}</div>`;
    }
  }

  // ---------------- Rankings ----------------
  async function loadRankings(page = 1) {
    state.rankPage = page;
    const tag = $("rank-tag").value;
    const tier = $("rank-tier").value;
    const category = $("rank-category").value;
    $("rank-table-title").textContent = `[${tag}] 태그별 랭킹`;

    const qs = new URLSearchParams({ tag, tier, category, page: String(page), page_size: "30" });
    try {
      const data = await apiGet(`/api/rankings?${qs.toString()}`);
      const tc = data.tier_counts || {};
      $("rank-tier-summary").innerHTML = ["대표", "일반", "기본", "미통과"]
        .map(
          (t) => `
          <div class="card kpi-card">
            <div class="kpi-label">${t} 매장</div>
            <div class="kpi-value ${t === "대표" ? "accent" : ""}">${Number(tc[t] || 0).toLocaleString()}곳</div>
            <div class="kpi-sub">${escapeHtml(tag)} 기준</div>
          </div>`
        )
        .join("");

      $("rank-count").textContent = `${Number(data.total || 0).toLocaleString()}곳`;
      const tbody = $("rank-tbody");
      if (!data.items || !data.items.length) {
        tbody.innerHTML = `<tr><td colspan="9" class="empty-state">해당 조건의 매장이 없습니다.</td></tr>`;
        $("rank-pagination").innerHTML = "";
        return;
      }

      tbody.innerHTML = data.items
        .map(
          (row) => `
          <tr>
            <td>${row.rank_in_tag ? `#${row.rank_in_tag}` : "-"}</td>
            <td><span class="tier-badge tier-${escapeHtml(row.tier)}">${escapeHtml(row.tier)}</span></td>
            <td><button type="button" class="link-btn" data-jump="${escapeHtml(row.place_id)}">${escapeHtml(row.restaurant_name)}</button></td>
            <td>${escapeHtml(row.category || "-")}</td>
            <td>${row.pos_cnt} / ${row.valid_cnt} (${row.total_reviews})</td>
            <td>${pct(row.valid_ratio)}</td>
            <td>${pct(row.pos_ratio)}</td>
            <td>${fixed(row.wilson_n, 4)}</td>
            <td>${fixed(row.wilson_total, 4)}</td>
          </tr>`
        )
        .join("");

      tbody.querySelectorAll("[data-jump]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          switchView("report");
          await loadRestaurantDetail(btn.dataset.jump);
          window.scrollTo({ top: 0, behavior: "smooth" });
        });
      });

      renderPagination($("rank-pagination"), data.page, data.total_pages, (p) => loadRankings(p));
    } catch (err) {
      $("rank-tbody").innerHTML = `<tr><td colspan="9" class="empty-state">랭킹 조회 실패: ${escapeHtml(err.message)}</td></tr>`;
    }
  }

  // ---------------- System Status (All 12 Tables) ----------------
  function renderGenericTable(tableEl, rows) {
    if (!rows || !rows.length) {
      tableEl.innerHTML = `<tbody><tr><td class="muted">데이터 없음</td></tr></tbody>`;
      return;
    }
    const cols = Object.keys(rows[0]);
    const head = `<thead><tr>${cols.map((c) => `<th>${escapeHtml(c)}</th>`).join("")}</tr></thead>`;
    const body = `<tbody>${rows
      .map(
        (r) =>
          `<tr>${cols
            .map((c) => {
              const raw = r[c];
              const str = typeof raw === "object" && raw !== null ? JSON.stringify(raw) : raw;
              return `<td>${escapeHtml(str !== null && str !== undefined ? String(str).slice(0, 120) : "-")}</td>`;
            })
            .join("")}</tr>`
      )
      .join("")}</tbody>`;
    tableEl.innerHTML = head + body;
  }

  async function loadSystemStatus() {
    try {
      const data = await apiGet("/api/status");

      $("status-tables-tbody").innerHTML = (data.tables || [])
        .map((t) => {
          const mappedStr = Object.entries(t.mapped || {})
            .map(([k, v]) => `<code>${escapeHtml(k)}→${escapeHtml(v)}</code>`)
            .join(" ");
          return `
            <tr>
              <td><strong>${escapeHtml(t.table)}</strong></td>
              <td>${t.exists ? '<span class="tier-badge tier-일반">연동됨</span>' : '<span class="tier-badge tier-미통과">없음</span>'}</td>
              <td>${t.row_count !== null && t.row_count !== undefined ? Number(t.row_count).toLocaleString() : "-"}</td>
              <td>${mappedStr || '<span class="muted">-</span>'}</td>
              <td class="muted">${escapeHtml((t.columns || []).join(", ") || "-")}</td>
            </tr>`;
        })
        .join("");

      const pBody = $("status-party-tbody");
      if (data.party_summary && data.party_summary.length) {
        pBody.innerHTML = data.party_summary
          .map(
            (r) => `
            <tr>
              <td><strong>${escapeHtml(r.tag)}</strong></td>
              <td>${Number(r.strong_cnt || 0).toLocaleString()}</td>
              <td>${Number(r.general_cnt || 0).toLocaleString()}</td>
              <td>${Number(r.default_cnt || 0).toLocaleString()}</td>
              <td>${Number(r.failed_cnt || 0).toLocaleString()}</td>
              <td>${Number(r.total_rows || 0).toLocaleString()}</td>
            </tr>`
          )
          .join("");
      } else {
        pBody.innerHTML = `<tr><td colspan="6" class="muted">인원수 태그 데이터 없음</td></tr>`;
      }

      $("status-collection-summary").innerHTML = (data.collection_summary || [])
        .map((c) => `<span class="info-pill">${escapeHtml(c.status)}: <strong>${Number(c.cnt).toLocaleString()}</strong></span>`)
        .join("") || `<span class="muted">집계 없음</span>`;

      renderGenericTable($("status-collection-table"), data.collection_recent || []);
      renderGenericTable($("status-migrations-table"), data.migrations_recent || []);
      renderGenericTable($("status-analysis-table"), data.analysis_preview || []);
    } catch (err) {
      showToast(`현황 조회 오류: ${err.message}`);
    }
  }

  // ---------------- Pagination Helper ----------------
  function renderPagination(el, current, totalPages, onPage) {
    if (!totalPages || totalPages <= 1) {
      el.innerHTML = "";
      return;
    }
    const btns = [];
    btns.push(`<button class="page-btn" data-p="${current - 1}" ${current <= 1 ? "disabled" : ""}>이전</button>`);
    const start = Math.max(1, current - 2);
    const end = Math.min(totalPages, current + 2);
    for (let p = start; p <= end; p++) {
      btns.push(`<button class="page-btn ${p === current ? "active" : ""}" data-p="${p}">${p}</button>`);
    }
    btns.push(`<button class="page-btn" data-p="${current + 1}" ${current >= totalPages ? "disabled" : ""}>다음</button>`);
    el.innerHTML = btns.join("");
    el.querySelectorAll("[data-p]").forEach((b) => {
      b.addEventListener("click", () => {
        if (b.disabled) return;
        onPage(Number(b.dataset.p));
      });
    });
  }

  // ---------------- Event Bindings ----------------
  function bindEvents() {
    document.querySelectorAll(".nav-btn").forEach((b) => {
      b.addEventListener("click", () => switchView(b.dataset.view));
    });

    $("btn-toggle-cats").addEventListener("click", () => {
      const grid = $("category-chips");
      const collapsed = grid.classList.toggle("collapsed");
      $("btn-toggle-cats").textContent = collapsed ? "펼치기" : "접기";
    });

    const applyFilters = () => {
      state.filters.party = $("filter-party").value;
      state.filters.tier_mode = $("filter-tier-mode").value;
      state.filters.category = $("filter-category").value;
      state.filters.sort = $("filter-sort").value;
      state.filters.keyword = $("filter-keyword").value.trim();
      syncCategoryChipActive();
      loadRestaurants(1, false);
    };

    $("btn-apply").addEventListener("click", applyFilters);
    $("filter-keyword").addEventListener("keydown", (e) => {
      if (e.key === "Enter") applyFilters();
    });
    ["filter-party", "filter-tier-mode", "filter-category", "filter-sort"].forEach((id) => {
      $(id).addEventListener("change", applyFilters);
    });

    $("btn-reset").addEventListener("click", () => {
      $("filter-party").value = "전체";
      $("filter-tier-mode").value = "all_assigned";
      $("filter-category").value = "전체";
      $("filter-sort").value = "score";
      $("filter-keyword").value = "";
      applyFilters();
    });

    $("btn-share").addEventListener("click", async () => {
      const url = window.location.href;
      try {
        await navigator.clipboard.writeText(url);
        showToast("공유 링크를 클립보드에 복사했습니다.");
      } catch {
        showToast(url);
      }
    });

    $("btn-like").addEventListener("click", () => {
      if (!state.selectedId) return;
      const saved = toggleSavedId(state.selectedId);
      updateLikeButton();
      showToast(saved ? "관심 매장에 저장했습니다 (브라우저 로컬)." : "관심 매장에서 해제했습니다.");
    });

    document.querySelectorAll(".seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.chartMode = btn.dataset.chart;
        renderChart();
      });
    });

    $("rev-aspect").addEventListener("change", () => {
      const asp = $("rev-aspect").value;
      const opts = ASPECT_LABELS_BY_COL[asp] || ["전체"];
      $("rev-label").innerHTML = opts.map((o) => `<option value="${escapeHtml(o)}">${escapeHtml(o)}</option>`).join("");
    });
    $("btn-rev-filter").addEventListener("click", () => loadStoreReviews(1));
    $("rev-keyword").addEventListener("keydown", (e) => {
      if (e.key === "Enter") loadStoreReviews(1);
    });

    $("btn-load-rank").addEventListener("click", () => loadRankings(1));
    $("rank-tag").addEventListener("change", () => loadRankings(1));
    $("rank-tier").addEventListener("change", () => loadRankings(1));
    $("rank-category").addEventListener("change", () => loadRankings(1));

    $("btn-refresh-status").addEventListener("click", () => loadSystemStatus());
  }

  document.addEventListener("DOMContentLoaded", initApp);
})();
