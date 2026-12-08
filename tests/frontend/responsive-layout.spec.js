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

test("public layout follows the four responsive width bands", async ({ page }) => {
  await page.setContent(`
    <body class="public-site">
      <div class="site-shell">
        <header class="modern-header">
          <div class="shell-container">
            <nav class="modern-desktop-nav"><a href="#">Courses</a></nav>
            <button class="modern-menu-toggle" type="button">Menu</button>
          </div>
        </header>
        <main class="site-content">
          <section class="home-hero-section">
            <div class="hero-grid"><div class="hero-copy">Copy</div><div class="hero-media">Media</div></div>
          </section>
        </main>
      </div>
    </body>
  `);
  await addStyles(page, [
    "assets/css/tokens.css",
    "assets/css/app.css",
    "assets/css/home-refactor.css",
    "assets/css/cards.css",
    "assets/css/responsive.css",
  ]);

  const viewports = [
    { width: 320, gutter: "12px", desktopNav: "none", columns: 1 },
    { width: 439, gutter: "12px", desktopNav: "none", columns: 1 },
    { width: 440, gutter: "16px", desktopNav: "none", columns: 1 },
    { width: 759, gutter: "16px", desktopNav: "none", columns: 1 },
    { width: 760, gutter: "20px", desktopNav: "none", columns: 2 },
    { width: 969, gutter: "20px", desktopNav: "none", columns: 2 },
    { width: 970, gutter: "24px", desktopNav: "flex", columns: 2 },
    { width: 1440, gutter: "24px", desktopNav: "flex", columns: 2 },
  ];

  for (const viewport of viewports) {
    await page.setViewportSize({ width: viewport.width, height: 900 });
    const layout = await page.evaluate(() => ({
      gutter: getComputedStyle(document.documentElement).getPropertyValue("--layout-gutter").trim(),
      desktopNav: getComputedStyle(document.querySelector(".modern-desktop-nav")).display,
      menuToggle: getComputedStyle(document.querySelector(".modern-menu-toggle")).display,
      heroColumns: getComputedStyle(document.querySelector(".hero-grid")).gridTemplateColumns.split(" ").length,
      shellWidth: Math.round(document.querySelector(".shell-container").getBoundingClientRect().width),
    }));

    expect(layout.gutter).toBe(viewport.gutter);
    expect(layout.desktopNav).toBe(viewport.desktopNav);
    expect(layout.menuToggle).toBe(viewport.width >= 970 ? "none" : "inline-flex");
    expect(layout.heroColumns).toBe(viewport.columns);
    expect(layout.shellWidth).toBe(Math.min(1280, viewport.width - 2 * Number.parseInt(viewport.gutter, 10)));
  }
});

test("admin navigation and wide tables stay usable at the breakpoint edges", async ({ page }) => {
  await page.setContent(`
    <body class="admin-dashboard">
      <main class="admin-app">
        <div class="admin-app__layout">
          <aside class="admin-app__sidebar">Sidebar</aside>
          <section class="admin-app__content">
            <section class="admin-screen">
              <div class="admin-table-wrap">
                <table class="admin-table" style="min-width: 880px"><tbody><tr><td>Wide row</td></tr></tbody></table>
              </div>
            </section>
          </section>
        </div>
        <nav class="admin-bottom-nav">Bottom navigation</nav>
      </main>
    </body>
  `);
  await addStyles(page, [
    "assets/css/tokens.css",
    "assets/css/app.css",
    "assets/css/account.css",
    "assets/css/admin-portal.css",
    "assets/css/dashboard-polish.css",
    "assets/css/account-mobile.css",
    "assets/css/responsive.css",
  ]);

  for (const width of [320, 439, 440, 759, 760, 969, 970, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    const state = await page.evaluate(() => {
      const tableWrap = document.querySelector(".admin-table-wrap");
      const content = document.querySelector(".admin-app__content").getBoundingClientRect();
      return {
        sidebar: getComputedStyle(document.querySelector(".admin-app__sidebar")).display,
        bottomNav: getComputedStyle(document.querySelector(".admin-bottom-nav")).display,
        tableCanScroll: tableWrap.scrollWidth > tableWrap.clientWidth,
        contentLeft: content.left,
        contentRight: content.right,
        pageWidth: document.documentElement.scrollWidth,
      };
    });

    expect(state.sidebar).toBe(width >= 970 ? "block" : "none");
    expect(state.bottomNav).toBe(width >= 970 ? "none" : "flex");
    expect(state.tableCanScroll).toBe(true);
    expect(state.contentLeft).toBeGreaterThanOrEqual(0);
    expect(state.contentRight).toBeLessThanOrEqual(width + 1);
    expect(state.pageWidth).toBeLessThanOrEqual(width + 1);
  }
});

test("coach portal has its own theme and responsive navigation", async ({ page }) => {
  await page.setContent(`
    <body class="coach-portal-dashboard" dir="rtl">
      <main class="coach-app">
        <header class="coach-header"><a class="coach-header__brand" href="#">Coach</a></header>
        <div class="coach-app__layout">
          <aside class="coach-app__sidebar"><nav class="coach-nav">Coach navigation</nav></aside>
          <section class="coach-app__content">
            <section class="admin-screen"><h1 class="admin-screen__title">Roster</h1><p class="admin-screen__lead">Your athletes</p></section>
            <section class="analysis-screen">Analysis page</section>
            <section class="nutrition-plan-editor">Nutrition page</section>
          </section>
        </div>
        <nav class="coach-bottom-nav"><a class="coach-bottom-nav__item is-active" href="#">Roster</a></nav>
      </main>
    </body>
  `);
  await addStyles(page, ["assets/css/tokens.css", "assets/css/app.css", "assets/css/coach-portal.css"]);

  const states = [];
  for (const width of [320, 760, 969, 970, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    states.push(await page.evaluate(() => ({
      sidebar: getComputedStyle(document.querySelector(".coach-app__sidebar")).display,
      bottomNav: getComputedStyle(document.querySelector(".coach-bottom-nav")).display,
      primary: getComputedStyle(document.body).getPropertyValue("--primary").trim(),
      pageWidth: document.documentElement.scrollWidth,
      contentBackground: getComputedStyle(document.querySelector(".coach-app__content")).backgroundColor,
      contentRadius: getComputedStyle(document.querySelector(".coach-app__content")).borderRadius,
      pageBackgrounds: [...document.querySelectorAll(
        ".coach-app__content > .admin-screen, .coach-app__content > .analysis-screen, .coach-app__content > .nutrition-plan-editor",
      )].map((element) => getComputedStyle(element).backgroundColor),
      pagePadding: getComputedStyle(document.querySelector(".coach-app__content > .admin-screen")).padding,
    })));
  }

  expect(states.map((state) => [state.sidebar, state.bottomNav])).toEqual([
    ["none", "flex"], ["none", "flex"], ["none", "flex"], ["block", "none"], ["block", "none"],
  ]);
  expect(states.every((state) => state.primary === "#0f766e")).toBe(true);
  expect(states.every((state) => state.contentBackground === "rgb(237, 247, 245)")).toBe(true);
  expect(states.every((state) => Number.parseFloat(state.contentRadius) >= 18)).toBe(true);
  expect(states.every((state) => state.pageBackgrounds.every((color) => color === "rgb(255, 255, 255)") && state.pageBackgrounds.length === 3)).toBe(true);
  expect(states.every((state) => Number.parseFloat(state.pagePadding) >= 14)).toBe(true);
  expect(
    states.every((state, index) => state.pageWidth <= [320, 760, 969, 970, 1280][index] + 1),
    JSON.stringify(states),
  ).toBe(true);

  await page.locator("html").evaluate((html) => html.classList.add("dark"));
  const darkSurface = await page.locator(".coach-app__content").evaluate((element) => ({
    content: getComputedStyle(element).backgroundColor,
    page: getComputedStyle(element.querySelector(":scope > .admin-screen")).backgroundColor,
  }));
  expect(darkSurface.content).toBe("rgb(16, 34, 33)");
  expect(darkSurface.page).toBe("rgb(21, 41, 39)");

  await page.setContent('<body class="admin-dashboard"><main class="admin-app">Admin</main></body>');
  await addStyles(page, ["assets/css/admin-portal-theme.css"]);
  expect(await page.locator("body").evaluate((body) => getComputedStyle(body).getPropertyValue("--primary").trim())).toBe("#1e3a8a");
});

test("account navigation switches between the sidebar and bottom bar at 970px", async ({ page }) => {
  await page.setContent(`
    <body class="account-dashboard">
      <main class="account-app">
        <div class="account-app__layout">
          <aside class="account-app__sidebar">Sidebar</aside>
          <section class="account-app__content"><section class="profile-screen">Profile</section></section>
        </div>
        <nav class="account-bottom-nav">Bottom navigation</nav>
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

  for (const width of [320, 439, 440, 759, 760, 969, 970, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    const state = await page.evaluate(() => ({
      sidebar: getComputedStyle(document.querySelector(".account-app__sidebar")).display,
      bottomNav: getComputedStyle(document.querySelector(".account-bottom-nav")).display,
      pageWidth: document.documentElement.scrollWidth,
    }));
    expect(state.sidebar).toBe(width >= 970 ? "block" : "none");
    expect(state.bottomNav).toBe(width >= 970 ? "none" : "flex");
    expect(state.pageWidth).toBeLessThanOrEqual(width + 1);
  }
});

test("financial history and dashboard shortcuts remain usable across breakpoints", async ({ page }) => {
  await page.setContent(`
    <body class="account-dashboard admin-dashboard" dir="rtl">
      <main class="account-app admin-app">
        <div class="account-app__layout admin-app__layout">
          <aside class="account-app__sidebar admin-app__sidebar">Sidebar</aside>
          <section class="account-app__content admin-app__content">
            <nav class="analysis-jump-nav" aria-label="Analysis sections">
              <a href="#somatotype">Somatotype</a><a href="#metrics">Metrics</a>
              <a href="#nutrition">Nutrition</a><a href="#trends">Trends</a>
            </nav>
            <section class="profile-screen profile-financial-screen">
              <header class="profile-screen__header profile-financial-heading"><div><h1>Financial history</h1></div><p>Orders and payment status</p></header>
              <div class="profile-financial-summary">
                <article class="profile-financial-summary__card"><span>Paid total</span><strong>120000</strong></article>
                <article class="profile-financial-summary__card"><span>Paid orders</span><strong>2</strong></article>
                <article class="profile-financial-summary__card"><span>Pending</span><strong>1</strong></article>
                <article class="profile-financial-summary__card"><span>Failed</span><strong>0</strong></article>
              </div>
              <section class="profile-financial-panel">
                <form class="profile-financial-filters">
                  <label class="profile-financial-field">From<input type="date"></label>
                  <label class="profile-financial-field">To<input type="date"></label>
                  <label class="profile-financial-field">Status<select><option>All</option></select></label>
                  <button class="profile-financial-submit">Apply</button>
                </form>
                <article class="profile-financial-order">
                  <div class="profile-financial-order__top"><strong>Order 123</strong><span class="profile-financial-status">Paid</span></div>
                  <div class="profile-financial-order__products"><span>Course title</span></div>
                  <div class="profile-financial-order__bottom"><span>2026/12/04</span><strong>120000</strong><a class="profile-financial-order__link" href="#order">Details</a></div>
                </article>
              </section>
            </section>
            <nav class="admin-finance-jump-nav" aria-label="Finance sections">
              <a href="#overview">Overview</a><a href="#trend">Trend</a>
              <a href="#breakdown">Breakdown</a><a href="#coaches">Coaches</a><a href="#users">Users</a>
            </nav>
          </section>
        </div>
        <nav class="account-bottom-nav admin-bottom-nav">Bottom navigation</nav>
      </main>
    </body>
  `);
  await addStyles(page, [
    "assets/css/tokens.css",
    "assets/css/app.css",
    "assets/css/account.css",
    "assets/css/admin-portal.css",
    "assets/css/dashboard-polish.css",
    "assets/css/account-mobile.css",
    "assets/css/responsive.css",
  ]);

  const widths = [320, 439, 440, 759, 760, 969, 970, 1179, 1180, 1280];
  for (const width of widths) {
    await page.setViewportSize({ width, height: 900 });
    const state = await page.evaluate(() => ({
      pageWidth: document.documentElement.scrollWidth,
      filterColumns: getComputedStyle(document.querySelector(".profile-financial-filters")).gridTemplateColumns.split(" ").length,
      summaryColumns: getComputedStyle(document.querySelector(".profile-financial-summary")).gridTemplateColumns.split(" ").length,
      analysisLinks: [...document.querySelectorAll(".analysis-jump-nav a")].every((link) => link.getBoundingClientRect().width > 0),
      financeLinks: [...document.querySelectorAll(".admin-finance-jump-nav a")].every((link) => link.getBoundingClientRect().width > 0),
      submitWidth: document.querySelector(".profile-financial-submit").getBoundingClientRect().width,
    }));

    expect(state.pageWidth).toBeLessThanOrEqual(width + 1);
    expect(state.filterColumns).toBe(width < 440 ? 1 : width < 1180 ? 2 : 4);
    expect(state.summaryColumns).toBe(width < 1180 ? 2 : 4);
    expect(state.analysisLinks).toBe(true);
    expect(state.financeLinks).toBe(true);
    expect(state.submitWidth).toBeGreaterThan(0);
  }
});

test("article table of contents closes when a desktop layout shrinks below 970px", async ({ page }) => {
  await page.setViewportSize({ width: 970, height: 900 });
  await page.setContent(`
    <main class="ef-article-page" data-reading-time="5">
      <aside class="ef-article__aside"><div class="ef-aside-sticky">
        <details data-toc open><summary>Contents</summary><ul data-toc-list></ul></details>
      </div></aside>
      <article class="ef-article__main"><div class="ef-prose" data-prose>
        <h2 id="first">First section</h2><p>Text.</p><h2 id="second">Second section</h2><p>More text.</p>
      </div></article>
    </main>
  `);
  await page.addScriptTag({
    content: fs.readFileSync(path.join(projectRoot, "assets/js/article.js"), "utf8"),
  });

  const toc = page.locator("[data-toc]");
  await expect(toc).toHaveAttribute("open", "");
  await page.setViewportSize({ width: 969, height: 900 });
  await expect.poll(() => toc.evaluate((element) => element.open)).toBe(false);
});

test("Swiper card counts match the four screen bands", async ({ page }) => {
  await page.setContent('<div class="col3-swiper-slider"></div><div class="col4-swiper-slider"></div>');
  await page.evaluate(() => {
    window.__swiperConfigs = {};
    window.Swiper = function (selector, options) {
      window.__swiperConfigs[selector] = options.breakpoints;
    };
  });
  await page.addScriptTag({
    content: fs.readFileSync(path.join(projectRoot, "assets/js/app.js"), "utf8"),
  });

  const breakpoints = await page.evaluate(() => window.__swiperConfigs);
  expect(Object.keys(breakpoints[".col3-swiper-slider"]).map(Number).sort((a, b) => a - b)).toEqual([0, 440, 970]);
  expect(Object.keys(breakpoints[".col4-swiper-slider"]).map(Number).sort((a, b) => a - b)).toEqual([0, 440, 760, 970]);
});
