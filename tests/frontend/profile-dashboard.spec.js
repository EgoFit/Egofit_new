const { test, expect } = require("@playwright/test");
const fs = require("fs");
const path = require("path");

const projectRoot = path.resolve(__dirname, "../..");

async function addStyles(page, files) {
  for (const file of files) {
    await page.addStyleTag({
      content: fs.readFileSync(path.join(projectRoot, file), "utf8"),
    });
  }
}

test("athlete dashboard cards stay readable, linked, and stacked across breakpoints", async ({ page }) => {
  await page.setContent(`
    <body class="account-dashboard" dir="rtl">
      <main class="account-app">
        <section class="account-app__content">
          <section class="profile-screen">
            <article class="profile-identity-card">Athlete</article>
            <section class="dashboard-overview" aria-label="Account overview">
              <h2 class="dashboard-overview__title">Overview</h2>
              <div class="dashboard-overview__grid">
                <a class="dashboard-overview-card" href="#courses"><span class="dashboard-overview-card__label">Courses</span><strong class="dashboard-overview-card__value">2</strong><span class="dashboard-overview-card__action">View</span></a>
                <a class="dashboard-overview-card" href="#payments"><span class="dashboard-overview-card__label">Payments</span><strong class="dashboard-overview-card__value">1</strong><span class="dashboard-overview-card__action">View</span></a>
                <a class="dashboard-overview-card" href="#comments"><span class="dashboard-overview-card__label">Comments</span><strong class="dashboard-overview-card__value">0</strong><span class="dashboard-overview-card__action">View</span></a>
                <a class="dashboard-overview-card" href="#notifications"><span class="dashboard-overview-card__label">Notifications</span><strong class="dashboard-overview-card__value">1</strong><span class="dashboard-overview-card__action">View</span></a>
              </div>
            </section>
            <div class="profile-metric-heading"><h2>Metrics</h2><p>Select a card to edit it.</p></div>
            <section class="profile-metric-grid">
              <a class="profile-metric-card" href="#weight" aria-label="ویرایش وزن؛ مقدار فعلی ۷۸ کیلوگرم">
                <span class="profile-metric-card__icon">◉</span>
                <span class="profile-metric-card__content"><span class="profile-metric-card__label">وزن</span><strong class="profile-metric-card__value">۷۸ کیلوگرم</strong><span class="profile-metric-card__edit">ویرایش ←</span></span>
              </a>
            </section>
            <section class="dashboard-courses">
              <div class="dashboard-courses__head"><h2 class="dashboard-courses__title">Courses</h2><a class="dashboard-courses__link" href="#all-courses">All</a></div>
              <div class="dashboard-courses__list">
                <a class="dashboard-course-card" href="#course"><span class="dashboard-course-card__thumb">Cover</span><span class="dashboard-course-card__body"><strong class="dashboard-course-card__title">Course title</strong><span class="dashboard-course-card__meta">Coach</span><span class="dashboard-course-card__action">مشاهده دوره ←</span></span></a>
                <a class="dashboard-course-card" href="#course-without-cover"><span class="dashboard-course-card__thumb"><span class="dashboard-course-card__thumb-placeholder" aria-hidden="true">▶</span></span><span class="dashboard-course-card__body"><strong class="dashboard-course-card__title">Course without cover</strong><span class="dashboard-course-card__meta">Coach</span><span class="dashboard-course-card__action">مشاهده دوره ←</span></span></a>
              </div>
            </section>
            <section class="dashboard-payment">
              <div class="dashboard-payment__head"><h2>Latest payment</h2><a href="#finance">All orders</a></div>
              <a class="dashboard-payment-card" href="#order"><span class="dashboard-payment-card__identity"><span>Order</span><strong>ABC123</strong></span><span class="dashboard-payment-card__status">Paid</span><span class="dashboard-payment-card__date">1405/01/01</span><strong class="dashboard-payment-card__amount">۸۰۰۰۰ تومان</strong><span class="dashboard-payment-card__action">Details</span></a>
            </section>
            <section class="profile-composition">
              <header class="profile-composition__header"><h2>Body composition</h2><div class="profile-composition__actions"><a class="profile-composition__all-link" href="#analysis">Analysis</a><a class="profile-composition__all-link" href="#nutrition">Nutrition</a></div></header>
              <div class="profile-composition__grid"><article class="profile-composition-card">Comparison</article><article class="profile-composition-card">Progress</article></div>
            </section>
          </section>
        </section>
      </main>
    </body>
  `);

  await addStyles(page, [
    "assets/css/tokens.css",
    "assets/css/app.css",
    "assets/css/account.css",
    "assets/css/dashboard-polish.css",
    "assets/css/account-mobile.css",
    "assets/css/responsive.css",
  ]);

  const metricLink = page.getByRole("link", { name: /ویرایش وزن/ });
  await expect(metricLink).toBeVisible();
  await metricLink.focus();
  expect(await metricLink.evaluate((element) => document.activeElement === element)).toBe(true);
  await expect(page.locator(".dashboard-course-card__action").first()).toBeVisible();
  await expect(page.locator(".dashboard-course-card__thumb-placeholder")).toBeVisible();
  await expect(page.locator(".dashboard-overview-card")).toHaveCount(4);

  for (const width of [320, 390, 760, 970, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    const layout = await page.evaluate(() => ({
      pageWidth: document.documentElement.scrollWidth,
      overviewColumns: getComputedStyle(document.querySelector(".dashboard-overview__grid")).gridTemplateColumns.split(" ").length,
      compositionColumns: getComputedStyle(document.querySelector(".profile-composition__grid")).gridTemplateColumns.split(" ").length,
      paymentRight: document.querySelector(".dashboard-payment-card").getBoundingClientRect().right,
      paymentLeft: document.querySelector(".dashboard-payment-card").getBoundingClientRect().left,
    }));

    expect(layout.pageWidth).toBeLessThanOrEqual(width + 1);
    expect(layout.overviewColumns).toBe(width < 760 ? 2 : 4);
    expect(layout.compositionColumns).toBe(1);
    expect(layout.paymentLeft).toBeGreaterThanOrEqual(-1);
    expect(layout.paymentRight).toBeLessThanOrEqual(width + 1);
  }
});

test("dashboard banner close submits a persistent dismissal for its notification", async ({ page }) => {
  let submittedForm = "";
  await page.route("https://dashboard.test/accounts/profile/", async (route) => {
    expect(route.request().method()).toBe("POST");
    submittedForm = route.request().postData() || "";
    await route.fulfill({
      status: 200,
      contentType: "text/html",
      body: "<!doctype html><html><body><main>Dashboard without the dismissed banner</main></body></html>",
    });
  });

  await page.setContent(`
    <base href="https://dashboard.test/">
    <article class="dashboard-feed-banner" data-dashboard-feed>
      <strong>New training plan</strong>
      <form method="post" action="/accounts/profile/" class="dashboard-feed-banner__dismiss-form">
        <input type="hidden" name="csrfmiddlewaretoken" value="test-csrf-token">
        <input type="hidden" name="notification_key" value="notification:42">
        <button type="submit" class="dashboard-feed-banner__close" aria-label="بستن پیام">×</button>
      </form>
    </article>
  `);

  await page.getByRole("button", { name: "بستن پیام" }).click();

  await expect(page.getByText("Dashboard without the dismissed banner")).toBeVisible();
  expect(submittedForm).toContain("notification_key=notification%3A42");
  expect(submittedForm).toContain("csrfmiddlewaretoken=test-csrf-token");
});
