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
