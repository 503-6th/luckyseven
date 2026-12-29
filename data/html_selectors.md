# HTML 선택자 설정 안내

`html_selectors.json`은 표준 JSON 파일이므로 `//` 또는 `#` 주석을 직접 넣을 수 없습니다. 대신 이 문서에서 각 설정의 목적과 선택자 예시를 설명합니다. 설정 파일의 실제 값은 현재 페이지의 HTML에 맞게 직접 확인하고 수정하세요.

## 선택자 확인 방법

1. 대상 페이지를 열고 브라우저 개발자 도구(F12)의 **Elements** 탭에서 원하는 텍스트나 요소를 찾습니다.
2. 해당 요소와 부모 요소의 태그, `id`, `class`, `aria-label`, `data-*` 속성을 확인합니다. 값이 매번 바뀌는 클래스보다 의미가 분명하고 유지되는 속성을 우선 사용합니다.
3. Chrome 개발자 도구의 Console에서 CSS 선택자를 검사합니다.

   ```javascript
   document.querySelectorAll("article.restaurant h2.name")
   ```

   반환된 요소가 의도한 것인지, 개수가 예상과 맞는지 확인합니다. XPath는 다음처럼 검사할 수 있습니다.

   ```javascript
   $x("//button[@aria-label='다음 페이지']")
   ```

4. `html_selectors.json`의 알맞은 항목만 바꾸고 크롤러를 실행해 여러 결과에서 값이 제대로 추출되는지 확인합니다.

CSS 선택자는 태그(`button`), 클래스(`.name`), ID(`#restaurant`), 속성(`[data-id]`), 자손(`article .name`), 직계 자식(`ul > li`), 여러 후보(`span.name, h2.name`)를 조합할 수 있습니다. 예를 들어 아래 두 HTML 구조 중 어느 쪽이 실제 페이지에 있는지 확인한 뒤 일치하는 선택자를 사용합니다.

```html
<article class="restaurant"><h2 class="name">가게 A</h2></article>
<div data-testid="restaurant"><a aria-label="가게 B">가게 B</a></div>
```

```text
article.restaurant h2.name
div[data-testid="restaurant"] a[aria-label]
```

## `html_selectors.json` 항목별 설명

### `home` — 업체 홈 정보

| 키 | 용도 | 선택자 예시 |
|---|---|---|
| `name` | 업체 이름 텍스트를 읽습니다. | `h1.restaurant-name`, `[data-testid='place-name']` |
| `category` | 업체 업종/카테고리 텍스트를 읽습니다. | `span.category`, `div.info > span.type` |
| `address` | 주소 텍스트를 읽습니다. | `span.address`, `[itemprop='address']` |
| `phone` | 전화번호 텍스트를 읽습니다. | `a[href^='tel:']`, `span.phone` |
| `working_time` | 영업시간 텍스트를 읽습니다. 토글을 연 뒤 조회합니다. | `div.opening-hours`, `[data-testid='business-hours']` |
| `time_toggle` | 영업시간을 펼치는 클릭 가능한 버튼/요소를 찾습니다. 현재 설정은 `working_time`과 같으므로, 페이지에서 별도의 펼치기 버튼을 확인했다면 그 버튼의 선택자로 바꾸세요. | `button[aria-expanded]`, `button[aria-label='영업시간 더보기']` |

분류 선택자가 영업시간 표현이나 시간 범위를 반환하면 해당 텍스트는 분류값으로 저장하지 않습니다.

예를 들어 영업시간이 접힌 구조라면 버튼과 결과 영역은 서로 다른 선택자일 수 있습니다.

```html
<button class="hours-toggle" aria-expanded="false">영업시간 보기</button>
<div class="hours-panel">매일 09:00 - 21:00</div>
```

이 경우 `time_toggle`에는 `button.hours-toggle`, `working_time`에는 `div.hours-panel`을 지정합니다.

### `menu` — 메뉴 목록

| 키 | 용도 | 선택자 예시 |
|---|---|---|
| `container` | 메뉴 한 건을 나타내는 반복 요소를 모두 찾습니다. 아래 세부 필드의 검색 범위가 됩니다. | `ul.menu-list > li`, `article.menu-item` |
| `name` | 각 메뉴 요소 안에서 메뉴명을 읽습니다. | `h3`, `.menu-title` |
| `info` | 메뉴 설명을 읽습니다. 설명 영역이 없다면 실제 HTML에 맞는 요소를 확인하세요. | `.description`, `p.menu-info` |
| `price` | 가격을 읽습니다. | `.price`, `[data-testid='menu-price']` |

```html
<ul class="menu-list">
  <li><h3>김치찌개</h3><p class="description">대표 메뉴</p><span class="price">9,000원</span></li>
</ul>
```

위 구조라면 예시는 `container: "ul.menu-list > li"`, `name: "h3"`, `info: "p.description"`, `price: "span.price"`입니다. 자손 항목은 각 메뉴 요소 안에서 찾으므로 다른 메뉴의 이름/가격까지 함께 선택하지 않도록 지정합니다.

### `review` — 리뷰 목록과 리뷰별 항목

| 키 | 용도 | 선택자 예시 |
|---|---|---|
| `list_root` | 리뷰 목록 전체의 기준 요소가 나타날 때까지 기다립니다. | `section.reviews`, `#review-list` |
| `list_container` | 리뷰 한 건에 해당하는 반복 요소를 찾습니다. | `#review-list > article`, `ul.reviews > li` |
| `user` | 리뷰 작성자명을 읽습니다. | `.reviewer`, `[data-testid='review-author']` |
| `rating` | 리뷰 별점/평점을 읽습니다. | `.rating`, `[aria-label^='별점']` |
| `text` | 리뷰 본문을 읽습니다. 본문에 링크가 들어 있으면 링크까지 선택할 수 있습니다. | `.review-content`, `div.review-body a` |
| `reaction` | 리뷰 카드 안의 반응/공감 문구를 읽습니다. | `.reaction-list`, `ul.reactions` |
| `date` | 작성일 표시를 찾습니다. 코드에서 이 선택자로 찾은 여러 요소 중 날짜 형식인 텍스트를 사용합니다. | `time[datetime]`, `.review-date` |
| `more_button` | 리뷰 목록의 더보기 버튼을 찾고 클릭합니다. | `button.more-reviews`, `a[aria-label='리뷰 더보기']` |
| `count` | 리뷰 개수 표시용 선택자입니다. 현재 `scraper.py`에서는 조회하지 않으므로 값을 바꿔도 현재 수집 결과에는 반영되지 않습니다. | `.review-count`, `[data-testid='review-count']` |
| `date_limit_months` | 오늘부터 몇 개월 전까지 리뷰를 수집할지 정합니다. 기본값 `3`은 오늘 기준 3개월 전 날짜까지 포함합니다. | `3` |

리뷰는 최신순으로 조회합니다. 기준일보다 오래된 리뷰를 만나면 이후 리뷰도 모두 더 오래된 것으로 보고 수집을 종료합니다. 날짜를 읽을 수 없는 리뷰를 만나면 날짜 한도를 보장할 수 없으므로 경고를 남기고 수집을 중단합니다.

```html
<section id="review-list">
  <article class="review">
    <span class="reviewer">사용자</span>
    <span class="rating" aria-label="별점 5점">5</span>
    <p class="review-content">음식이 맛있어요.</p>
    <time class="review-date" datetime="2026-12-01">2026년 12월 1일</time>
  </article>
</section>
```

이 구조라면 `list_root: "#review-list"`, `list_container: "#review-list > article.review"`, 개별 필드는 `.reviewer`, `.rating`, `.review-content`, `time.review-date`처럼 구성할 수 있습니다.

### `information` — 업체 상세정보

| 키 | 용도 | 선택자 예시 |
|---|---|---|
| `service` | 편의/서비스 항목들을 찾습니다. 여러 요소를 반환할 수 있습니다. | `ul.services > li`, `.service-item` |
| `details` | 업체 상세 설명 항목들을 찾습니다. 여러 요소를 반환할 수 있습니다. | `.detail-description`, `section.details p` |

페이지가 카드 구조라면 `div.information-card p`, 목록 구조라면 `ul.information > li`처럼 실제 반복 요소에 맞춥니다.

### `reaction` — 리뷰 전체 반응 요약

리뷰 카드 안의 `review.reaction`과 달리, 이 그룹은 업체 리뷰 페이지의 전체 반응 요약을 다룹니다.

| 키 | 용도 | 선택자 예시 |
|---|---|---|
| `more_button` | 반응 항목을 더 펼치는 버튼을 찾습니다. | `button.show-more`, `a[aria-expanded='false']` |
| `text` | 반응/키워드 문구를 찾습니다. | `.reaction-keyword`, `li.keyword span.label` |
| `count` | 각 반응의 개수를 포함한 요소를 찾습니다. | `.reaction-count`, `li.keyword .count` |
| `blind` | 개수 요소 안에서 화면에 보이지 않는 보조 문구를 찾아 개수 텍스트에서 제거합니다. | `.sr-only`, `span[aria-hidden='true']` |

### `place_id` — 업체 검색 결과

| 키 | 용도 | 선택자 예시 |
|---|---|---|
| `scroll_container` | 검색 결과가 들어 있고 내부 스크롤을 움직일 요소입니다. | `div.results[role='list']`, `#search-results` |
| `items` | 업체별 결과 항목을 선택합니다. ID 링크와 카테고리는 이 항목의 자식에서 조회합니다. | `.XUrfU li`, `li.result-item` |
| `id_link` | 업체 ID가 포함된 링크입니다. `data-nlog-params` JSON에서 `place_id`를 읽습니다. | `a[data-nlog-params]`, `a[data-place-id]` |
| `category` | 결과 항목 안에서 업체 카테고리를 읽습니다. 여러 후보 선택자를 지정하면 첫 번째 텍스트를 사용합니다. | `span.KCMnt, span.YzBgS, span.NOJeK` |
| `next_button_xpath` | 검색 결과의 다음 페이지를 누르는 XPath입니다. 이 항목만 CSS가 아니라 XPath로 조회합니다. | `//button[@aria-label='다음 페이지']`, `//a[normalize-space()='다음']` |

```html
<ul class="XUrfU">
  <li class="result-item">
    <a data-nlog-params='{"place_id":"12345"}' href="/place/12345">업체 이름</a>
    <span class="KCMnt">한식</span>
  </li>
</ul>
```

위 예시처럼 `items`는 업체별 부모 항목, `id_link`는 ID가 든 자식 링크, `category`는 분류 텍스트 요소를 가리킵니다. 사이트에서 ID가 `data-place-id`처럼 다른 속성에 있다면 선택자뿐 아니라 `scraper.py`의 ID 파싱도 함께 수정해야 합니다. 카테고리를 찾지 못한 결과는 `미분류`로 반환되며 DB 저장 시 기존 분류를 덮어쓰지 않습니다.

### `waits` — 페이지 로딩 대기 시간

`waits`는 선택자가 아니라 초 단위 대기 설정입니다. 숫자 하나는 고정 대기, `[최소, 최대]`는 매번 범위 내에서 무작위 대기합니다.

| 키 | 적용 시점 |
|---|---|
| `place_id_scroll` | 검색 결과 내부를 스크롤한 뒤 |
| `place_id_next_page` | 검색 결과 다음 페이지를 누른 뒤 |
| `home_page` | 업체 홈 페이지로 이동한 뒤 |
| `home_toggle` | 영업시간 토글을 누른 뒤 |
| `menu_page` | 메뉴 페이지로 이동한 뒤 |
| `information_page` | 상세정보 페이지로 이동한 뒤 |
| `review_page` | 리뷰 페이지로 이동한 뒤 |
| `review_more` | 리뷰 더보기 버튼을 일반적으로 누른 뒤 |
| `review_more_long` | 리뷰 더보기 버튼을 30회 누를 때마다 적용 |
| `reaction_more` | 반응 더보기 버튼을 누른 뒤 |
| `between_restaurants` | 업체 한 곳 처리가 끝난 뒤 다음 업체로 넘어가기 전 |
| `collection_next` | 다음 수집 페이지 넘어가기 전 |

대기는 페이지 상태를 대신 확인하지 않습니다. 가능하면 선택자가 실제 페이지에 나타나는지도 함께 확인하고, 대기 시간은 수집 환경과 로딩 속도에 맞게 조정하세요.
