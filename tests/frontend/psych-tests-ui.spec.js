const { test, expect } = require("@playwright/test");
const path = require("path");

const projectRoot = path.resolve(__dirname, "../..");

test("psychological quiz advances one answered question at a time and restores its progress", async ({ page }) => {
  await page.setContent(`
    <main dir="rtl">
      <div class="psych-quiz-progress">
        <span><b data-quiz-current>1</b> از 3</span>
        <div role="progressbar" aria-valuemin="0" aria-valuemax="3" aria-valuenow="0" data-quiz-progressbar><span data-quiz-progress-fill></span></div>
        <i data-quiz-step="0"></i><i data-quiz-step="1"></i><i data-quiz-step="2"></i>
      </div>
      <form data-psych-quiz data-question-count="3" onsubmit="event.preventDefault(); this.dataset.submitted='true'; this.dataset.payload=JSON.stringify(Array.from(new FormData(this).entries()))">
        <fieldset data-quiz-question data-question-index="0"><legend tabindex="-1">Question 1</legend><label><input type="radio" name="answer_0" value="0" required>Never</label><label><input type="radio" name="answer_0" value="1" required>Sometimes</label></fieldset>
        <fieldset data-quiz-question data-question-index="1"><legend tabindex="-1">Question 2</legend><label><input type="radio" name="answer_1" value="0" required>Never</label><label><input type="radio" name="answer_1" value="1" required>Sometimes</label></fieldset>
        <fieldset data-quiz-question data-question-index="2"><legend tabindex="-1">Question 3</legend><label><input type="radio" name="answer_2" value="0" required>Never</label><label><input type="radio" name="answer_2" value="1" required>Sometimes</label></fieldset>
        <div data-quiz-controls hidden><button type="button" data-quiz-back disabled>Back</button><span data-quiz-hint></span><button type="button" data-quiz-next>Next</button><button type="submit" data-quiz-submit hidden>Submit</button></div>
        <button type="submit" data-quiz-fallback>Submit all</button>
      </form>
    </main>
  `);
  await page.addScriptTag({ path: path.join(projectRoot, "assets/js/psych-test-take.js") });
  await page.evaluate(() => document.dispatchEvent(new Event("DOMContentLoaded")));

  const questions = page.locator("[data-quiz-question]");
  await expect(questions.nth(0)).toBeVisible();
  await expect(questions.nth(1)).toBeHidden();
  await expect(page.locator("[data-quiz-controls]")).toBeVisible();
  await page.locator("[data-quiz-next]").click();
  await expect(page.locator("[data-quiz-hint]")).toContainText("یک گزینه را انتخاب");

  await questions.nth(0).locator('input[value="1"]').check();
  await page.locator("[data-quiz-next]").click();
  await expect(questions.nth(1)).toBeVisible();
  await expect(page.locator("[data-quiz-current]")).toHaveText("2");
  await expect(page.locator("[data-quiz-progressbar]")).toHaveAttribute("aria-valuenow", "2");
  await page.locator("[data-quiz-back]").click();
  await expect(questions.nth(0).locator('input[value="1"]')).toBeChecked();

  await page.locator("[data-quiz-next]").click();
  await questions.nth(1).locator('input[value="0"]').check();
  await page.locator("[data-quiz-next]").click();
  await questions.nth(2).locator('input[value="1"]').check();
  await expect(page.locator("[data-quiz-submit]")).toBeVisible();
  await expect(page.locator("[data-quiz-next]")).toBeHidden();
  await page.locator("[data-quiz-submit]").click();
  await expect(page.locator("form")).toHaveAttribute("data-submitted", "true");
  const submittedPayload = JSON.parse(await page.locator("form").getAttribute("data-payload"));
  expect(submittedPayload).toEqual([["answer_0", "1"], ["answer_1", "0"], ["answer_2", "1"]]);
});

test("ASRS, PHQ-9, GAD-7 and PSS-10 retain every answer and submit only on the final step", async ({ page }) => {
  const instruments = [
    ["ASRS", 6],
    ["PHQ-9", 9],
    ["GAD-7", 7],
    ["PSS-10", 10],
  ];

  for (const [name, count] of instruments) {
    const fields = Array.from({ length: count }, (_, index) => `
      <fieldset data-quiz-question data-question-index="${index}">
        <legend>${name} question ${index + 1}</legend>
        <label><input type="radio" name="answer_${index}" value="0" required>Zero</label>
        <label><input type="radio" name="answer_${index}" value="1" required>One</label>
      </fieldset>`).join("");
    await page.setContent(`
      <main><span data-quiz-current></span><div role="progressbar" data-quiz-progressbar></div>
        <form data-psych-quiz data-question-count="${count}" onsubmit="event.preventDefault(); this.dataset.submitted='true'; this.dataset.payload=JSON.stringify(Array.from(new FormData(this).entries()))">
          ${fields}
          <div data-quiz-controls hidden><button type="button" data-quiz-back disabled>Back</button><span data-quiz-hint></span><button type="button" data-quiz-next>Next</button><button type="submit" data-quiz-submit hidden>View and save result</button></div>
          <button type="submit" data-quiz-fallback>Submit all</button>
        </form>
      </main>`);
    await page.addScriptTag({ path: path.join(projectRoot, "assets/js/psych-test-take.js") });
    await page.evaluate(() => document.dispatchEvent(new Event("DOMContentLoaded")));

    const questions = page.locator("[data-quiz-question]");
    for (let index = 0; index < count; index += 1) {
      await expect(questions.nth(index)).toBeVisible();
      await questions.nth(index).locator('input[value="0"]').check();
      if (index < count - 1) {
        await page.locator("[data-quiz-next]").click();
        await expect(questions.nth(index).locator('input[value="0"]')).toBeChecked();
      }
    }

    await expect(page.locator("[data-quiz-next]")).toBeHidden();
    await expect(page.locator("[data-quiz-submit]")).toBeVisible();
    await page.locator("[data-quiz-submit]").click();
    await expect(page.locator("form")).toHaveAttribute("data-submitted", "true");
    const payload = JSON.parse(await page.locator("form").getAttribute("data-payload"));
    expect(payload).toEqual(Array.from({ length: count }, (_, index) => [`answer_${index}`, "0"]));
  }
});

test("mood screening cards stay visible and fit phone and desktop widths", async ({ page }) => {
  await page.setContent(`
    <main dir="rtl" style="max-width:1100px;margin:auto;padding:16px">
      <section class="mood-test-library">
        <header class="mood-test-library__heading"><span class="mood-test-library__heading-icon">✦</span><div class="mood-test-library__heading-copy"><span>مراقبت از سلامت روان</span><h3>آزمون‌های خودارزیابی</h3><p>آزمون‌ها هر زمان در دسترس هستند.</p></div><span class="mood-test-library__availability"><i></i>همیشه در دسترس</span></header>
        <div class="mood-test-library__grid">
          <article class="mood-test-link-card"><span class="mood-test-link-card__icon">◉</span><div class="mood-test-link-card__copy"><div class="mood-test-link-card__title"><strong>PHQ-9</strong><span>افسردگی</span></div><p>۹ سؤال</p></div><a class="mood-test-link-card__action" href="#phq">شروع آزمون ←</a></article>
          <article class="mood-test-link-card"><span class="mood-test-link-card__icon">◉</span><div class="mood-test-link-card__copy"><div class="mood-test-link-card__title"><strong>GAD-7</strong><span>اضطراب</span></div><p>۷ سؤال</p></div><a class="mood-test-link-card__action" href="#gad">شروع آزمون ←</a></article>
        </div>
      </section>
    </main>
  `);
  await page.addStyleTag({ path: path.join(projectRoot, "assets/css/tokens.css") });
  await page.addStyleTag({ path: path.join(projectRoot, "assets/css/psych-tests.css") });
  await expect(page.getByRole("link", { name: /PHQ-9|شروع آزمون/ }).first()).toBeVisible();
  await expect(page.locator(".mood-test-link-card")).toHaveCount(2);

  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    const dimensions = await page.evaluate(() => ({
      pageWidth: document.documentElement.scrollWidth,
      cardWidth: document.querySelector(".mood-test-library").getBoundingClientRect().width,
    }));
    expect(dimensions.pageWidth).toBeLessThanOrEqual(width + 1);
    expect(dimensions.cardWidth).toBeLessThanOrEqual(width + 1);
  }
});

test("psychological tests dashboard displays all tests and latest result responsively", async ({ page }) => {
  const tests = [
    ["phq9", "PHQ-9", "افسردگی"],
    ["gad7", "GAD-7", "اضطراب"],
    ["pss10", "PSS-10", "استرس"],
    ["asrs", "ASRS", "توجه"],
  ];
  const cards = tests.map(([key, code, label]) => `
    <article class="psych-test-card psych-test-card--${key}" data-testid="psych-test-card-${key}">
      <header class="psych-test-card__head"><span class="psych-test-card__icon">◉</span><div class="psych-test-card__heading"><span class="psych-test-card__code">${code}</span><h4>${label}</h4></div></header>
      <p class="psych-test-card__desc">آزمون کوتاه برای خودارزیابی سلامت روان و پیگیری وضعیت شما.</p>
      <div class="psych-test-card__details"><span>۷ سؤال</span><span>·</span><span>حدود ۳ دقیقه</span></div>
      ${key === "gad7" ? `<div class="psych-test-card__result is-concerning"><div class="psych-test-card__result-top"><span>آخرین نتیجه</span><small>۱۴۰۵/۰۹/۱۵</small></div><div class="psych-test-card__result-bottom"><strong class="psych-result-badge is-concerning">متوسط</strong><span class="psych-result-score">14 <small>/ 21</small></span></div></div>` : `<p class="psych-test-card__empty">هنوز این آزمون را انجام نداده‌اید.</p>`}
      <a class="psych-test-card__cta" href="#${key}"><span>انجام آزمون</span><span>←</span></a>
    </article>`).join("");

  await page.setContent(`
    <main class="psych-screen psych-dashboard" dir="rtl" style="max-width:1160px;margin:auto;padding:16px">
      <header class="psych-hero psych-dashboard__hero"><span class="psych-hero__icon">✦</span><div class="psych-hero__text"><p class="psych-hero__eyebrow">خودارزیابی</p><h2>آزمون‌های سلامت روان</h2><p>آزمون‌ها هر زمان برای شما در دسترس هستند.</p></div><div class="psych-dashboard__hero-badge"><strong>۴</strong><span>آزمون در دسترس</span></div></header>
      <div class="psych-dashboard__stats"><article class="psych-dashboard__stat"><span class="psych-dashboard__stat-icon psych-dashboard__stat-icon--blue">◉</span><div><strong>۴</strong><span>آزمون خودارزیابی</span></div></article><article class="psych-dashboard__stat"><span class="psych-dashboard__stat-icon psych-dashboard__stat-icon--green">✓</span><div><strong>محاسبهٔ خودکار</strong><span>نتیجه بلافاصله</span></div></article><article class="psych-dashboard__stat"><span class="psych-dashboard__stat-icon psych-dashboard__stat-icon--violet">↗</span><div><strong>روند شخصی</strong><span>تاریخچهٔ نتایج</span></div></article></div>
      <section class="psych-dashboard__tests"><div class="psych-dashboard__section-heading"><div><span>همیشه در دسترس</span><h3>آزمون‌های موجود</h3></div></div><div class="psych-test-grid__cards">${cards}</div></section>
      <section class="psych-dashboard__history" data-testid="psych-history"><div class="psych-dashboard__section-heading"><div><span>پیگیری در طول زمان</span><h3>تاریخچه نتایج</h3></div></div><div class="mood-history-table-wrap"><table class="mood-history-table psych-history-table"><tbody><tr><td>GAD-7</td><td dir="ltr">14 / 21</td><td>متوسط</td><td>۱۴۰۵/۰۹/۱۵</td></tr></tbody></table></div></section>
    </main>
  `);
  await page.addStyleTag({ path: path.join(projectRoot, "assets/css/tokens.css") });
  await page.addStyleTag({ path: path.join(projectRoot, "assets/css/psych-tests.css") });

  await expect(page.locator(".psych-test-card")).toHaveCount(4);
  await expect(page.getByTestId("psych-test-card-gad7")).toContainText("14");
  await expect(page.getByTestId("psych-test-card-gad7")).toContainText("متوسط");
  await expect(page.getByTestId("psych-history")).toContainText("GAD-7");

  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 1000 });
    const dimensions = await page.evaluate(() => ({
      pageWidth: document.documentElement.scrollWidth,
      dashboardWidth: document.querySelector(".psych-dashboard").getBoundingClientRect().width,
      cards: [...document.querySelectorAll(".psych-test-card")].map((card) => card.getBoundingClientRect().width),
    }));
    expect(dimensions.pageWidth).toBeLessThanOrEqual(width + 1);
    expect(dimensions.dashboardWidth).toBeLessThanOrEqual(width + 1);
    expect(dimensions.cards.every((cardWidth) => cardWidth <= width + 1)).toBeTruthy();
  }
});

test("PHQ-9 and GAD-7 first question legends wrap without clipping or overlap", async ({ page }) => {
  await page.setContent(`
    <main dir="rtl" style="max-width:920px;margin:auto;padding:16px">
      <form class="psych-question-form">
        <fieldset class="psych-question"><legend><span class="psych-question__number">01</span><span class="psych-question__text">بی‌علاقگی یا لذت نبردن از انجام کارها</span></legend><p class="psych-question__hint">گزینه‌ای را انتخاب کنید که به تجربهٔ شما نزدیک‌تر است.</p><div class="psych-options"><label class="psych-option">اصلاً</label><label class="psych-option">چند روز</label></div></fieldset>
        <fieldset class="psych-question"><legend><span class="psych-question__number">01</span><span class="psych-question__text">احساس عصبانیت، اضطراب یا بی‌قراری</span></legend><p class="psych-question__hint">گزینه‌ای را انتخاب کنید که به تجربهٔ شما نزدیک‌تر است.</p><div class="psych-options"><label class="psych-option">اصلاً</label><label class="psych-option">چند روز</label></div></fieldset>
      </form>
    </main>
  `);
  await page.addStyleTag({ path: path.join(projectRoot, "assets/css/tokens.css") });
  await page.addStyleTag({ path: path.join(projectRoot, "assets/css/psych-tests.css") });

  const legends = page.locator(".psych-question legend");
  await expect(legends).toHaveCount(2);
  await expect(legends.nth(0).locator(".psych-question__text")).toContainText("بی‌علاقگی");
  await expect(legends.nth(1).locator(".psych-question__text")).toContainText("اضطراب");

  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    const layout = await page.evaluate(() => ({
      pageWidth: document.documentElement.scrollWidth,
      legends: [...document.querySelectorAll(".psych-question legend")].map((legend) => {
        const number = legend.querySelector(".psych-question__number").getBoundingClientRect();
        const text = legend.querySelector(".psych-question__text").getBoundingClientRect();
        const bounds = legend.getBoundingClientRect();
        return {
          numberWidth: number.width,
          textWidth: text.width,
          textHeight: text.height,
          contained: text.left >= bounds.left - 1 && text.right <= bounds.right + 1,
          separated: number.right <= text.left + 1 || text.right <= number.left + 1,
        };
      }),
    }));
    expect(layout.pageWidth).toBeLessThanOrEqual(width + 1);
    for (const item of layout.legends) {
      expect(item.numberWidth).toBeGreaterThan(0);
      expect(item.textWidth).toBeGreaterThan(100);
      expect(item.textHeight).toBeGreaterThan(0);
      expect(item.contained).toBeTruthy();
      expect(item.separated).toBeTruthy();
    }
  }
});
